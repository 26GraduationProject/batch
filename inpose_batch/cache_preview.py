"""Build a bounded real-data preview from existing, trusted server artifacts.

This command never imports the DB loaders, never fetches images, and never writes
under AI_code/output. The preview is a frozen sample, not a production snapshot.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import pickle
from pathlib import Path
from zoneinfo import ZoneInfo

from .common import ContractError, digest, encode_json, require, timestamp, utcnow, write_new


def file_hash(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def export_cache_preview(ai_root, output_dir, as_of, cache_timezone, viewer_id=None, max_users=60, trusted=False):
    require(trusted, 'use --trusted-cache only for your existing trusted pickle/NPZ artifacts')
    require(2 <= max_users <= 100, 'preview max-users must be between 2 and 100')
    output = Path(output_dir)
    require(not output.exists(), 'preview output already exists; choose a new directory')
    cutoff = timestamp(as_of, 'as-of')
    tz = ZoneInfo(cache_timezone)
    local_cutoff = cutoff.astimezone(tz).replace(tzinfo=None)
    root = Path(ai_root).resolve() / 'output'
    paths = {
        'raw': root/'recommender/raw_cache.pkl',
        'profiles': root/'recommender/profile_cache.pkl',
        'embedding': root/'embeddings/ViT-SO400M-14-SigLIP2-378/saved_features_all.npz',
        'clusters': root/'model/3.SigLIP2/k1000/result_KMeans_k1000.json',
        'centroids': root/'model/3.SigLIP2/k1000/centroids.npy',
        'centroidInfo': root/'model/3.SigLIP2/k1000/centroids_info.json',
        'ranker': root/'recommender/mix_k1000_v2_oct/model.txt',
    }
    for key, path in paths.items():
        require(path.is_file(), f'missing {key}: {path}; no DB fallback')
    try:
        import numpy as np
        import lightgbm as lgb
        from .legacy.dataset import Dataset, build_events
        from .legacy.features import FEATURES, SnapshotStats, build_cluster_table, user_rows
        from .legacy.image_url import cdn_url
    except ImportError as exc:
        raise ContractError('existing environment must provide numpy and lightgbm') from exc
    print('Reading existing cache and embeddings (no DB access)…', flush=True)
    before = {key:(p.stat().st_size,p.stat().st_mtime_ns) for key,p in paths.items()}
    with paths['raw'].open('rb') as f: raw = pickle.load(f)
    with paths['profiles'].open('rb') as f: profiles = pickle.load(f)
    require(bool(raw.get('views')), 'empty legacy views cache')
    for key in ('views','likes','comments','scraps','feeds','users','eligible','languages','pairs'):
        require(key in raw, f'missing legacy raw field {key}')
    def naive(t):
        require(isinstance(t, datetime), 'cache timestamps must be datetime')
        return t.astimezone(tz).replace(tzinfo=None) if t.tzinfo else t
    for key in ('views','likes','comments','scraps','pairs'):
        raw[key] = [(u,f,naive(t)) for u,f,t in raw[key] if t is not None]
    raw['feeds']=[(f,u,naive(t),d) for f,u,t,d in raw['feeds'] if t is not None]
    events, contact = build_events(raw)
    actions = defaultdict(list)
    for key, action in (('views','view'),('likes','like'),('comments','comment'),('scraps','scrap')):
        for u,f,t in raw[key]:actions[u].append((t,f,action))
    for rows in actions.values():rows.sort(key=lambda r:r[0])
    with np.load(paths['embedding'], allow_pickle=True) as emb:
        ids=np.array([int(str(f).split('_')[1]) for f in emb['filenames']])
        vectors=emb['features'].astype(np.float32)
        urls={int(fid):cdn_url(str(url)) for fid,url in zip(ids,emb['urls'])}
    require(len(ids)==len(set(ids.tolist())), 'duplicate embedding feed IDs')
    require(vectors.ndim==2 and len(vectors)==len(ids) and np.isfinite(vectors).all(), 'invalid embeddings')
    vectors /= np.linalg.norm(vectors,axis=1,keepdims=True)+1e-9
    with paths['clusters'].open() as f: cluster_rows=json.load(f)['results']
    cluster_of={int(r['feedId']):int(r['clusterId']) for r in cluster_rows if r.get('feedId') is not None}
    require(all(0<=c<1000 for c in cluster_of.values()), 'cluster ID outside K=1000')
    centroids=np.load(paths['centroids'],allow_pickle=False).astype(np.float32)
    require(np.isfinite(centroids).all(), 'non-finite centroids')
    with paths['centroidInfo'].open() as f: cluster_ids=json.load(f)['cluster_ids']
    require(centroids.shape==(1000,vectors.shape[1]) and len(set(cluster_ids))==1000
            and set(cluster_ids)==set(range(1000)), 'centroid dimension/K/IDs mismatch')
    centroids /= np.linalg.norm(centroids,axis=1,keepdims=True)+1e-9
    missing=[i for i,f in enumerate(ids) if int(f) not in cluster_of]
    # Bounded chunks avoid materializing a missing_count × K matrix.
    for offset in range(0,len(missing),512):
        batch=missing[offset:offset+512];nearest=np.argmax(vectors[batch]@centroids.T,axis=1)
        cluster_of.update({int(ids[i]):int(cluster_ids[c]) for i,c in zip(batch,nearest)})
    ds=Dataset(actions=dict(actions),events=events,first_contact=contact,
        owner_of={f:u for f,u,_,_ in raw['feeds']},created_of={f:t for f,_,t,_ in raw['feeds']},
        deleted={f for f,_,_,d in raw['feeds'] if str(d).lower()=='true'},type_of=dict(raw['users']),
        row_of={int(f):i for i,f in enumerate(ids)},feed_ids=ids,embeddings=vectors,cluster_of=cluster_of,
        eligible_lang=dict(raw['eligible']),language_of=dict(raw['languages']),
        area_of=profiles['area'],field_of=profiles['field'],sex_of=profiles['sex'],pay_of=profiles['pay'])
    require(viewer_id is None or int(viewer_id) in ds.type_of, 'viewer absent from cache')
    viewer=int(viewer_id) if viewer_id else max(ds.actions,key=lambda u:sum(t<local_cutoff for t,_,_ in ds.actions[u]))
    require(viewer in ds.type_of, 'viewer absent from user cache')
    print(f'Computing pinned legacy features for viewer {viewer}…',flush=True)
    table=build_cluster_table(ds);stats=SnapshotStats(ds,local_cutoff)
    model=lgb.Booster(model_file=str(paths['ranker']))
    require(model.feature_name()==FEATURES, 'ranker feature names/order differ from pinned legacy features')
    temperature=1.0
    metrics_path=paths['ranker'].with_name('metrics.json')
    if metrics_path.exists():
        with metrics_path.open() as f:temperature=float(json.load(f)['temperature'])
        paths['metrics']=metrics_path;before['metrics']=(metrics_path.stat().st_size,metrics_path.stat().st_mtime_ns)
    require(np.isfinite(temperature) and temperature>0,'invalid ranker temperature')
    def preference(uid):
        r=user_rows(ds,table,stats,uid)
        values=model.predict(r.X,num_threads=6)/temperature
        require(np.isfinite(values).all(),'non-finite model scores')
        p=np.exp(values-values.max());p/=p.sum()
        return {int(c):float(w) for c,w in zip(r.clusters,p) if w>0}
    viewer_p=preference(viewer)
    portfolios=defaultdict(Counter)
    for f,c in cluster_of.items():
        if f in ds.eligible_lang and f not in ds.deleted and ds.created_of.get(f,local_cutoff)<local_cutoff:
            owner=ds.owner_of.get(f)
            if owner in ds.type_of:portfolios[owner][c]+=1
    language=ds.language_of.get(viewer)
    blocked={t for (u,t),ts in contact.items() if u==viewer and ts<local_cutoff}
    eligible=[u for u in portfolios if u!=viewer and u not in blocked and (language is None or ds.language_of.get(u)==language)]
    # Explicit bounded sample selection, not a claim of global candidate recall.
    eligible.sort(key=lambda u:(-sum(viewer_p.get(c,0)*n/sum(portfolios[u].values()) for c,n in portfolios[u].items()),u))
    chosen=[viewer,*eligible[:max_users-1]];chosen_set=set(chosen)
    require(len(chosen)>1,'no eligible preview candidates')
    feeds=[]
    for f,c in sorted(cluster_of.items()):
        u=ds.owner_of.get(f)
        if u in chosen_set and f in ds.eligible_lang and f not in ds.deleted and ds.created_of.get(f,local_cutoff)<local_cutoff:
            feeds.append(dict(feedId=str(f),ownerUserId=str(u),clusterId=c,
                feedCreatedAt=ds.created_of[f].replace(tzinfo=tz).astimezone(timezone.utc).isoformat(),
                assetRevision='cached-image-unverified',currentAssetRevision='cached-image-unverified',eligible=True))
    require(len(feeds)<=100_000,'sample has too many feeds; lower max-users')
    users=[];viewers=[];preferences=[]
    for uid in chosen:
        excluded=sorted({str(t) for (u,t),ts in contact.items() if u==uid and ts<local_cutoff},key=int)
        viewers.append(dict(userId=str(uid),excludedFeedIds=sorted({str(f) for t,f,_ in ds.actions.get(uid,[]) if t<local_cutoff},key=int),excludedUserIds=excluded))
        users.append(dict(userId=str(uid),eligible=True,type=ds.type_of.get(uid) if ds.type_of.get(uid) in ('photo','model','beauty','company','normal') else None,
            languageId=str(ds.language_of[uid]) if ds.language_of.get(uid) is not None else None,
            areaIds=sorted({str(x) for x in ds.area_of.get(uid,[]) if x is not None},key=int),
            fieldIds=sorted({str(x) for x in ds.field_of.get(uid,[]) if x is not None},key=int),excludedUserIds=excluded))
        p=viewer_p if uid==viewer else preference(uid)
        preferences.append(dict(schemaVersion='local-preference-v1',kind='p',userId=str(uid),
            clusterVersion='siglip2-k1000-'+file_hash(paths['centroids'])[:12],k=1000,inputSnapshotSha256='',
            status='ready',source='legacy-lightgbm-v2-oct',sourceCount=sum(t<local_cutoff for t,_,_ in ds.actions.get(uid,[])),
            confidence=0,missingReason=None,coordinates=[dict(clusterId=c,weight=w) for c,w in sorted(p.items())]))
    print('Recording input hashes and local thumbnail sample…',flush=True)
    provenance={key:dict(path=str(p),size=p.stat().st_size,sha256=file_hash(p)) for key,p in paths.items()}
    require(all((p.stat().st_size,p.stat().st_mtime_ns)==before[key] for key,p in paths.items()),'source changed during export; retry to new directory')
    output.mkdir(parents=True)
    created=utcnow();manifest=dict(schemaVersion='cache-replay-snapshot-v1',kind='cache-replay',snapshotId='cache-preview-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
        clusterVersion=preferences[0]['clusterVersion'],k=1000,cutoff=cutoff.isoformat(),createdAt=created,sources={})
    for key,rows in [('feeds',feeds),('viewers',viewers)]:
        content=encode_json(rows);require(len(content)<=16*1024*1024,'preview source exceeds local 16 MiB limit')
        write_new(output/f'{key}.json',content)
        manifest['sources'][key]=dict(path=f'{key}.json',sha256=digest(content),rowCount=len(rows),completeThrough=None,watermarkMethod='unverified-cache-replay',extractedAt=created)
    manifest_raw=encode_json(manifest);snapshot_sha=digest(manifest_raw)
    for p in preferences:p['inputSnapshotSha256']=snapshot_sha
    context=dict(schemaVersion='cache-replay-profile-context-v1',inputSnapshotSha256=snapshot_sha,clusterVersion=manifest['clusterVersion'],k=1000,users=users,preferences=preferences)
    write_new(output/'context.json',encode_json(context))
    media=dict(schemaVersion='local-media-v1',inputSnapshotSha256=snapshot_sha,feedImages=[],profileImages=[])
    total=0
    for f in feeds:
        url=urls.get(int(f['feedId']))
        if not url:continue
        thumb=root/'viewer_thumbs'/f'{hashlib.sha1(url.encode()).hexdigest()}.jpg'
        if not thumb.is_file() or thumb.stat().st_size>5*1024*1024:continue
        content=thumb.read_bytes()
        if total+len(content)>60*1024*1024:break
        total+=len(content);relative=f"images/{f['feedId']}.jpg"
        write_new(output/relative,content)
        media['feedImages'].append(dict(feedId=f['feedId'],path=relative,sha256=digest(content)))
    write_new(output/'media.json',encode_json(media))
    evidence=dict(sourceCommit='0d3c2945ea487db95f1468a22a922b8af8db3cbf',artifacts=provenance,
        cacheTimezone=cache_timezone,asOf=cutoff.isoformat(),viewerId=str(viewer),sampleUsers=len(users),sampleFeeds=len(feeds),
        samplePolicy='top-full-portfolio-forward-score-users',temperature=temperature,
        environment=dict(numpy=np.__version__,lightgbm=lgb.__version__),
        limitations=['Cached eligibility only; no live block/account/media revision checks.',
                     'No completeThrough evidence. Cache timestamps are not collection watermarks.',
                     'Historical model/cluster/profile provenance may include future information; not a quality evaluation.',
                     'Bounded user sample; candidate coverage is not global recall.',
                     'No profile avatar URLs in these caches; only existing local feed thumbnails are copied.',
                     'New policy uses full precision probabilities; not byte-for-byte legacy final-feed reproduction.'])
    write_new(output/'provenance.json',encode_json(evidence))
    # Manifest is the completion marker and must be published last.
    write_new(output/'manifest.json',manifest_raw)
    return dict(output=str(output),viewerId=str(viewer),users=len(users),feeds=len(feeds),images=len(media['feedImages']))

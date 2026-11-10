"""Explicit, bounded image fetch for a frozen preview; never a dashboard proxy."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from io import BytesIO
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .common import digest, encode_json, require, write_new
from .media import MAX_IMAGE_BYTES
from .profiles import ProfileRecommender, load_context
from .snapshot import load_snapshot
from .feed_selector import FeedSelector

HOSTS = {'d1t66gkt6s8pss.cloudfront.net', 'dh0a0n5mb7a83.cloudfront.net'}


def checked_url(url):
    parsed=urlparse(url)
    require(parsed.scheme=='https' and parsed.hostname in HOSTS and parsed.port in (None,443)
            and not parsed.username and not parsed.password, 'image URL outside known Inpose CDN')
    return url


class CheckedRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req,fp,code,msg,headers,checked_url(newurl))


def prepare_images(ai_root, snapshot_path, context_path, viewer_id, output_dir, trusted=False, max_images=60):
    require(trusted, 'existing NPZ must be trusted; use --trusted-cache')
    require(1<=max_images<=100,'max-images must be 1..100')
    root=Path(output_dir);require(not root.exists(),'image output exists; choose a new directory')
    snapshot=load_snapshot(snapshot_path);context,_=load_context(context_path,snapshot)
    rec=ProfileRecommender(snapshot,context);result=rec.recommend(viewer_id,20)
    wanted=[]
    for key in ('reciprocal','forward'):
        wanted.extend(r['representativeFeedId'] for r in result[key] if r['representativeFeedId'])
    wanted.extend(r['targetId'] for r in FeedSelector().select(snapshot,rec.preferences[viewer_id],20)['items'])
    # Fill the remaining explicit image budget from this small frozen sample,
    # so switching viewers can still display their cards without a network proxy.
    wanted.extend(f["feedId"] for f in snapshot.feeds)
    wanted=list(dict.fromkeys(wanted))[:max_images]
    import numpy as np
    from PIL import Image, ImageOps
    from .legacy.image_url import cdn_url
    path=Path(ai_root)/'output/embeddings/ViT-SO400M-14-SigLIP2-378/saved_features_all.npz'
    with np.load(path,allow_pickle=True) as data:
        urls={str(int(str(f).split('_')[1])):cdn_url(str(u)) for f,u in zip(data['filenames'],data['urls'])}
    root.mkdir(parents=True)
    def fetch(fid):
        try:
            url=checked_url(urls[fid])
            opener=build_opener(CheckedRedirect())
            with opener.open(Request(url,headers={'User-Agent':'Inpose-Offline-Preview/1.0'}),timeout=15) as response:
                checked_url(response.url)
                raw=response.read(MAX_IMAGE_BYTES+1)
            require(len(raw)<=MAX_IMAGE_BYTES,'image exceeds 5 MiB')
            require(raw.startswith(b'\xff\xd8\xff') or raw.startswith(b'\x89PNG\r\n\x1a\n')
                    or (raw.startswith(b'RIFF') and raw[8:12]==b'WEBP'),'unsupported image format')
            # Preserve aspect ratio, correct camera orientation, omit EXIF and
            # keep the small preview budget independent of original resolution.
            with Image.open(BytesIO(raw)) as image:
                require(image.width * image.height <= 30_000_000, 'image pixel budget exceeded')
                image = ImageOps.exif_transpose(image)
                image.thumbnail((640, 960))
                buffer = BytesIO()
                image.convert('RGB').save(buffer, format='JPEG', quality=82)
                raw = buffer.getvalue()
            return fid,raw,None
        except Exception as exc:
            return fid,None,type(exc).__name__
    manifest=dict(schemaVersion='local-media-v1',inputSnapshotSha256=snapshot.manifest_sha256,feedImages=[],profileImages=[])
    failed=[];total=0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for fid,raw,error in pool.map(fetch,wanted):
            if error:failed.append(dict(feedId=fid,error=error));continue
            if total+len(raw)>60*1024*1024:
                failed.append(dict(feedId=fid,error='total-image-budget'));continue
            total+=len(raw);relative=f'images/{fid}.bin';write_new(root/relative,raw)
            manifest['feedImages'].append(dict(feedId=fid,path=relative,sha256=digest(raw)))
    write_new(root/'fetch-report.json',encode_json(dict(requested=len(wanted),loaded=len(manifest['feedImages']),failed=failed,bytes=total)))
    write_new(root/'media.json',encode_json(manifest))
    return dict(media=str(root/'media.json'),requested=len(wanted),loaded=len(manifest['feedImages']),failed=len(failed))

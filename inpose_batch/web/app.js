'use strict';
const $ = id => document.getElementById(id);
let result = null, meta = null;
const types = {photo:'포토그래퍼',model:'모델',beauty:'뷰티',company:'기업',normal:'일반'};
const modes = {'reciprocal':'양방향','forward-only':'순방향','metadata':'조건 기반 대체'};
function el(tag, cls, text) { const node=document.createElement(tag); if(cls)node.className=cls; if(text!==undefined)node.textContent=text; return node; }
function bars(id, d) {
  const box=$(id); box.replaceChildren();
  if(d.status==='missing'){box.append(el('div','empty',id==='preference'?'행동 정보가 없습니다. 지역·분야 조건으로 후보를 찾습니다.':'유효한 작업물이 없습니다. 상대방 선호와의 역방향 계산을 생략합니다.'));return;}
  for(const c of [...d.coordinates].sort((a,b)=>b.weight-a.weight||a.clusterId-b.clusterId).slice(0,8)){
    const row=el('div','bar'), track=el('div','track'), fill=el('div','fill');
    // CSSOM numeric value only; never interpolate untrusted HTML.
    fill.style.setProperty('--w',`${c.weight*100}%`);track.append(fill);
    row.append(el('span','bar-label',`클러스터 ${c.clusterId}`),track,el('span','bar-value',`${(c.weight*100).toFixed(1)}%`));box.append(row);
  }
  if(d.coordinates.length>8)box.append(el('small','sub',`상위 8개 표시 · 계산에는 전체 ${d.coordinates.length}개 사용`));
}
function photo(url, label, cls) {
  const frame=el('div',cls);
  if(url){const img=el('img');img.src=url;img.alt=label;img.loading='lazy';img.addEventListener('error',()=>{frame.replaceChildren(el('span','',`${label} 불러오기 실패`));});frame.append(img);}
  else frame.append(el('span','',`${label} 미연결`));
  return frame;
}
function cards(id, rows, baseline){
  const box=$(id); box.replaceChildren();
  if(!rows.length){box.append(el('div','empty','현재 자격과 검색 범위에 맞는 후보가 없습니다.'));return;}
  for(const row of rows){
    const card=el('div','card'), info=el('div'), title=el('div','user-title',`사용자 ${row.targetId}`), score=el('div');
    const prev=baseline?.find(x=>x.targetId===row.targetId)?.rank;
    if(prev&&prev!==row.rank)title.append(el('span','shift',`${prev>row.rank?'↑':'↓'} ${Math.abs(prev-row.rank)}`));
    info.append(photo(row.profileImageUrl,'프로필 사진','profile-photo'),title,el('div','sub',`${types[row.type]||'유형 미상'} · 작업물 ${row.portfolioCount}개`),el('div','sub',row.representativeFeedId?`대표 피드 #${row.representativeFeedId}`:'대표 피드 없음'));
    score.append(el('div','score',row.score.toFixed(4)),el('div','mode',modes[row.scoreMode]));
    card.append(el('span','rank',String(row.rank).padStart(2,'0')),photo(row.portfolioImageUrl,'포트폴리오 사진','portfolio-photo'),info,score,
      el('div','parts',`순방향 ${row.forward===null?'결측':row.forward.toFixed(4)}  /  역방향 ${row.reverse===null?'결측':row.reverse.toFixed(4)}`));box.append(card);
  }
}
async function json(url){const res=await fetch(url);const value=await res.json();if(!res.ok)throw new Error(value.error||'요청 실패');return value;}
async function run(){
  $('run').disabled=true; $('download').disabled=true; $('status').textContent='추천을 계산하는 중…';
  try{
    result=await json(`/api/recommend?viewerId=${encodeURIComponent($('viewer').value)}&limit=${$('limit').value}`);
    for(const [id,key]of[['candidateCount','candidateCount'],['searchedRows','searchedRows'],['missingP','missingPreferenceCount'],['missingH','missingPortfolioCount']])$(id).textContent=result.selection[key];
    bars('preference',result.preference);bars('portfolio',result.portfolio);cards('forward',result.forward);cards('reciprocal',result.reciprocal,result.forward);
    $('candidateNote').textContent=`동일 후보 ${result.selection.candidateCount}명`;
    $('feeds').replaceChildren();
    for(const f of result.feeds.items){const card=el('article','feed-card');card.append(photo(f.imageUrl,'피드 사진','feed-photo'),el('div','feed-title',`피드 #${f.targetId}`),el('div','sub',`작성자 ${f.ownerUserId} · 클러스터 ${f.clusterId}`));$('feeds').append(card);}
    if(!result.feeds.items.length)$('feeds').append(el('div','empty','선호가 없거나 조건에 맞는 피드가 없습니다.'));
    $('mediaNotice').textContent=result.input.kind==='cache-replay' ? '서버에 저장된 실제 데이터의 제한된 표본입니다. 실시간 상태·차단·이미지 변경과 수집 완전성은 확인하지 않았습니다.' : result.mediaImageCount ? '합성 추천 예시입니다. 연결된 로컬 이미지를 표시하며, 실제 모델의 성과를 뜻하지 않습니다.' : '합성 추천 예시 · 사진은 아직 연결하지 않았습니다. 서버 연결 후 실제 피드·프로필 사진을 표시합니다.';
    $('raw').textContent=JSON.stringify(result,null,2);
    $('inputSummary').textContent=`${result.input.snapshotId} · K=${result.input.k} · 기준 ${result.input.cutoff} · ${result.servingPolicyVersion}`;
    $('status').textContent='계산 완료 · 운영 데이터 변경 없음';$('download').disabled=false;
  }catch(error){result=null;$('status').textContent=`실행 실패: ${error.message}`;for(const id of ['forward','reciprocal','feeds','preference','portfolio'])$(id).replaceChildren();$('raw').textContent='';$('inputSummary').textContent='';for(const id of ['candidateCount','searchedRows','missingP','missingH'])$(id).textContent='—';}
  finally{$('run').disabled=false;}
}
$('run').addEventListener('click',run);
$('download').addEventListener('click',()=>{if(!result)return;const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));const link=el('a');link.href=url;link.download=`profile-${result.viewerId}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
(async()=>{try{meta=await json('/api/meta');document.querySelector('.badge').textContent=meta.dataMode==='cache-replay'?'실제 캐시 · 제한 표본':'합성 데이터 예시';for(const u of meta.users){const option=el('option','',`사용자 ${u.userId} · ${types[u.type]||'유형 미상'}${u.preferenceStatus==='missing'?' · 행동 없음':''}`);option.value=u.userId;$('viewer').append(option);}await run();}catch(e){$('status').textContent=`입력 오류: ${e.message}`;}})();

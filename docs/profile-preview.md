# 프로필 추천과 로컬 미리보기

> 2026-11-11: 이 문서는 현재 오프라인 구현의 계약이다. 새 top-M DB 저장·작성자 기반 프로필 설계는 [저장 스키마](storage-schema.md)를 따른다. 이번에는 runtime·대시보드를 전환하지 않았다.


2026-11-10. 오프라인 프로필 reference와 사진 카드 대시보드를 구현했다. DB 발행·기존 백엔드·운영 계측은 범위 밖이다. SQL은 [통합 파일](../sql/README.md)로 준비했으며 운영 DB에는 실행하지 않았다.

## 합성 예시 실행

```bash
python3.12 -m inpose_batch serve-dashboard \
  --snapshot tests/fixtures/profiles/manifest.json \
  --context tests/fixtures/profiles/context.json --port 8765
```

브라우저에서 `http://127.0.0.1:8765`를 연다. 사용자 1은 순방향과 양방향 순위 차이, 사용자 11은 선호·작업물 없는 경우를 보여준다. 사진 없는 합성 fixture는 사진 미연결로 명시한다.

```bash
python3.12 -m inpose_batch build-portfolios \
  --snapshot tests/fixtures/profiles/manifest.json \
  --context tests/fixtures/profiles/context.json --output artifacts/profile-h.json
python3.12 -m inpose_batch recommend-profiles \
  --snapshot tests/fixtures/profiles/manifest.json \
  --context tests/fixtures/profiles/context.json --viewer-id 1 --limit 20 \
  --output artifacts/profile-result.json
```

출력 파일은 덮어쓰지 않는다. 출력에는 snapshot/context 해시, 전체 p/h, 후보 ID와 검색 예산, E2/E3 순위·점수·결측 상태를 보존한다. 이 명령은 기존 bundle/run 저장 경로와 별개이며 모델 품질 지표를 계산하지 않는다.

## 계산 규칙

- h는 해당 사용자의 유효한 피드별 동일 비중을 클러스터별로 집계하고 합을 1로 만든다. 다른 게시량의 사용자끼리 raw count를 비교하지 않는다. 잘못된 revision·비공개·삭제로 eligible=false인 피드와 자격 없는 작성자는 제외한다. feedId 중복은 거절한다. 서로 다른 feedId에 같은 사진을 재업로드한 경우의 콘텐츠 중복 탐지는 아직 없다.
- 사용자별 p는 입력 artifact의 전체 좌표를 사용한다. ready/missing을 모든 사용자에 대해 명시해야 하며, 누락을 missing으로 숨기지 않는다. h가 없는 사용자도 명시적 missing을 남긴다. h의 confidence는 추정 근거가 없어 null이다.
- 후보는 viewer p의 상위 50개 클러스터별 h 역조회 최대 100행과 지역·분야 Jaccard 조건으로 보충한다. 누적 검색 5,000행, 최종 점수 계산 후보 500명을 넘지 않는다. 자기 자신·양쪽 제외 목록·자격·언어를 검사한다. 실제 직군 협업 허용 조합은 원천 업무 계약 확인 후 추가해야 한다.
- 같은 후보 집합으로 E2는 `p_u·h_v`, E3는 `sqrt((p_u·h_v) × (p_v·h_u))`를 비교한다. 점수 계산은 검색용 top-50이 아니라 전체 분포를 사용한다. 역방향 결측이면 순방향, 순방향 결측이면 지역·분야 조건으로 대체한다. 실제 0내적은 결측이 아니다.
- 조건 기반 대체 점수는 분포 점수와 척도가 달라 별도 후순위에 둔다. 같은 점수는 조건 일치, 숫자 userId 순으로 정렬한다. 실제 답장 확률이나 E3 우위의 증거는 아니다.
- 대표 피드는 해당 후보 소유·자격·revision·viewer 제외 검사를 통과하는 최신 피드, 없으면 null이다. 피드 대시보드도 같은 프로필 자격·언어·양방향 제외 조건을 먼저 반영하고 기존 selector를 사용한다.

로컬 reference는 전체 파일을 읽고 인덱스·메타데이터 정렬을 메모리에서 준비한다. 반환행 상한은 DB 실행 계획·실제 스캔량·성능 검증을 대신하지 않는다. 후보별 직군·결측 수는 표시하지만 cohort Recall·실제 품질 비교는 아직 하지 않았다.

## 실제 서버 캐시 연결

먼저 로컬 구현을 검증하고 해당 소스를 서버에 **클론한 뒤** 기존 `grade_project` 환경에서 아래 명령을 실행한다. 캐시는 서버에 그대로 두고 읽는다. 원천 SQL이나 운영 writer를 호출하지 않는다.

```bash
/home/inpose/miniconda3/envs/grade_project/bin/python -m inpose_batch export-cache-preview \
  --ai-root /home/inpose/grade_project \
  --output-dir artifacts/cache-preview-20261110 \
  --as-of 2026-11-10T00:00:00+09:00 --cache-timezone Asia/Seoul \
  --max-users 60 --trusted-cache
```

Python 3.10 이상의 기존 환경과 numpy/lightgbm을 사용한다. 사진 준비 명령에는 기존 환경의 Pillow도 사용한다. 캐시 파일은 pickle 및 object-array NPZ이므로 자신이 관리하는 기존 파일에만 `--trusted-cache`를 사용한다. 없는 파일을 DB에서 가져오거나 새 모델을 다운로드하는 대체 경로는 없다. 진행 상태는 stderr, 결과 JSON은 stdout으로 나온다.

입력은 `output/recommender/raw_cache.pkl`, `profile_cache.pkl`, SigLIP 2 NPZ, K=1000 군집 결과·중심점, `mix_k1000_v2_oct/model.txt`다. 메타데이터에 temperature가 있으면 사용하고 없으면 기존 코드처럼 1.0을 적용한다. pinned legacy feature 순서와 실제 LightGBM feature_name을 검사한다. 개인화 p는 전체 legacy feature 통계로 계산하고, 미리보기 후보는 최대 100명의 제한 표본으로 추출한다. 선택한 사용자의 유효 포트폴리오 피드는 전부 담되 로컬 파일·행 제한을 넘으면 실패한다.

원본 코드·데이터 위치를 수정하지 않으며 결과는 지정한 새 폴더에만 저장한다. `provenance.json`에 모델·캐시 해시, 실제 numpy/lightgbm 버전, 표본 범위, timezone 가정과 한계를 남긴다. 캐시의 naive timestamp는 명시한 timezone으로 해석한다. 실제 timezone은 원천 계약으로 별도 확인해야 한다.

완료 snapshot은 `cache-replay`로 표시한다. 원천 수집의 completeThrough 증거가 없으므로 null로 기록하며 현재 시각·마지막 이벤트를 watermark로 만들지 않는다. 운영 bundle/run 또는 DB 발행에는 사용할 수 없다. 프로필 속성·군집 학습 시점에는 역사적 누수 가능성이 있어 품질 평가 데이터로 간주하지 않는다. 기존 최종 피드 목록과 새 selector의 동률·후보 정책은 다르므로 E0 전체 순위의 동일 재현을 주장하지 않는다.

```bash
/home/inpose/miniconda3/envs/grade_project/bin/python -m inpose_batch serve-dashboard \
  --snapshot artifacts/cache-preview-20261110/manifest.json \
  --context artifacts/cache-preview-20261110/context.json \
  --media artifacts/cache-preview-20261110/media.json --port 8766
```

대시보드는 127.0.0.1에만 바인딩한다. Mac에서 SSH 포트 포워딩 후 연다.

```bash
ssh -N -L 8766:127.0.0.1:8766 inpose@100.123.207.27
```

`http://127.0.0.1:8766`을 연다. 포트를 바꿨다면 로컬·원격 동일 포트를 사용한다. Host 검증으로 다른 포트 조합은 거절한다.

## 사진

피드 카드는 피드 이미지, 프로필 카드는 프로필 이미지와 대표 포트폴리오 이미지를 독립적으로 표시한다. 서버 캐시 export는 NPZ의 URL로 기존 `viewer_thumbs` 파일을 찾아 미리보기 폴더에 복사한다. 네트워크 다운로드는 하지 않는다. 기존 cache에는 프로필 avatar URL이 없으므로 피드 사진으로 위장해 채우지 않는다. 해당 사진은 별도 원천 매핑 후 연결해야 한다.

추가 이미지는 `--media`에 다음 manifest를 전달한다. path는 manifest 폴더 안의 파일이어야 한다. snapshot 해시·ID·파일 SHA-256을 검사하고 JPEG/PNG/WebP만 제공한다. 파일당 5MiB, 총 64MiB 제한이다. 외부 URL·임의 경로를 받는 프록시는 없다.

```json
{
  "schemaVersion": "local-media-v1",
  "inputSnapshotSha256": "실제 snapshot manifest의 SHA-256",
  "feedImages": [{"feedId": "209", "path": "images/209.jpg", "sha256": "파일 SHA-256"}],
  "profileImages": [{"userId": "3", "path": "profiles/3.jpg", "sha256": "파일 SHA-256"}]
}
```

## 구현과 다음 단계

프로필·미디어·HTTP 검증을 포함한 로컬 테스트 100개 통과 후 캐시 adapter를 추가했다. 실제 서버 실행 결과는 별도 검증 기록에 남긴다. DB writer·운영 자격·신규 이미지 GPU 파이프라인·품질 지표·백엔드 통합은 완료로 표시하지 않는다.

### 현재 예시에 필요한 사진만 추가 준비

기존 썸네일 캐시에 사진이 부족하면 명시적인 준비 명령으로 현재 추천 카드의 사진을 우선하고 남은 예산 안에서 같은 제한 표본의 사진을 내려받을 수 있다. 대시보드 열기·새로고침은 다운로드를 시작하지 않는다.

```bash
python -m inpose_batch prepare-preview-images \
  --ai-root /home/inpose/grade_project \
  --snapshot artifacts/cache-preview-20261110/manifest.json \
  --context artifacts/cache-preview-20261110/context.json \
  --viewer-id 6040 --output-dir artifacts/preview-images-20261110 --trusted-cache
```

NPZ에 저장된 해당 피드의 URL만 사용하며 Inpose의 알려진 두 CDN 호스트와 HTTPS로 제한한다. 리다이렉트도 같은 조건을 적용한다. 기본 최대 60장(--max-images로 최대 100장), 동시 4개, 요청당 15초, 원본당 5MiB·3천만 픽셀, 저장 합계 60MiB다. 비율을 유지하는 최대 640×960 JPEG 썸네일로 만들고 EXIF는 전달하지 않는다. 성공·실패 개수는 fetch-report.json, 이미지 파일·해시는 media.json에 저장한다. 이 media.json을 --media로 전달해 대시보드를 다시 시작한다. 프로필 avatar는 이 명령에서도 추정하지 않는다.

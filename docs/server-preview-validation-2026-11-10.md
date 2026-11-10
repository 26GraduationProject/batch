# 서버 미리보기 검증 — 2026-11-10

## 소스와 실행 위치

로컬 프로필 구현·테스트 후 `codex/profile-offline-dashboard` 브랜치를 Git bundle로 전달하고 서버에서 clone했다. 이 서버 검증 당시에는 GitHub에 push하거나 PR을 만들지 않았다. 서버 실행 코드 commit은 `298491c`다.

- 서버 작업 디렉터리: `/home/inpose/Project/inpose-recommendation-preview-20261110`
- 기존 원천: `/home/inpose/grade_project/output` (변경하지 않음)
- Python: `/home/inpose/miniconda3/envs/grade_project/bin/python`, 3.10.22
- numpy 2.2.6, LightGBM 4.7.0, Pillow 12.3.0. 패키지 변경·추가 설치 없음.
- 로컬 Python 3.12 및 서버 Python 3.10에서 전체 테스트 103개 통과.
- 기존 이미지 임베딩과 LightGBM을 사용했다. GPU 이미지 추론·새 학습은 실행하지 않았다.

## 현재 화면

서버 127.0.0.1:8766에 대시보드를 띄우고 사용자가 연 SSH 공유 연결로 Mac 127.0.0.1:8766에 전달했다. 연결이 종료되면 포트 포워딩을 다시 열어야 한다. 시스템 서비스·자동 시작은 설정하지 않았다.

- snapshot/context: `artifacts/cache-preview-user20202/`
- 사진: `artifacts/preview-thumbnails-user20202/media.json`
- 제한 표본: 사용자 60명, 유효 피드 68개. 원천 전체 후보 coverage를 뜻하지 않는다.
- CDN에서 해당 표본의 사진 68개를 썸네일로 준비했고 실패 0건이었다. 원본 이미지·기존 캐시는 변경하지 않았다.
- 기본 표본 기준 viewer는 20202다. viewer 132997에서 피드 12개와 프로필 12개의 대표 이미지가 모두 연결되고 E2/E3 순위가 다른 것을 브라우저·응답으로 확인했다.
- 프로필 avatar URL은 기존 raw/profile cache에 없어서 미연결이다. 대표 피드 사진을 avatar로 위장하지 않았다.
- 조건·점수·원본 JSON 확인과 다운로드 UI 제공. 합성/실제 cache-replay를 명시적으로 구분한다.

재시작 명령:

```bash
cd /home/inpose/Project/inpose-recommendation-preview-20261110
/home/inpose/miniconda3/envs/grade_project/bin/python -m inpose_batch serve-dashboard \
  --snapshot artifacts/cache-preview-user20202/manifest.json \
  --context artifacts/cache-preview-user20202/context.json \
  --media artifacts/preview-thumbnails-user20202/media.json --port 8766
```

Mac 포워딩 예시(기존 8766 포워딩이 있으면 중복 실행하지 않음):

```bash
ssh -N -L 8766:127.0.0.1:8766 inpose@100.123.207.27
```

## DB 메타데이터와 SQL

`codex-readonly` 로그인 경로로 접속했다. Mac의 직접 연결은 timeout이었고, 승인된 SSH 공유 연결을 경유해 조회했다. 조회 후 임시 MySQL 포트 포워딩은 닫았다. 비밀번호를 읽거나 채팅에 전달하지 않았다.

확인 범위는 VERSION, information_schema의 테이블·컬럼, 기존 네 테이블의 SHOW CREATE TABLE뿐이다. 실제 테이블 행·메시지·사용자 정보를 SQL로 조회하지 않았다.

- `inpose`, MySQL 8.4.9.
- feedAiModel, feedCluster, userFeedAiModel, userFeedCluster 존재. 신규 4개는 조회 결과에 없음.
- 기존 PK·업무 ID는 signed INT.
- userFeedCluster에 **clusterRank INT / ratio DECIMAL(6,5)** 및 `(userId, userFeedAiModelId, clusterRank)` 인덱스가 이미 존재. 이전 “순위·비중 컬럼 없음” 설명을 정정했다.
- 이후 생성·보완·권한 구문을 [004_setup_recommendation_ai_writer.sql](../sql/004_setup_recommendation_ai_writer.sql) 하나로 통합했다. 신규 4개 생성, 현재 ID 타입과 모델 조회 인덱스, generationId·clusterId 추가, 기존 ratio/clusterRank 재사용과 ratio 정밀도 확대를 포함한다. 기존 행에 대한 임의 backfill은 없다.
- 사용자 요청에 따라 신규 이름은 recommendAiGeneration·recommendAiHead·userRecommendList·userProfileCluster로 정리하고, FK 선언은 제거했다. 실제 DB에는 적용하지 않았다.
- 권한 대상은 `'aiWriter'@'%'`다. 기존 업로더의 모델 등록·삭제·재삽입도 지원하며, 신규 generation 적재 전에는 기존 writer/reader의 generation 격리가 필요하다.

운영 DB에서 DDL·GRANT·INSERT·UPDATE를 실행하지 않았다. 통합 SQL의 격리된 MySQL 검증 범위와 결과는 [SQL 안내](../sql/README.md#검증)에 기록한다. 실제 consumer/writer 호환과 DB 발행·백엔드 연동은 후속 범위다.

## 검증 한계

실제 모델이 실행되고 사진과 계산 결과가 표시되는 것을 확인했다. 최신 원천 수집, current block/account/media revision, 캐시 timestamp timezone의 업무 계약, 표본의 대표성, 추천 품질·응답 성과, E0 최종 순위의 완전 재현이나 운영 부하를 입증한 것은 아니다. 캐시의 수집 완전성은 알 수 없어 completeThrough=null이며 운영 발행용 입력으로 취급하지 않는다.

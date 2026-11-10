# Inpose 추천 구현 작업 계획

기준일: 2026-11-07. 아래 ID는 로컬 계획 식별자이며 작업 완료 여부는 각 산출물·검증 증거로 판정합니다. REC-001의 서버 사양은 사용자 제공 출력으로 확인했고, feedAiModel·feedCluster·userFeedAiModel·userFeedCluster 네 테이블은 사용자 제공 DDL과 생성 완료 안내를 확인했습니다. 이 문서의 컬럼 보완·신규 저장 테이블·서빙 전환은 아직 적용하지 않았습니다. GitHub나 이슈 관리 도구에 생성한 티켓이 아닙니다. 각 작업은 독립 검토 가능한 PR 단위이며, 실제 소요 시간은 실행 환경·데이터·서비스 코드 확인 후 산정합니다.

MVP는 피드 추천과 프로필 추천 모두를 포함합니다. 배치는 사용자 선호 p·포트폴리오 h·피드 클러스터 매핑을 DB에 발행하고, 기존 백엔드가 피드 선택·프로필 후보 검색·양방향 점수·최종 정렬을 수행합니다. 실제 노출 피드백과 불변 generation 발행을 공유합니다. [API 계약 초안](recommendation-api.md)과 [계약 결정과 남은 확인 사항](open-contracts.md)을 기준으로 두 영역을 독립 출시합니다. retention boost와 푸시는 독립 플래그로 실험합니다. 원본 모델 산출물이 없어도 오프라인 계약과 서비스 계측 작업을 진행할 수 있습니다.

서빙은 **예약 배치가 클러스터 분포·매핑을 DB에 발행 → 기존 백엔드가 후보 선택·정렬**하는 구조로 확정합니다. REC-012는 분포·매핑 writer·발행 명령, REC-011은 백엔드 프로필 ranker, REC-013은 피드 selector·프로필 검색·목록 API 연결, REC-017은 예약 실행과 DB·백엔드 부하 검증입니다. 사용자별 최종 추천 목록의 recItem 사전 적재는 제거하고, 첫 조회 때만 userRecommendList를 생성합니다. 별도 추천 서버 구축·배포나 서버 간 추천 호출 작업은 만들지 않습니다. 기존 목록 API 재사용을 우선하고 외부 경로·응답 변경은 기존 서비스 호환 확인 후 결정합니다.

저장 계획은 [기존 테이블 재사용 계약](storage-schema.md)을 따른다. feedAiModel·feedCluster·userFeedAiModel·userFeedCluster를 재사용하고 p 저장에 필요한 컬럼을 보완한다. 핵심 신규 테이블은 userProfileCluster·recommendAiGeneration·recommendAiHead·userRecommendList다. 분포 상태는 발행 manifest에서 검증하며 별도 상태 테이블은 초기 범위에서 제외한다. 계측·실험·배치 복구용 보조 모델은 해당 작업 범위로 유지한다.

## 리뷰 후 채택 범위

2026-11-07 검토에서 R-04·07(채택 지표), R-05(신규 첫 세션), R-08(feature 호환성), R-11(입력 신선도), R-13(재열기 귀속)을 핵심으로 채택했습니다. 작업 번호를 늘리지 않고 아래 기존 작업의 산출물·완료 기준에 반영합니다. R-01은 의존성 표 정리, R-02는 초기 용량 산정, R-03은 실험 배정 기록으로 한정합니다. R-06·09·10은 해당 알고리즘 실험에서 검증하며 전체 MVP 선행 조건이 아닙니다. R-12는 기존 목록 최대 30분 유지 계약을 채택하고 긴급 철회 구현은 보류합니다.

신규 사용자의 첫 세션은 기존 목록 fallback으로 제공하고 첫 요청·수락된 첫 행동의 배치 반영은 정상 운영 최대 6시간을 출시 검증 목표로 둡니다. 자신의 포트폴리오를 상대 선호로 섞는 초기 계수는 0입니다. 피드·프로필 주지표와 확대·중단 규칙은 [실험 계약](algorithm-and-experiments.md#온라인-실험-채택-규칙), 상세 결정 이력은 [리뷰 처리 기록](plan-review-2026-11-07.md#반영-상태-기록)을 따릅니다. 문서 반영 완료와 구현·검증 완료는 구분합니다.

## 단계와 순서

| 단계 | 작업 | 종료 조건 |
| --- | --- | --- |
| A 계약과 기반 | REC-001~004 | 원천 의미, 실행 경계, snapshot·bundle 계약 확정 |
| B 분포·매핑과 reference | REC-005~007 | 피드 클러스터·p·h 생성, reference 선택 결과 fixture |
| C 피드백 연결 | REC-008~011 | 실제 행동이 다음 추천에 반영 |
| D 발행과 백엔드 선택 | REC-012~014 | 분포 발행·후보 검색·정렬·페이지 고정, reference와 백엔드 비교 |
| E 실험과 운영 | REC-015~018 | 제한 출시, rollback·복구 및 계측 확인 |

우선 착수 묶음은 REC-001의 필요한 계약 확인과 REC-002입니다. 아래 단계는 작업 묶음이며 앞 단계 전체 완료를 요구하지 않습니다. REC-001은 계약 관리용 상위 작업으로 유지하고, 각 후속 작업은 필요한 계약만 완료하면 진행합니다. 아래 의존성은 작업 순서를 뜻하며 자동 병렬 실행 지시는 아닙니다.

### 계약별 진행 조건

| 작업 | 필요한 REC-001 계약·증거 | 적용 시점 |
| --- | --- | --- |
| REC-002·004·006 | 제안 schema·합성 fixture로 시작 가능 | 원천·실제 모델 재현 검증은 확보 후 |
| REC-003·005 | 원천 매핑, C-03·11·12의 추출·미디어·보존 부분 | 실제 원천 adapter 연결 전 |
| REC-007·011 | C-03·04의 프로필 자격·조건 의미 | 실제 프로필 데이터 연결 전 |
| REC-008 | C-01·02·03·07·08·09·11의 계측·보존 부분 | 실제 피드백 수집 활성화 전 |
| REC-009·010 | C-07·08·09·11의 업무 상태·귀속·보존 부분 | 업무 이벤트·집계 활성화 전 |
| REC-012 | C-05·11·12, 초기 용량 산정 | 운영 저장 구조·발행 계약 확정 전 |
| REC-013 | C-01~05·07·11·12의 해당 surface 부분 | 실제 화면·서빙 연결 전 |
| REC-014·015 | C-06·09·10, baseline·트래픽·실험 계획 | 효과 판정용 평가·실험 시작 전. evaluator 골격은 선행 가능 |
| REC-017 | 해당 surface의 운영 예산·계약 | 용량·복구 검증 전. 효과 실험 계획 완료를 기다리지 않음 |
| REC-018 | 해당 surface의 출시 계약·운영 증거, 효과 실험은 완료된 사전 계획 추가 | 제한 출시·효과 실험 시작 전 |

C-10의 수치 미확정은 mock·오프라인 골격·합의된 계측 구현을 막지 않습니다. 추가 필터를 출시하지 않는다면 C-04의 필터 구현도 별도로 미룰 수 있습니다.

## 작업 목록

### REC-001 원천 데이터와 제품 계약 확정

- 담당 영역: 백엔드·제품. 선행: 없음.
- 확인된 입력: Ryzen 9 9900X 12코어, RAM 59GiB, RTX 5080 16GB, NVMe 여유 790G, Ubuntu 25.04. MySQL 위치·데이터 규모·기존 작업 일정은 미확인이다.
- 범위: C-01~12의 양쪽 화면·API·DTO·필터·추천 자격, 직군 관계, 지역·페이 의미, 기존 연락 상대 제외 정책, 첫 요청·수락·답장 정의, 신규 cohort·D7/D14 날짜 경계, log 전환 경계 확인.
- 산출물: 원천→feature/event 매핑, 필요한 최소 권한 목록, 응답 귀속·관찰 기간, cursor·generation·event 보존 정책. 서버 CPU/RAM/GPU/OS, MySQL 위치, 데이터 규모 확인 방법과 자원 예산.
- 완료 기준: 차단·공개·미디어 상태·fallback이 각 surface의 동일한 자격 정책을 사용하고, 알 수 없는 값의 처리 규칙이 있다. 실제 데이터 규모 조회는 예상 SQL·범위를 먼저 승인받는다.
- 기존 스키마 대조: 네 테이블의 제공 DDL을 기준으로 feedClusterId 사용 의미, 모델 isActive 사용처, 기존 consumer와 writer를 확인한다. 참조 user_cluster_affinity.py의 feedAiModelId·clusterId 가정과 실제 userFeedAiModelId·feedClusterId 차이를 adapter 계약에 기록한다. PK 값의 단순 rename·가중치 추정은 금지한다.
- 리뷰 반영: 전체 계약 완료를 다른 작업의 일괄 선행 조건으로 삼지 않는다. 계약별 진행 조건과 미확정 수치·증거를 따로 기록한다.
- 초기 용량 산출물: surface별 p 대상(viewer·profile candidate)·h 대상·비영 클러스터 좌표 수·피드 매핑 수·발행 횟수·보존 generation, 첫 목록 요청량·후보 검색 및 분포 로딩량, 목록·delivery·이벤트·인덱스·로그를 포함한 가정별 산정표. p가 최대 K행이므로 저장량 감소를 전제하지 않는다. 실제 규모 미확인은 측정값처럼 표시하지 않는다. REC-012 저장 구조 확정 전에 범위·후보 수·주기와 DB 예산을 정하며 실측 부하 검증은 REC-017에 둔다.

### REC-002 오프라인 실행 골격과 의존성 고정

- 2026-11-07 구현 현황: CPU 로컬 CLI·합성 snapshot·균등 분포 피드 baseline과 테스트 19개를 구현·검증했다. [실행 안내와 범위](offline-development.md)를 따른다. GPU 의존성 고정·실제 추론은 미완료이므로 REC-002 전체 완료로 표시하지 않는다.
- 담당 영역: 추천 파이프라인. 선행: 없음.
- 범위: 원본 baseline 코드 보존, package 구조, 의존lock, CLI, 합성fixture. 실험 기본 모드는 로컬 snapshot만 읽고 DB credentials를 요구하지 않는다.
- 산출물: 재현 가능한 환경 정의, source commit 기록, `validate-snapshot`·`recommend-offline` 명령 골격. RTX 5080용 PyTorch CUDA 호환성 확인과 고정된 GPU 실행 환경.
- 완료 기준: DB 환경변수 없이 fixture를 처리하며 snapshot이 없으면 명시적으로 실패한다. module import나 `--help`로 DB 조회·모델 다운로드가 발생하지 않는다.

### REC-003 제한된 snapshot 추출 계약

- 2026-11-07 구현 현황: 합성 manifest·reader와 PageSource 인터페이스·bounded fixture exporter를 구현했다. v2 manifest에 조회 범위·읽기 view·예산·통계를 고정하고, 같은 timestamp·PK/commit 순서 차이·늦은 commit·중복/누락 ID·watermark·부분 실패를 합성 테스트로 검증했다. [제한 추출과 선택 계약](extraction-and-selection.md)을 따른다. 실제 DB exporter·원천 SQL·로그 변환·운영 일관성은 미완료다.
- 담당 영역: 데이터·백엔드. 선행: REC-002. 계약 조건은 위 표 참조.
- 범위: 기존 권한과 인덱스에 맞는 bounded 추출, 시간창·페이지 크기·timeout·재시도·일관성 기록. 첫 실구현은 로컬 fixture reader와 exporter 인터페이스.
- 산출물: snapshot manifest, 원천별 cutoff·commit/조회 시각·row count·checksum, 검토할 SQL 목록, PK 권한이 필요한 이유와 최소 범위.
- 완료 기준: PK 순서와 commit 순서 차이, 같은 timestamp, 늦은 로그, 중복·null ID를 처리한다. 대형 메시지 전역 GROUP BY나 캐시 누락에 따른 자동 전체 조회가 없다. 프로덕션 추출 실행은 별도 사용자 승인 후 수행한다.
- 신선도 계약: 원천별 completeThrough와 그 산출 방법을 manifest에 추가한다. downstream feature·후보 입력은 실제 반영한 watermark를 상속하며 파일 생성 시각으로 덮어쓰지 않는다. 무이벤트 정상 수집, 수집 중단, 늦은 데이터, 필수 watermark 누락 fixture를 제공한다.

### REC-004 모델 bundle과 실험 run 관리

- 2026-11-07 구현 현황: 로컬 bundle validator·불변 등록소·feature 버전 재사용 거절·run 성공/실패 기록과 입력/코드/lock 보존을 구현했다. 기존 19개와 신규 32개, 총 51개 테스트 통과. [bundle과 run 계약](bundles-and-runs.md)을 따른다. 학습 artifact 내부 구조·실제 추론·backend 정책 호환·DB 모델 관계는 미검증이다. GPU 검증은 사용자 요청으로 이번 진행 범위에서 제외한다.
- 담당 영역: 추천 파이프라인. 선행: REC-002.
- 범위: encoder·전처리·cluster·ranker·feature schema·policy 버전과 artifact hash 연결. `recModelVersion`, `recExperimentRun` 설계와 로컬 저장 adapter.
- 산출물: manifest schema, validator, run 생성·완료·실패 기록, 배포 bundle 호환성 검사.
- 완료 기준: K=500/1000 혼합, 차원·feature 순서·hash 불일치가 거절된다. 완료 run은 덮어쓰지 않으며 실패도 기록된다. model run이 운영 head를 변경할 수 없다.
- 호환성 계약: feature 의미 변경도 schema version 변경으로 취급하고 모델이 허용한 schema 외에는 로드를 거절한다. generation에 clusterVersion·K와 servingPolicyVersion을 연결하고 기존 백엔드가 지원하지 않는 선택 정책은 발행하지 않는다. Python reference와 백엔드 정책의 버전·부동소수 오차·동률 규칙을 명세한다. 필수 원천·원천별 입력 지연 한도도 bundle에 고정한다. 기존 ranker 재사용 근거는 REC-006·014 결과와 연결한다.

### REC-005 변경 이미지 임베딩과 군집 할당

- 담당 영역: 추천 파이프라인·백엔드. 선행: REC-002~004. 계약 조건은 위 표 참조.
- 범위: 원천 변경과 작업 enqueue, asset revision, 재시도 lease, encoder별 순차 실행, 불변 shard 저장, 고정 cluster bundle 할당.
- 산출물: recTask·recImageEmbedding migration 초안, feedId·clusterId·ownerUserId·feedCreatedAt·assetRevision 매핑 artifact, worker 명령, 변경·삭제 처리와 reconciliation. REC-012가 기존 feedCluster의 추가 컬럼과 generation 인덱스로 발행한다. 기존 createdAt을 게시 시각으로 사용하지 않고 feedCreatedAt·ownerUserId·assetRevision 원천을 확인한다. 구 batch_assign·upload_clusters의 model 단위 update/delete를 새 generation writer로 그대로 재사용하지 않는다.
- 완료 기준: 같은 피드의 이미지 교체·순서 변경·삭제, timeout 후 중복 실행, 만료 lease, 저장 중 장애를 복구한다. 기존 벡터를 feedId만으로 무조건 재사용하지 않는다. 초기 비교는 첫 이미지 규칙을 보존한다.

### REC-006 기존 추천 baseline과 분포 생성 분리

- 2026-11-07 구현 현황: UniformPreferenceScorer와 독립 FeedSelector, 전체 p artifact·missing 계약, 가중 top-50·정수 슬롯·부족분·동률 fixture를 구현했다. 기존 균등 결과 해시는 유지한다. exporter를 포함한 전체 테스트 78개 통과. LegacyClusterMixScorer·legacy feature·LightGBM·E0와 backend 이식은 미완료다.
- 담당 영역: 알고리즘·백엔드. 선행: REC-002~004.
- 범위: legacy feature→LightGBM→p 계산을 DB 없는 함수로 분리한다. 배치 출력은 사용자별 클러스터 전체 분포이며, 기존 최종 피드 선택은 오프라인 reference로 보존한다. 모델·가중치·최신순·작성자 상한을 재현 기준으로 고정한다.
- 산출물: LegacyClusterMixScorer, p와 분포 상태 artifact, Python feed selector reference, 백엔드 이식용 fixture. 상위 50개 재정규화·정수 슬롯·부족분·섞기·동률·작성자 상한 규칙을 기록한다.
- 완료 기준: 같은 snapshot·정책·seed로 동일 p와 reference 결과를 얻는다. p/h와 대상 순위를 혼동하지 않는다. 실제 artifact가 없으면 E0 재현·실제 예측 회귀 검증은 미완료로 두고 규칙 baseline을 별도 이름으로 실행한다.
- baseline 보존: legacy 입력 의미와 출력 fixture를 고정하고 REC-010의 새 정책용 집계와 경로를 분리한다. Python reference 통과를 기존 백엔드 구현 완료로 보고하지 않는다.

### REC-007 포트폴리오 분포와 프로필 후보 계약

- 2026-11-10: 로컬 h builder·후보 상한·동일 후보 E2/E3·결측·대표 피드 reference와 대시보드를 구현했다. 기존 캐시/LightGBM 기반 제한 표본 adapter도 추가했다. 현재 자격의 업무 의미·콘텐츠 중복·cohort Recall·실제 응답 성과는 별도 검증이다. [실행 안내](profile-preview.md)를 따른다.

- 담당 영역: 알고리즘·백엔드. 선행: REC-005, REC-006. 계약 조건은 위 표 참조.
- 범위: 유효 피드의 같은 clusterVersion으로 사용자별 h를 집계한다. 기존 피드 순서의 작성자 중복 제거는 E1 reference로 보존하고 운영 프로필 후보는 h의 클러스터 역조회로 전환한다. 별도 사용자 군집 모델은 만들지 않는다.
- 산출물: PortfolioDistributionBuilder, p/h 분포 상태·sourceCount·confidence 계약, userProfileCluster 역조회 및 대표 피드 선택 계약, candidate 집합과 역방향 p 생성 범위. 분포의 전체 비영 좌표를 저장한다.
- 완료 기준: weight 합·중복 이미지·게시량 편향·무포트폴리오 상태를 검증한다. 후보 0명 비율·직군·신규·저활동별 coverage를 보고하고, 후보에 필요한 p/h를 예정 집합에서 누락시키지 않는다. 대표 피드는 현재 소유자·revision·자격 검사를 통과하거나 null이어야 한다.
- 후보 변경 평가: E1 피드 작성자 후보와 새 h 역조회 후보를 별도 실험 조건으로 기록한다. E2/E3 비교에서는 동일 후보 공급 범위를 사용한다. 추가 검색 인덱스 서비스나 무제한 후보 확대는 포함하지 않는다.

### REC-008 추천 delivery와 클라이언트 계측

- 담당 영역: 백엔드·앱·웹. 선행: REC-002. 계약 조건은 위 표 참조.
- 범위: 양쪽 기존 목록 또는 fixture 응답에 delivery·토큰을 부착하고 실제 노출·item_open·owner_profile_open·관심 없음을 수집. 최종 추천 API 연결은 REC-013에서 수행한다.
- 산출물: `recAssignment`, `userRecommendList`, `recDelivery`, `recEvent`, `recExclusion` 계약, 수집 endpoint, 클라이언트 visibility 계측.
- 완료 기준: 미스크롤 카드는 impression이 아니며 재전송은 중복 집계하지 않는다. 클릭 선도착·오프라인 지연·토큰 변조·다른 viewer ID가 처리된다. 관심 없음은 다음 조회부터 surface·대상 범위로 적용되고 취소가 멱등적이다. userId/feedId가 같은 숫자여도 구분한다.
- 재열기 계약: impression은 delivery·item·type별 한 번, 열기는 clientEventId별 원본 보존으로 구분한다. 실제 재열기는 새 ID, 전송 재시도는 같은 ID다. CTR용 고유 집계는 원본 저장 후 수행한다.
- 실험 추적: 실험 활성화 전에 recAssignment와 userRecommendList의 experimentId·assignmentVersion·arm 및 generationId·servingPolicyVersion·selectionContext·fallback 정책·사유를 연결한다. 배정 후 조회 실패·무행동도 분모에서 빠지지 않고 generation 없는 fallback과 arm 재사용 실험을 복원할 수 있어야 한다.

### REC-009 업무 이벤트와 성과 label

- 담당 영역: 백엔드. 선행: REC-002. 계약 조건은 위 표 참조.
- 범위: 좋아요·스크랩·팔로우 추가와 취소, 대화 요청·수락·첫 실제 답장, 가입·활동을 성공한 업무 경로에서 기록. 추천 context를 검증하고 피드→작성자 프로필→연락의 귀속을 연결한다.
- 산출물: 상태 전이별 dedupeKey, event schema, outbox 또는 동등한 원자적 저장 경로.
- 완료 기준: 업무 rollback 시 이벤트도 남지 않고 재시도 시 한 번만 반영된다. 해제 후 재추가는 다른 전이다. 시스템 메시지를 실제 답장으로 세지 않는다. 과거 최초 여부가 불명확한 기록은 구분한다.
- 귀속 검증: 같은 상대를 프로필 10:00 → 피드 10:05 → 원래 프로필 카드 10:10에 재열기 후 연락하면 프로필에 귀속한다. 역순 도착·재전송과 48시간 확정 처리를 함께 검증한다. 실험 주지표용 배정군 성과와 surface별 최근 열기 귀속 성과를 분리한다.

### REC-010 피드백 집계와 사용자 feature 갱신

- 담당 영역: 데이터·알고리즘. 선행: REC-003, REC-004, REC-008, REC-009.
- 범위: 이벤트 중복 제거, 방향별 pair 통계, surface별 받은 노출·보낸 행동 구분, 시간 감쇠·반복 상한·취소 처리, dirty user와 불변 feature snapshot.
- 산출물: recUserDaily·recUserFeature, projector와 재집계 명령, 같은 feature snapshot에서 p·h 생성에 필요한 원천·신뢰도·결측 상태. profile은 candidate의 역방향 p도 갱신한다.
- 완료 기준: 중간 장애 후 재처리해도 두 번 더하지 않는다. 순서가 바뀐 추가·취소와 늦은 이벤트를 처리한다. 행동이 없는 사용자와 0벡터를 처리한다. 미래 행동은 과거 snapshot에 포함되지 않는다.
- 입력 경계: 감쇠·반복 상한 등 변경 feature는 먼저 정책 입력으로 사용한다. legacy ranker에 직접 넣지 않으며 새 schema의 연결은 REC-004·014의 검증된 bundle 등록 후에만 허용한다.
- 첫 행동 반영: 실험 여부와 무관한 userRecommendList 최초 조회 기록·가입·행동으로 다음 viewer 집합을 구성하고 event receivedAt → 집계 → feature snapshot → generation의 시각·watermark를 연결한다. 재열기는 원본을 유지하고 CTR 고유 집계와 정책용 반복 상한을 따로 적용한다.

### REC-011 백엔드 양방향 점수와 cold start

- 담당 영역: 백엔드·알고리즘. 선행: REC-007, REC-010.
- 범위: 기존 백엔드에서 제한된 candidate의 p/h를 받아 forward·reverse 내적과 양방향 결합·협업 조건을 계산하는 순수 ranker를 구현한다. 모델 추론이나 배치 서버 호출은 없다. Python reference도 같은 정책 버전으로 유지한다.
- 산출물: 백엔드 ReciprocalProfileRanker, reference·교차 구현 fixture, servingPolicyVersion 설정, 방향별 scoreParts·scoreMode.
- 완료 기준: E2와 E3의 후보는 동일하다. 전체 분포 내적을 사용하고 검색용 top-50 절단을 점수 계산에 적용하지 않는다. 역방향 결측→순방향, 순방향 결측→메타데이터 fallback이며 알려진 분포의 실제 0내적과 구분한다. 후보 선호 변화·동률·부동소수 허용 오차·후보 상한을 검증한다.
- 초기 정책: 자기 포트폴리오의 선호 혼합 계수 0, 무행동 p는 직군 사전분포 또는 명시적 결측, h는 실제 작업물 분포로 유지한다. 전체 사용자 쌍을 계산하지 않는다. E3 운영 채택은 REC-014·018의 실제 응답 비교 후 결정한다. viewer p 없음의 서빙은 REC-013 담당이다.

### REC-012 불변 클러스터 generation 적재와 발행

- 담당 영역: 백엔드·배치. 선행: REC-004~006. profile 분포 발행에는 REC-007 추가. live feedback 연결에는 REC-010 추가하되 fixture writer는 먼저 구현할 수 있다. 공유 DB 실적재는 REC-013의 기존 consumer 호환 전환 후이며 writer 구현 순서와 구분한다.
- 범위: 기존 모델 등록·feedCluster·userFeedCluster 보완, 신규 userProfileCluster·recommendAiGeneration·recommendAiHead, bounded writer와 불변 검증 manifest, CAS 발행·보존·정리. userRecommendList는 REC-008·013에서 생성한다. 중복 분포·매핑 테이블이나 recItem은 만들지 않는다.
- 산출물: 기존 PK를 보존하는 확장 migration·모델 관계·UNIQUE/조회 인덱스, generation writer·validation manifest, publish·rollback·cleanup 명령. surface별 독립 generation은 같은 버전의 p·h·매핑과 백엔드 servingPolicyVersion을 고정한다.
- 완료 기준: 기존 PK 보존, userFeedAiModel.feedAiModelId 및 generation의 두 모델 ID 일치를 검사한다. 중복 clusterId·rank·비정상 weight·합 오차·manifest row count 불일치·미완료 shard·clusterVersion/K 혼합·지원하지 않는 정책은 발행 실패다. 예정 viewer와 profile candidate의 ready/missing 상태가 모두 설명되어야 한다. 오래된 작업의 head 덮어쓰기와 commit 응답 유실을 처리한다.
- 발행 게이트: REC-001의 분포·매핑 저장량과 조회 예산을 검토한다. completeThrough·inputFreshUntil·serveUntil을 검사하며 이틀 지난 입력 재발행 fixture는 거절한다. 기본 입력 지연 24시간과 publishedAt 기준 24시간을 함께 적용한다.
- 호환 전환: legacy 행은 generationId null로 구분하고 새 행에는 generationId를 필수로 사용한다. userFeedCluster.feedClusterId는 nullable로 전환해 새 p에서 사용하지 않는다. 구 reader가 새 generation 행을 섞어 읽지 않도록 reader 전환·호환 필터를 먼저 준비하고 구 writer의 모델 단위 삭제·교체를 격리한 뒤 적재한다. 데이터는 확인된 입력·artifact로 재계산하며 구 행을 무근거 변환하지 않는다.
- 불변성·rollback: p·h·매핑·정책 버전을 함께 전환하고 열린 목록·진행 중 조회가 참조한 generation은 삭제하지 않는다. 새 피드는 매핑 포함 generation 발행 후 노출한다. 기존 목록은 최대 30분 및 serveUntil까지 유지한다. 이전 정책 코드 호환성도 확인하며 긴급 철회 레지스트리는 추가하지 않는다.

### REC-013 기존 백엔드 후보 선택과 추천 조회

- 담당 영역: 백엔드·알고리즘. 선행: REC-006, REC-008, REC-012. profile 후보 연결에는 REC-007, E3 활성화에는 REC-011 추가. 계약 조건은 위 표 참조.
- 범위: 기존 목록 API에서 head를 읽어 generation을 고정하고 p·h·피드 매핑으로 후보를 선택한다. 공통 최신 자격·관심 없음 검사, bounded fallback, 카드 hydration, userRecommendList 고정, cursor·delivery 기록을 연결한다. 기존 API 경로·DTO 재사용을 우선한다.
- REC-013-F: FeedClusterSelector 구현. p의 상위 50개 비중으로 슬롯 배분, 클러스터별 최신순·작성자 상한·부족분 보충·비율 섞기. Python reference와 동일 fixture에서 선택 결과를 비교한다.
- REC-013-P: ProfileClusterCandidateBuilder 구현. h 역조회와 메타데이터 fallback으로 후보를 제한하고 p/h·업무 조건을 일괄 로딩한다. E2 또는 검증된 REC-011 ranker로 정렬하며 대표 피드를 선택한다. 클러스터당 사용자 쿼리는 정책 예산으로 제한하고 후보당 N+1 쿼리·전체 사용자 조인은 허용하지 않는다.
- 산출물: surface별 selector·조회 인덱스·실행 계획·통합 검증, servingPolicyVersion 지원 목록, selectionContext 기록. 초안 GET 경로는 recommendation-api에 두며 기존 백엔드에만 구현한다.
- 완료 기준: 검색 50클러스터·클러스터당 100행·누적 5,000행, profile 점수 후보 500명·최종 목록 500개 기본 상한과 별도 분포 로딩 예산을 검사한다. 실제 읽은 행·전송 바이트·쿼리 수·deadline을 측정해 출시 설정을 고정한다. 정상 예산 소진은 짧은 결과·남은 예산 내 fallback, 필수 DB 오류는 503이다.
- 기존 reader 전환: isActive 및 modelId만 읽던 경로를 recommendAiHead→recommendAiGeneration→generation별 기존 테이블 조회로 연결한다. 신·구 컬럼 공존 시 consumer별 중복 결과·잘못된 clusterId 해석·매핑 시각 정렬이 없어야 한다.
- 페이지·버전 검증: 첫 목록에서만 선택·정렬하고 다음 페이지는 userRecommendList를 사용한다. head 변경·동시 발행·분포 결측·삭제·차단·미디어 revision 변경에도 혼합 generation이나 중복이 없어야 한다. 같은 clusterId의 다른 버전 혼합을 거절한다.
- 신규·시간·추적 검증: p 없는 viewer의 첫 세션 fallback과 다음 분포 발행 후 새 목록을 검증한다. generation 사용 목록은 min(생성+30분, serveUntil), fallback 전용은 생성+30분에 만료한다. 배정·정책·선택 근거는 delivery 보존 기간까지 유지한다. 물리 서버 중단 중에도 유효 DB 분포와 fallback이 동작한다.

### REC-014 오프라인 평가와 실험 비교

- 담당 영역: 알고리즘·분석. 선행: REC-003, REC-004, REC-006. 프로필 평가에는 REC-007 추가.
- 범위: E0~E4 공통 evaluator, 시간 분할, candidate availability, 피드와 profile별 동일 추천 개수·고유 대상 조건 비교, cohort·관찰 종료·귀속 규칙. 분포 생성과 DB 후보 검색·점수 계산을 분리 평가한다. REC-011·013 완료 후 실제 백엔드 선택 결과를 reference와 비교한다.
- 산출물: 사용자별 predictions·metrics, bootstrap 비교, 데이터·정책 버전이 포함된 run 결과.
- 완료 기준: cluster·feed·profile 지표를 혼합하지 않는다. 미래 feature·현재 프로필 대용값의 한계를 표시하고 미성숙 label을 실패로 세지 않는다. 신규·무행동 사용자 coverage를 별도 보고한다. 실제 artifact 없는 E0에는 숫자를 생성하지 않는다.
- 채택 계약: 피드는 배정 viewer당 7일 내 고유 추천 피드 열기 수, 프로필은 배정 viewer당 7일 내 생성한 요청 중 요청 후 7일 내 실제 답장을 받은 고유 상대 수를 주지표로 고정한다. E2/E3는 실제 응답 성과로 비교하고 기존 연락 label 재현과 구분한다.
- 실험 산출물: baseline·트래픽을 바탕으로 최소 의미 개선폭, 보호 지표별 허용 악화폭, 표본·모집 종료·관찰 종료·통계 방법·확대/중단/불확실 처리 규칙을 고정한다. 미기입이면 효과 판정용 실험을 시작하지 않는다. 수치 미확정은 evaluator·계측 개발을 막지 않는다.
- 추가 검증: 같은 분포·매핑·자격·피드백 snapshot·정책으로 Python reference와 백엔드의 슬롯·후보·scoreMode·순위를 비교한다. h 역조회 후보 변경은 E1 재현과 별도 결과로 남기고 E2/E3는 후보를 고정한다. baseline 대비 feature 분포·예측·순위 변화와 모델 호환성을 평가한다. 포트폴리오 혼합 0 기준선·후보 coverage를 보고하고, E4의 과거 정답 점수는 탐색의 효과 판정으로 사용하지 않는다.

### REC-015 신규 사용자 탐색과 리텐션 실험

- 담당 영역: 알고리즘·제품·백엔드. 선행: REC-010, REC-011, REC-014.
- 범위: 기존 백엔드 선택 정책의 적합도 하한, 실제 받은 노출 기반 보정, 반복 상한, 명시적 탐색 예산, candidate 기준 지원 실험. 푸시는 별도 toggle로 기존 알림 경로에 연결.
- 산출물: 버전화된 정책, 실험 배정, 수신 동의·중복 방지·발송 간격을 포함한 알림 계약.
- 완료 기준: 목록에 들어갔다는 이유로 노출·푸시를 생성하지 않는다. boost를 꺼도 개인화가 동작한다. 관찰 기간이 끝난 cohort에서 첫 수락·답장·D7/D14와 역효과를 측정한다. 효과 검증 전 자동 확대하지 않는다.
- E4 채택: 오프라인은 적합도·coverage·반복 진단에 한정한다. 탐색 예산을 고정한 대조군 비교로 전향적 성과를 검증하며 효과 확인 전 확대하지 않는다. 노출 확률 기반 반사실 평가 시스템은 추가하지 않는다.

### REC-016 실험 결과 뷰어 확장

- 담당 영역: 실험 도구. 선행: REC-004, REC-014.
- 범위: 기존 viewer를 run artifact 전용 reader로 확장해 동일 viewer의 모델별 피드 또는 프로필·대표 이미지·해당 점수·관측 성과를 surface별로 비교.
- 산출물: run 선택, manifest·지표·샘플 비교 화면. 운영 서비스와 분리해 물리 서버의 로컬 도구로 사용. 저장된 p·h·매핑, 후보 검색과 최종 순위를 함께 보여 주되 사용자 응답 서버로 사용하지 않는다.
- 완료 기준: snapshot을 바꿔도 다른 run의 데이터를 섞지 않고 missing artifact를 명시한다. 화면 열기나 refresh가 프로덕션 DB 조회를 유발하지 않는다. 원본 사용자 데이터의 외부 공개는 포함하지 않는다.

### REC-017 단일 서버 스케줄링과 복구

- 담당 영역: 배치·운영. 선행: REC-005, REC-010, REC-012, REC-013.
- 범위: 기존 conda 또는 검증된 Docker 실행, timer·잠금, 자원 제한, retry backoff, heartbeat, artifact 백업·정리, 원천·출력 지연 감시. 실험은 운영 작업보다 낮은 우선순위로 순차 실행.
- 산출물: 실행 설정, capacity 결과, 장애 복구 절차, 운영 지표와 알림 조건. 지원 종료된 Ubuntu 25.04의 LTS 이전 계획, 실제 NVMe 경로의 artifact 저장과 백업 구성. OS 변경은 별도 검토 후 수행한다.
- 완료 기준: 서버 재부팅·DB 단절·저장 실패·lease 만료 후 재개된다. 배치의 추론·분포 집계·매핑 적재가 주기 안에 들어가고, 기존 백엔드의 후보 검색·분포 전송·정렬은 요청 latency·DB 예산을 지킨다. artifact와 generation을 연결해 복원할 수 있다.
- 용량·지연 증거: REC-001 산정값을 분포·매핑 적재와 첫 목록 후보 검색·p/h 로딩·정렬·이벤트의 동시 부하로 검증한다. hot cluster, 다수 차단·필터, 신규·무포트폴리오·무행동 candidate, cold cache를 포함하고 기존 업무 영향·첫 페이지와 다음 페이지 API p95를 분리 기록한다. 첫 요청·수락된 첫 행동부터 반영 generation까지 정상 운영 최대 6시간 목표를 확인한다. 신선도 원천별 지연, serveUntil, fallback 사유, 6시간 초과 알림을 검증한다. 달성하지 못하면 범위·주기를 조정하고 재측정한다.

### REC-018 Shadow 검증과 제한 출시

- 담당 영역: 백엔드·알고리즘·제품. 선행: REC-006, 해당 surface의 REC-013, REC-014, REC-017. 프로필 양방향 출시에는 REC-011 추가, retention 실험에는 REC-015 추가. 한 영역의 완료가 다른 영역 출시를 막지 않는다.
- 범위: 실제 응답을 바꾸지 않는 shadow, 소규모 viewer 실험, 계측 품질, fallback·차단·latency 확인, rollback 연습.
- 산출물: 출시 체크리스트, 지표 baseline, surface별 실험 배정·종료·복구 조건, 결과 기록.
- 완료 기준: 최신 차단·비공개 위반이 없고 delivery와 impression 연결이 검증된다. 실패 시 이전 generation 또는 기존 목록으로 되돌아간다. retention 및 푸시는 별도로 검증·활성화한다. 실제 배포·프로덕션 실험은 구체적인 변경과 결과를 검토한 뒤 진행한다.
- 추가 출시 증거: 분포 기반 selector·ranker의 reference 일치, 버전 혼합 거절, bounded 후보·분포 조회 성능, 백엔드 코드 rollback, 신규 viewer의 첫 세션 fallback과 다음 추천, 첫 행동 반영 6시간 목표, 오래된 입력 거절, 재열기 귀속, 실험 배정·정책 복원, rollback 후 기존 목록의 최대 30분 유지·만료를 확인한다.
- 효과 판정용 실험은 REC-014의 완성된 사전 계획이 있어야 시작한다. 필요한 표본·관찰 기간과 주지표 개선·보호 지표 조건을 모두 통과해야 확대한다. 불확실·표본 부족이면 대조군을 유지한다. E3 미통과는 E1/E2 또는 피드의 독립 출시를 막지 않는다.

## MVP 출시 게이트

| 게이트 | 필요한 증거 |
| --- | --- |
| 데이터 | 원천 의미, 허용 범위, 추출 예산, UTC·cohort 경계 |
| 모델·정책 | 불변 p·h·매핑, clusterVersion·K·feature schema·servingPolicyVersion 호환, 결측·정규화, reference·백엔드 결과 일치 |
| 피드백 | 실제 노출 구분, 업무 이벤트 원자성, 재열기 원본·CTR 고유 집계·최근 귀속 일치, 재전송·지연·취소 처리 |
| API | 제한된 후보 검색·분포 로딩·양방향 계산, 현재 자격·revision, userRecommendList 페이지 고정·serveUntil, 신규 p fallback·다음 발행, 물리 서버 독립성 |
| 운영 | 부분 실패·재시작·rollback 범위, 입력 watermark·신선도, 첫 행동 반영 6시간 목표, 계산·적재·DB 부하 예산 |
| 실험 | 주지표·보호 지표·표본·기간·판정 사전 고정, 동일 후보 조건, 미성숙 label 제외, fallback 포함 배정·정책 추적 |

모델 수치가 개선돼도 위 API·피드백·운영 게이트를 대체하지 않습니다. 반대로 시스템 통합 테스트가 통과해도 추천 품질이나 리텐션 개선이 입증된 것은 아닙니다.

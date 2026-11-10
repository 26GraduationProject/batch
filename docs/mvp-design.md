# Inpose 프로필·피드 추천 MVP 설계

기존 SigLIP 2 및 LightGBM 클러스터 추천을 비교 기준으로 보존하고, 피드 추천을 운영 계약에 연결하고 프로필 추천에 작성자 단위 집계와 양방향 점수를 추가합니다. GCP의 기존 백엔드는 DB의 클러스터 분포·매핑으로 후보를 선택하고 피드 순서·프로필 양방향 점수를 계산한 뒤 현재 노출 가능 여부를 검사합니다. 물리 서버는 비동기 계산만 수행하며 사용자 요청 경로에 포함하지 않습니다.

기준일: 2026-11-07. 아래 구성은 2026-11-07 리뷰 후 채택한 구현 계획입니다. 수치는 출시 전 검증할 기본값이며 구현·운영 보장을 뜻하지 않습니다. 물리 서버 사양은 같은 날 사용자가 제공한 명령 출력으로 확인했습니다. 데이터 규모, 배치 시간, 기존 서비스 코드의 업무 의미 확인 후 조정합니다. 근거와 평가 조건은 [알고리즘과 실험 기준](algorithm-and-experiments.md), 실행 순서는 [작업 계획](work-plan.md)에 정리합니다.

DB 근거는 2026-11-07에 조회한 허용 컬럼·인덱스 메타데이터와 사용자가 제공한 `Studio-Inpose-DB-Spec.md`입니다. 첨부 명세의 전체 구조는 2026-10-07 스냅샷이며, 조회 권한 확인일은 2026-11-07입니다. 명세에 나온 테이블 존재를 현재 데이터 조회 권한이나 업무 동작 검증으로 간주하지 않습니다.

## 범위와 전제

대상은 **프로필 둘러보기와 피드 추천 모두**입니다. 프로필의 최종 추천 단위는 사용자이고 `representativeFeedId`는 카드 표시 보조값입니다. 피드의 추천 단위는 `feedId`이며 같은 작성자의 서로 다른 피드는 별개 항목입니다. 두 영역은 임베딩과 실행 기반을 공유하지만 generation·head·목록·실험·지표는 분리합니다. 프로필의 양방향 모델이 피드 출시의 선행 조건은 아닙니다. 상세 요청·응답은 [API 계약 초안](recommendation-api.md), 미확정 업무 규칙은 [계약 목록](open-contracts.md)을 따릅니다.

- 포함: 후보 생성, 작성자 집계, 양방향 점수, 실제 노출 계측, 행동 피드백, 버전별 배치 발행, fallback, 실험 기록.
- 현재 도입하지 않음: 별도 추천 API·온라인 모델 서버. 향후 필요성이 확인될 때만 재검토한다.
- 후속: 자동 모델 승격, 대규모 MLOps, 학습 기반 상대 응답 확률 모델. MVP는 보유 GPU를 사용하며 추가 구매를 전제하지 않는다.
- 전제: MySQL과 원본 이미지 저장소는 물리 서버와 독립적으로 가용하다. 같은 장비라면 물리 서버 장애를 추천 갱신 지연으로 한정할 수 없다.
- 기존 `aiReader`는 분석용이다. 운영 worker는 원천 읽기 및 추천 전용 테이블 쓰기를 분리한 권한을 사용한다.
- `blackList`, 공개 여부, 요청 수락 등은 첨부 명세에서 구조를 확인했지만 현재 업무 동작은 해당 백엔드 코드에서 확인해야 한다.

## 확인된 물리 서버와 초기 실행안

2026-11-07 사용자가 제공한 명령 출력 기준입니다. 여유 메모리·GPU 사용량은 한 시점의 관측이며 상시 사용 가능 용량을 보장하지 않습니다.

| 항목 | 확인 값 |
| --- | --- |
| OS | Ubuntu 25.04 |
| CPU | Ryzen 9 9900X, 12코어 24스레드 |
| RAM | OS 표시 59GiB, available 48GiB |
| GPU | NVIDIA GeForce RTX 5080, VRAM 16,303MiB, 관측 시 사용 10MiB |
| 드라이버 | 580.95.05, nvidia-smi CUDA 표시 13.0 |
| 디스크 | Samsung 990 EVO NVMe, 루트 ext4 여유 790G |
| 임시 파일 | `/tmp`는 약 30G tmpfs이므로 대형 artifact 저장에 사용하지 않음 |

이미지 임베딩은 GPU 1개에 모델 하나씩 로드합니다. feature 집계·LightGBM·FAISS는 CPU로 시작하고 실제 병목이 확인될 때 조정합니다. CPU 전용 ONNX 최적화나 추가 GPU 구매는 첫 구현의 선행 조건이 아닙니다. 모델 전체 동시 로딩과 운영·실험 GPU 동시 실행은 기본적으로 피합니다.

초기 측정값은 GPU batch 8에서 시작해 16·32·64를 순서대로 비교하고, CPU 계산 스레드는 6과 8을 비교합니다. 컨테이너 RAM 예산 32GiB와 GPU 사용량 약 12GiB 이내를 시작 목표로 삼되 기존 작업 사용량과 실제 peak를 확인해 정합니다. GPU 목표는 자동으로 강제되는 메모리 격리 한도가 아닙니다. 다운로드·전처리·추론·저장 전체 처리량과 CUDA 동기화를 포함한 추론 시간을 분리해 기록합니다. 성능 수치나 3시간 전체 발행 달성은 아직 측정하지 않았습니다.

RTX 5080은 compute capability 12.0으로, 이를 지원하는 PyTorch CUDA 빌드를 검증해야 합니다. `nvidia-smi`의 CUDA 13.0은 드라이버의 지원 버전 표시이며 설치된 PyTorch 런타임이나 Toolkit 버전 증거가 아닙니다. 이후 사용자 출력에서 `grade_project` 환경의 PyTorch `2.11.0+cu128`, CUDA runtime `12.8`, `torch.cuda.is_available() == True`를 확인했습니다. 이는 GPU 인식 확인이며 해당 모델 추론·성능 검증은 아닙니다. 기존 환경을 우선 사용하고 드라이버 재설치·패키지 변경을 먼저 수행하지 않습니다. [NVIDIA GPU 목록](https://developer.nvidia.com/cuda/gpus), [드라이버와 CUDA 관계](https://docs.nvidia.com/datacenter/tesla/drivers/cuda-toolkit-driver-and-architecture-matrix.html)

Ubuntu 25.04는 2026-01-15에 지원이 종료됐습니다. 운영 전 지원 중인 LTS로의 이전을 계획하고 기존 환경·모델 artifact·서비스 의존성을 보존합니다. OS 변경은 별도 작업이며 지금 실행하지 않습니다. Docker·Compose·NVIDIA Container Toolkit 설치 상태, 기존 GPU 작업 일정, MySQL 위치와 데이터 규모는 미확인입니다. [Ubuntu 지원 종료 공지](https://discourse.ubuntu.com/t/ubuntu-25-04-plucky-puffin-reached-end-of-life-on-15th-january-2026/75079)

## 역할과 데이터 이동

**2026-11-07 최종 결정: 피드·프로필 모두 배치가 클러스터 분포·매핑을 DB에 발행하고 기존 백엔드가 최종 대상을 선택한다.** 물리 서버는 CLI·예약 배치로 이미지 임베딩, 클러스터 할당, LightGBM 선호 분포 계산, 포트폴리오 집계를 수행한다. 별도 추천 HTTP/RPC 서버와 요청 시 모델 추론은 두지 않는다. 기존 백엔드의 가중 배분·벡터 내적·정렬은 DB에 저장된 수치로 수행하는 일반 애플리케이션 로직이다.

흐름은 `예약 배치 → p·h·피드 매핑의 새 generation 적재 → 검증 후 recommendAiHead 전환 → 기존 백엔드 후보 선택·정렬 → userRecommendList 고정 → 카드 응답`이다. 사용자별 최종 feedId·상대 userId 목록을 배치에서 전부 저장하던 recItem 계획은 폐기한다. 최종 ID 목록은 실제 첫 조회에 한해 userRecommendList에 저장한다. 기존 목록 API 재사용을 우선한다.

| 구성 | 읽기 | 쓰기 또는 응답 |
| --- | --- | --- |
| 앱·웹 | 기존 카드 응답·추적 토큰 | 실제 노출·열기·관심 없음 |
| 기존 백엔드 | 같은 generation의 p·h·피드 매핑, 현재 업무 데이터·피드백 | 제한된 후보 선택, 피드 배분·정렬, 프로필 양방향 점수, userRecommendList·delivery·업무 이벤트 |
| MySQL | 원천 데이터·발행된 분포·매핑 | 내구성 있는 이벤트·작업, generation·head, 조회 시 확정 목록 |
| 물리 서버의 배치 | 승인된 snapshot·행동·이미지 | 임베딩, feature, p·h·피드 매핑 generation, 오프라인 평가 artifact |
| 객체 저장소·백업 | 원본 이미지 | 불변 벡터 shard·모델·평가 artifact |

배치 갱신에 실패해도 기존 백엔드는 신선도 기한 내 발행 데이터를 사용하고, 없거나 만료되면 기존 목록 fallback을 사용한다. 클라이언트에 클러스터를 넘겨 재정렬시키지 않는다.

## 추천 알고리즘

### 배치가 계산하는 분포와 매핑

- `p_u(c)`는 사용자의 관심을 나타내는 클러스터 선호 분포다. feed·profile의 bundle과 generation을 분리해 목표·정책을 독립적으로 변경할 수 있게 한다. 기존 34개 feature·LightGBM 경로는 재현 기준으로 보존하며, 연락 기반 label을 피드 소비 선호와 동일시하지 않는다.
- `h_u(c)`는 사용자가 올린 유효 포트폴리오의 정규화된 클러스터 분포다. 한 사람을 한 군집으로 분류하거나 별도 사용자 군집 모델을 학습하지 않는다. 기존 이미지 clusterVersion을 재사용하고 게시량·중복 이미지 처리 규칙을 고정한다.
- 피드는 baseline의 첫 이미지 규칙으로 클러스터 하나에 할당한다. 기존 feedCluster에 `feedId → clusterId`와 generationId·ownerUserId·feedCreatedAt·assetRevision을 저장한다. feedCreatedAt은 피드 게시 시각이며 기존 feedCluster.createdAt(매핑 삽입 시각)과 다르다. 이미지가 바뀌어 현재 revision과 다르면 오래된 매핑을 후보에서 제외한다.
- `p`와 `h`는 별도 의미다. 자기 포트폴리오를 선호로 섞는 초기 계수는 0이다. 모든 비어 있지 않은 분포는 유한한 비음수 weight와 합 1을 만족하며 허용 오차는 `1e-6`으로 고정한다. 사람이 이해하기 위한 소수점 반올림 값을 writer 입력으로 쓰지 않는다.
- 초기 저장은 각 분포의 **전체 K차원 중 0이 아닌 항목**을 보존한다. feed 후보 선택은 그중 상위 50개를 다시 정규화해 사용한다. profile은 상위 50개로 검색하되 양방향 내적은 저장된 전체 분포로 계산한다. 검색용 절단과 점수 계산용 분포를 혼동하지 않는다. top-N 저장 압축은 retained mass·품질 검증을 거친 별도 정책으로 둔다.
- profile generation은 요청할 viewer뿐 아니라 추천 가능한 candidate의 p와 h도 준비한다. 무행동 candidate는 사전분포 또는 명시적 결측 상태를 저장하며, 활동하지 않았다는 이유로 역방향 입력에서 누락시키지 않는다.

### 기존 백엔드의 피드 선택

1. 첫 요청에서 surface·실험군의 head를 한 번 읽고 generationId를 고정한다. viewer의 p가 없으면 기존 목록 fallback을 사용한다.
2. p의 상위 클러스터 비중에 맞춰 최종 목록 크기(최대 500개)의 슬롯을 배분한다. 정수 나머지·동률 처리까지 기존 baseline 규칙을 고정한다. 페이지 크기 20개마다 새 배분을 하지 않는다.
3. 같은 generation의 feedCluster에서 클러스터별 최신순 `(feedCreatedAt DESC, feedId DESC)`으로 제한 조회한다. 현재 자격·차단·삭제·관심 없음과 미디어 revision을 확인하고, baseline 작성자당 최대 2개·중복 방지·본인 제외를 적용한다.
4. 부족한 슬롯은 정해진 조회 예산 안에서 비중이 큰 클러스터부터 보충하고 비율대로 섞는다. 예산 소진 시 기존 목록 fallback 또는 짧은 결과를 허용하며 무제한 검색하지 않는다.
5. 선택한 feedId·순위·source와 생성 근거를 userRecommendList에 고정한 뒤 기존 카드 정보를 붙여 응답한다. 현재 자격은 이후 페이지에서도 다시 검사한다.

### 기존 백엔드의 프로필 선택

1. 같은 generation의 viewer p에서 검색 클러스터를 정한다. userProfileCluster의 `(generationId, clusterId, weight DESC, userId)` 인덱스로 관련 작업물을 가진 후보를 제한 조회하고 userId를 중복 제거한다. 피드 최신순에서 작성자만 뽑는 경로는 E1 비교 기준선으로 보존하고, 새 운영 후보 공급원은 포트폴리오 역조회다.
2. 후보가 부족하거나 viewer p가 없으면 현재 자격·직군·메타데이터를 이용한 bounded fallback으로 보충한다. 포트폴리오가 없는 사람도 fallback 대상이 될 수 있다. 동일 후보 집합으로 E2/E3를 비교해 검색 변경과 양방향 점수 효과를 분리한다.
3. 최대 500명의 후보에 대해서만 같은 generation의 `p_u`, `h_u`, `p_v`, `h_v`와 필요한 업무 조건·피드백을 일괄 조회한다. 사용자마다 별도 쿼리를 보내거나 전체 사용자 간 Cartesian join을 만들지 않는다.
4. `forward(u,v) = Σ p_u(c) × h_v(c)`, `reverse(u,v) = Σ p_v(c) × h_u(c)`를 계산한다. E2는 순방향·업무 조건을, E3는 두 값의 기하평균을 비교한다. E3의 양쪽 입력이 모두 유효할 때만 결합한다. 역방향이 결측이면 순방향 정책으로, 순방향도 결측이면 메타데이터 fallback으로 처리하고 scoreMode를 남긴다. 알려진 두 분포의 실제 내적 0은 결측과 구분한다.
5. 협업 조건·반복 억제·채택된 탐색 정책을 적용해 정렬하고 동률은 userId로 결정한다. viewer와 관련 있는 클러스터의 유효 피드에서 representativeFeedId를 선택하되 대표 피드가 없으면 null과 기존 대체 표시를 허용한다. 한 사용자당 한 카드를 userRecommendList에 고정한다.

양방향 점수는 검증할 휴리스틱이며 응답·협업 확률이 아니다. 언어를 국가·활동 지역으로, 페이 유형을 실제 지급 합의로 대체하지 않는다. 성별 feature는 기존 재현과 새 정책 사용을 구분한다.

### 조회 예산과 버전 일치

정책 기본 상한은 검색 클러스터 50개, 클러스터별 후보 매핑 100행, 첫 목록의 후보 검색 반환행 합계 5,000행, 프로필 점수 계산 후보 500명, 최종 목록 500개다. 부족분 보충·메타데이터 fallback도 같은 누적 검색 예산 안에서 수행한다. SQL LIMIT이 실제 DB 스캔량을 보장하지 않으므로 REC-013·017에서 인덱스·실행 계획·실제 읽은 행·쿼리 수·전송 바이트·API p95를 확인하고 상한을 조정한다. 분포 일괄 로딩량은 별도로 최대 `(후보 수 + viewer 1명) × 2 × K`행이며 이를 검색 5,000행 예산과 혼동하지 않는다.

recommendAiHead가 지정한 recommendAiGeneration에서 feedAiModelId·userFeedAiModelId를 확인한다. userFeedAiModel의 feedAiModelId 관계도 일치해야 한다. 기존 isActive 플래그를 추가 활성 선택 기준으로 사용하지 않는다. 모든 p·h·피드 매핑은 동일 generationId로 조회하고 generation이 고정한 clusterVersion·K·feature schema·servingPolicyVersion과 일치해야 한다. 같은 clusterId라도 다른 clusterVersion이면 섞지 않는다. servingPolicyVersion에는 검색 상한, 슬롯 배분, 정렬·동률, 결측 처리, 반복 억제, 대표 피드 선택이 포함된다. 기존 백엔드가 지원하는 정책 버전만 발행·서빙하며 알 수 없는 버전은 fallback 처리한다.

MVP는 매핑까지 불변 generation에 함께 발행한다. 새 피드의 분류가 끝나도 이를 포함한 generation이 발행된 뒤 새 목록에서 등장한다. 활성 generation의 매핑만 덮어쓰지 않는다. 변경분만 실시간 공개하는 별도 mapping head는 도입하지 않는다. 새 피드·새 행동의 즉시 반영을 보장하지 않으며 기존 최대 6시간 반영 목표를 검증한다.

### Cold start

행동이 적으면 행동 기반 분포와 직군별 사전 분포를 신뢰도에 따라 혼합합니다. 자신의 포트폴리오를 찾고 싶은 상대의 선호로 대체하는 혼합 계수는 초기값 0으로 두고 REC-011·014의 비교 후 별도 채택합니다. 후보의 작업물 분포 `h_v`는 계속 사용합니다. 행동과 포트폴리오가 모두 없으면 메타데이터 기반 후보를 사용하고 제한된 탐색은 REC-015에서 별도 검증합니다. 오래 활동하지 않은 후보도 eligibility를 통과하면 공급 후보가 될 수 있으며, 사전 계산할 viewer 집합과 candidate 집합을 분리합니다.

가입 직후 generation에 없는 viewer는 기존 목록 fallback으로 첫 세션을 제공합니다. 첫 조회·행동을 다음 배치 대상 선정에 반영하고 다음 cutoff까지 수신·처리된 입력으로 결과를 생성합니다. 첫 요청 또는 서버가 수락한 첫 행동부터 해당 분포·매핑이 반영된 generation 발행까지 정상 운영 최대 6시간을 출시 검증 목표로 채택합니다. 전송 대기 시간과 기존 목록의 최대 30분 잔존은 별도입니다. 온라인 모델 서버나 가입 시 개별 배치는 추가하지 않습니다. 상세한 지연 초과 처리와 실험 포함 규칙은 [신규 사용자 계약](recommendation-api.md#신규-사용자와-첫-행동)을 따릅니다.

## 피드백 계약

| 이벤트 | 생성 위치 | 반영 |
| --- | --- | --- |
| `impression` | 클라이언트 보고, 서버 검증 | 실제 받은 노출, 반복 노출 |
| `item_open`, `owner_profile_open` | 클라이언트, 실제 상세 이동 | surface별 열기와 피드 작성자 관심. API 초안의 이벤트 이름 사용 |
| `feed_like`, `feed_scrap`, `follow` 및 취소 | 성공한 업무 트랜잭션 | 선호 벡터와 분포 |
| `contact_requested` | 최초 요청 생성 경로 | 연락 성과와 방향별 관심 |
| `contact_accepted` | 요청 수락 전이 | 상호작용 성과 |
| `first_reply` | 허용된 사용자 메시지 처리 경로 | 상대 응답 성과 |
| `not_interested` | 인증된 API | 즉시 surface·대상별 숨김, 기간 만료까지 제외 |
| 가입·앱 활동 | 백엔드의 기존 업무 경로 | 신규 cohort와 D7/D14 |

`messageRequest`의 방향별 최초 기록과 `messageRoom.acceptedAt`의 갱신 의미를 먼저 확인합니다. 방 수락, 실제 답장, 실제 협업 완료를 같은 label로 합치지 않습니다. 과거 기록이 불완전하면 신규 계측 이후 최초 경험과 생애 최초 경험을 구분합니다.

노출의 초기 측정안은 카드 면적 50% 이상이 1초 이상 보이는 경우입니다. 같은 delivery와 typed target에 대한 impression은 한 번만 집계합니다. 이는 재시도 중복 제거 기준이며, 별도 delivery의 실제 재노출까지 삭제하지 않습니다. 클릭이 impression보다 먼저 도착할 수 있으므로 연결은 지연 허용합니다. 추천 응답 자체를 impression으로 만들지 않습니다.

피드백 반영은 다음 원칙을 따릅니다.

- 좋아요·스크랩 취소를 반영하고, 같은 대상에 대한 반복 행동의 기여도를 제한한다.
- 명시적 관심 없음은 즉시 제외하지만 무클릭은 자동 부정 label로 만들지 않는다.
- 댓글 내용 없이 댓글 전체를 강한 긍정 신호로 올리지 않는다. 기존 가중치는 재현 기준선에만 보존한다.
- 업무 기록과 추천 이벤트는 가능한 한 같은 트랜잭션에 저장한다.
- `dedupeKey`에는 상태 전이 식별자가 포함되어야 한다. 좋아요 취소 후 재등록을 같은 이벤트로 지우지 않는다.
- 이벤트 발생 시각과 수신 시각을 모두 UTC로 기록한다. 클라이언트 시계 오차는 허용 범위와 서버 시각 보정 정책을 둔다.
- 집계 변경과 처리 완료를 같은 짧은 트랜잭션에 커밋한다. 임베딩 계산은 이 트랜잭션 밖에서 수행한다.
- auto increment 최댓값만 커서로 삼지 않는다. 늦게 커밋된 행을 빠뜨리지 않도록 미처리 상태 기반 소비 또는 검증된 재조회·중복 제거 방식을 사용한다.

## 추가 데이터 모델

사용자가 생성했다고 안내한 feedAiModel·feedCluster·userFeedAiModel·userFeedCluster를 재사용한다. 아래 표의 기존 테이블 추가 필드와 신규 테이블은 아직 적용하지 않은 설계다. 정확한 제공 DDL·컬럼 보완·유일성·호환 전환은 [저장 스키마](storage-schema.md)를 기준으로 한다. 기존 테이블 전체를 새로 만들지 않는다.

핵심 추가는 h를 저장하는 userProfileCluster와 recommendAiGeneration·recommendAiHead·userRecommendList다. 분포 상태는 불변 검증 manifest에 기록해 별도 상태 테이블을 초기 범위에서 제외한다. 나머지 표는 기존에 계획한 피드백·실험·배치 복구용 보조 모델이며 최소 추천 데이터 구조와 구분한다.

| 테이블 | 주요 키와 필드 | 책임 |
| --- | --- | --- |
| `recTask` | taskId PK, dedupeKey UNIQUE, type, payload, status, availableAt, leaseToken, leaseUntil, attempts | 변경·추론 작업 |
| `recImageEmbedding` | assetKey·assetRevision·encoderVersion UNIQUE, feedId, shardUri, rowOffset, dimension, dtype, checksum | 불변 임베딩 위치와 provenance |
| `recUserFeature` | featureSnapshotId·userId PK, encoderVersion, 모델 입력 feature·원천 통계·confidence·sourceRevision | 분포를 계산할 입력 snapshot. 최종 p/h의 중복 서빙 저장소로 사용하지 않음 |
| `recTargetFeedback` | viewerId·surface·targetType·targetId PK, 최근 노출·행동과 감쇠 통계 | 대상별 반복 제한. 작성자 관심은 검증된 owner 관계로 별도 집계 |
| `recExclusion` | exclusionId PK, viewerId·clientEventId UNIQUE, surface, targetType, targetId, hiddenUntil, revokedAt | surface·대상별 즉시 제외와 멱등 취소 |
| `recAssignment` | PK experimentId·viewerId, surface, assignmentVersion, experimentArm, assignedAt | 응답 전 고정한 실험 배정과 무행동·fallback 포함 실험 분모 |
| `userRecommendList` | listId PK, viewerId, surface, generationId, servingPolicyVersion, selectionContext, experimentId·assignmentVersion·experimentArm, 최종 후보 ID·순서·scoreMode·출처·fallback 정책·사유, filterFingerprint, expiresAt | 기존 백엔드가 첫 조회에서 선택한 목록. 페이지마다 모델·후보 검색 재실행 안 함 |
| `recUserDaily` | statDate·userId·surface PK, incoming/outgoing 지표, aggregationVersion | 영역별 노출·행동 집계. 사용자 활동·가입 cohort는 별도 고유 사용자 기준으로 결합 |
| `recDelivery` | deliveryId PK, viewerId, surface, listId, generationId, items JSON, createdAt, expiresAt | 실제 API 반환 항목과 순서. listId로 실험 배정·fallback 정책 추적 |
| `recEvent` | eventId PK, dedupeKey UNIQUE, actor, surface, targetType, targetId, ownerUserId, deliveryId, sourceEntityId, eventType, occurredAt, receivedAt, 처리 상태 | 재계산 가능한 피드백 원본 |
| `recommendAiGeneration` | generationId PK, surface, feedAiModelId·userFeedAiModelId, bundleId, clusterVersion·clusterK, featureSnapshotId, servingPolicyVersion, inputManifest, validationManifestUri·Hash, 상태·검증·publishedAt·inputFreshUntil·serveUntil | 모델 ID와 불변 p/h·매핑·정책을 묶는 발행 단위 |
| `feedAiModel` | 기존 feedAiModelId PK·isActive·title·content 등 | 클러스터 모델 등록 재사용, 실제 clusterVersion·K는 bundle에 고정 |
| `userFeedAiModel` | 기존 userFeedAiModelId PK 유지, feedAiModelId 연결 추가 | 사용자 선호 모델 등록 재사용, 기준 클러스터 공간 명시 |
| `userFeedCluster` | 기존 userFeedClusterId PK·userId·userFeedAiModelId 유지. generationId·clusterId·weight·rank 추가, UNIQUE generationId·userId·clusterId | 기존 테이블 보완으로 p 저장. 구 feedClusterId는 전환기 nullable·새 행 null |
| `userProfileCluster` | PK generationId·userId·clusterId, weight·rank | 신규 h 저장, portfolioVersion은 generationId, 클러스터별 사용자 역조회 |
| 발행 검증 manifest | generation별 사용자·kind(p/h)·ready/missing·source·confidence·sourceCount·예상 rowCount, URI·hash | 발행 전 DB 분포와 대조하는 불변 artifact. 별도 테이블·요청 시 artifact 조회 없음 |
| `feedCluster` | 기존 feedClusterId PK·feedId·clusterId·feedAiModelId 유지. generationId·ownerUserId·feedCreatedAt·assetRevision 추가, UNIQUE generationId·feedId | 기존 피드 매핑 보완. 기존 createdAt은 매핑 삽입 시각 |
| `recommendAiHead` | surface·experimentKey·experimentArm PK, generationId, revision | 활성 generation 포인터. 비실험은 default/control |
| `recModelVersion` | bundleId PK, manifestHash UNIQUE, encoder/cluster/ranker/feature/policy 버전, artifactUri | 호환 가능한 모델 묶음 |
| `recExperimentRun` | runId PK, bundleId, datasetVersion, evaluationVersion, codeVersion, environment, metrics, status, artifactUri | 실험 기록 |

`userFeedCluster`는 기존 PK를 유지하고 UNIQUE `(generationId, userId, clusterId)` 및 `(generationId, userId, rank)`를 추가합니다. `(generationId, userId, rank, clusterId)`로 검색 클러스터를 읽고 generation·userId로 후보 분포를 일괄 읽습니다. `userProfileCluster`는 `(generationId, clusterId, weight DESC, userId)` 역조회 인덱스를 추가합니다. `feedCluster`는 `(generationId, clusterId, feedCreatedAt DESC, feedId DESC)`와 대표 피드 조회용 `(generationId, ownerUserId, clusterId, feedCreatedAt DESC, feedId DESC)`를 검토합니다. 새 피드 매핑은 `(generationId, feedId)`로 유일합니다. 기존 feedCluster의 model 기반 두 인덱스는 일반 인덱스이므로 이 제약을 대신하지 않습니다. 버전·클러스터 범위, 중복 rank, 정규화·행 수·분포 상태의 일치와 sourceCount를 발행 manifest로 검사합니다. ready 분포의 생략된 좌표만 0으로 해석하며 missing 분포 전체를 0으로 바꾸지 않습니다. 작성 중 일부 행 누락은 missing으로 숨기지 않고 발행 실패로 처리합니다. 백엔드는 검증된 generation의 DB 행만 읽으며 분포 행 전체가 없으면 결측 fallback을 사용합니다. 검증 manifest는 요청 경로에서 읽지 않습니다.

recItem은 도입하지 않습니다. userRecommendList는 요청된 목록만 생성하므로 사용자별 모든 결과를 미리 저장하는 테이블과 다릅니다. selectionContext에는 생성 시각·정책·검색 예산 소진·사용한 피드백 기준 시각 등 재현에 필요한 근거를 남깁니다. 현재 권한과 피드백 때문에 같은 generation에서도 새 목록은 달라질 수 있으며 실제 노출·귀속은 userRecommendList·delivery로 추적합니다.

`recTask`는 `(status, availableAt, taskId)` 및 만료 lease 탐색 경로를 고려합니다. `recEvent`는 처리 대상과 viewer·candidate별 기간 조회를 구분해 필요한 인덱스만 둡니다. 대형 원천 테이블에 일괄 인덱스를 추가하지 않습니다.

기존 코드가 NPZ를 사용하므로 이미지 벡터는 불변 shard 파일로 재사용하고 MySQL에는 위치·버전을 기록하는 안을 우선합니다. 파일 checksum을 검증하고 내구성 있는 저장 완료 후 ready 메타데이터를 커밋합니다. 로컬 파일만 남은 실패는 orphan 정리로 복구하며, 존재하지 않는 artifact를 ready로 발행하지 않습니다. 로컬 디스크는 유일한 백업이 되면 안 됩니다. 별도 저장소를 사용할 수 없다면 규모 확인 후 BLOB 저장안을 비교합니다.

`recUserFeature`는 snapshot별로 고정합니다. 모델이 같은데 feature 내용만 바뀌는 경우에도 과거 generation의 입력을 추적할 수 있어야 합니다. 원천 삭제·비공개 이벤트는 다음 feature에서 해당 기여를 제거하며, 현재 API 노출은 즉시 제한합니다. 기존 ranker에는 legacy feature 의미를 유지하며, 감쇠·반복 상한 등 새 집계는 우선 정책 입력으로 분리합니다. 의미가 바뀐 feature schema와 기존 ranker 조합은 검증·재학습된 bundle 없이 연결하지 않습니다.

## 배치와 자원 관리

| 작업 | 주기 초안 | 실패 시 |
| --- | --- | --- |
| 이벤트 집계 | 5~15분 | 미처리 이벤트 재시도 |
| 변경 이미지 추론·사용자 벡터 갱신 | 1시간 | asset revision별 재시도 |
| p·h·피드 매핑 generation 발행 | 3시간 | 이전 generation 유지 |
| 후보 선택·정렬·userRecommendList 생성 | 기존 백엔드의 첫 목록 요청 | bounded fallback 또는 짧은 결과, 필수 DB 장애는 503 |
| 누락 검사·재집계·정리 | 하루 1회 | 경고 및 다음 실행 |
| 학습·모델 비교 | 명시적 실험 실행 | 운영 발행과 분리 |

초기에는 확인된 conda 환경의 일회성 명령을 systemd timer로 실행할 수 있습니다. Docker 및 GPU container 실행 검증 후 컨테이너로 고정할 수 있으며 Toolkit 설치는 API·배치 골격의 선행 조건이 아닙니다. 무거운 추론·군집화·평가에는 공통 잠금을 사용하고, CPU 스레드·메모리·다운로드 동시성·최대 처리 건수를 명시합니다. 기존 코드의 모델 전체 동시 로딩을 운영 기본값으로 사용하지 않습니다.

작업 확보 후 lease를 커밋하고 네트워크·모델 계산을 수행합니다. 결과 저장 시 lease token과 원천 revision을 확인해 만료 worker의 결과가 최신 상태를 덮지 못하게 합니다. 서버 재시작 후 큐에서 이어서 처리하며, 실패 이미지 하나가 전체 발행을 영구 차단하지 않도록 결측 정책을 둡니다.

초기에는 불변 generation별로 필요한 분포·매핑을 완성합니다. REC-001에서 generation당 데이터량을 `Σsurface(p 대상 수 × p 비영 좌표 수 + h 대상 수 × h 비영 좌표 수 + 피드 매핑 수)`로 산정합니다. 하루 쓰기량은 해당 합 × 하루 발행 수, 상주 저장량은 해당 합 × 보존 generation 수로 구분하고 validation manifest·모델 등록·인덱스·로그·요청 기반 userRecommendList·delivery·event 비용을 별도로 더합니다. 전체 p는 최대 K행이므로 저장량 감소를 전제하지 않습니다. REC-017에서 분포 로딩·후보 검색·정렬과 적재 동시 부하를 측정하고 초과 시 대상 범위·검색 상한·발행 주기를 조정합니다. 분포 압축·공유 snapshot은 별도 검증 후 도입합니다.

## 발행과 API

새 generation의 userFeedCluster·userProfileCluster·feedCluster 행을 작은 트랜잭션으로 적재하고 분포 상태 manifest를 대조한 뒤 클러스터 버전, weight 유한성·합계, 중복·누락, 예정 viewer와 profile candidate 처리 완료, 지원되는 servingPolicyVersion을 검사합니다. 검증된 ready generation에 대해서만 `recommendAiHead.revision`의 compare-and-swap과 published 상태 변경을 같은 트랜잭션에서 커밋합니다. 발행 전에 원천별 처리 watermark와 입력 지연도 검사합니다. `inputFreshUntil = min(필수 원천 completeThrough + 원천별 허용 지연)`이며 기본 지연 한도는 24시간입니다. `serveUntil = min(inputFreshUntil, publishedAt + 24시간)`을 기록하고 기한이 지난 입력의 재발행을 거절합니다. 필수 원천 목록·지연 한도는 bundle에 고정하며 snapshot 생성 시각을 처리 watermark로 대체하지 않습니다. 이전 작업이 최신 결과를 덮어쓰지 않게 합니다. 커밋 응답을 잃으면 head를 재조회해 결과를 판별합니다.

`GET /v1/recommendations/profiles`와 `GET /v1/recommendations/feeds`는 인증된 viewer로 조회합니다. 추천 대상은 각각 profile/userId와 feed/feedId이며 클라이언트가 임의 viewer를 지정하지 않습니다.

1. 첫 요청에서 surface·실험군 head의 generationId를 고정하고, 같은 generation의 분포·매핑을 읽어 위 피드 또는 프로필 선택 정책을 실행한다. bounded fallback까지 포함한 최종 후보 ID 순서를 `userRecommendList`에 고정한다. 다음 페이지는 분포 검색·점수 계산 없이 같은 list를 사용한다.
2. 현재 공개·계정·양방향 차단·surface별 관심 없음·사용자 필터를 검사하고 유효 카드만 일괄 hydration한다. feed는 미디어·삭제·개별 차단도 검사한다.
3. 프로필 대표 피드의 소유자·현재 노출 가능 여부를 검증한다. 대체 카드 규칙은 기존 DTO와 함께 확정한다.
4. 마지막 검사 위치로 cursor를 진행시킨다. 최종 반환 대상·순서·출처를 delivery에 저장하고 viewer 결합 토큰을 발급한다.
5. generation 변경은 진행 중인 list 순서를 바꾸지 않는다. list 수명은 최대 30분이되 generation의 serveUntil을 넘지 않는다. 만료 시 410으로 첫 페이지를 재시작한다. 새 차단·삭제·관심 없음은 기존 list에서도 즉시 적용한다.

cursor·목록 만료, 재시도, 이벤트 부분 성공, 즉시 제외 및 취소의 제안값은 [API 계약](recommendation-api.md)에 통합한다. 이전 문서의 generation-only cursor 대신 fallback 포함 목록을 고정하는 초안이다. 초기에는 동일 primary에서 head와 분포·매핑을 읽고 replica 경로는 일관성 검증 후 적용한다.

`POST /v1/recommendations/events`는 실제 노출·열기를 받고 업무 성공 이벤트는 기존 업무 트랜잭션에서 생성한다. `POST /v1/recommendations/exclusions`와 DELETE 취소는 즉시 제외 상태를 갱신한다. 클라이언트가 보낸 점수·순위·작성자를 신뢰하지 않는다. 피드→작성자 프로필→연락의 context와 귀속은 공통 계약으로 연결한다.

프로필과 피드는 head를 독립 발행·rollback한다. 분포·매핑과 servingPolicyVersion을 함께 되돌리며, 백엔드는 보존된 generation의 정책 구현을 지원해야 한다. 코드 배포 자체의 회귀는 generation rollback만으로 복구되지 않으므로 기존 백엔드 배포 rollback 절차를 별도로 검증한다. rollback은 새 목록에 적용하며 기존 목록의 순위는 만료까지 최대 30분 유지한다. 이전 generation도 백엔드 정책 호환성과 신선도 검사를 통과해야 하며 유효 결과가 없으면 fallback으로 전환한다. 이번 MVP에는 긴급 generation 철회 기능을 추가하지 않는다. 물리 서버 복구 전에도 저장된 결과와 bounded fallback으로 조회하며 필수 권한 검사 또는 delivery 저장 실패는 기본적으로 503이다. 프로필 상세와 메시지 전송은 각각의 최신 권한 검사를 유지한다.

## 리텐션과 검증

신규·저노출 보정은 실제 받은 impression 기준으로 계산합니다. 적합도 하한, 노출 예산, 시간 감쇠를 두고 이미 충분히 노출된 후보를 무기한 boost하지 않습니다. 노출 예산이 soft target이면 집계 지연으로 초과할 수 있음을 기록합니다. 엄격한 상한은 API의 원자적 예약·차감이 필요한 별도 기능입니다.

푸시는 실제 노출 조건 충족 후 기존 알림 경로를 사용합니다. 멱등 키, 수신 동의, 발송 간격을 적용하며 배치 발행을 실제 노출로 간주하지 않습니다. 개인화만 먼저 출시하고 retention boost·푸시는 별도 실험 플래그로 켤 수 있습니다.

피드는 피드 열기·좋아요·스크랩을 별도 측정하고 프로필 성과와 합산하지 않습니다. 프로필 성공 지표는 프로필 CTR, 고유 상대 연락, 수락, 실제 응답, 신규 사용자 무노출률, 노출 집중도, 가입 cohort의 D7/D14입니다. 정답 관찰 기간이 끝나지 않은 사용자·요청을 실패로 세지 않습니다. 귀속 규칙과 cohort 날짜 경계를 버전화합니다. viewer 기준 개인화 실험과 candidate 기준 노출 지원 실험을 분리하고 사용자 간 간섭을 해석에 반영합니다.


2026-11-07 채택한 실험 주지표는 피드의 **배정 viewer당 7일 내 고유 추천 피드 열기 수**, 프로필의 **배정 viewer당 7일 내 생성한 요청에서 7일 내 실제 답장을 받은 고유 상대 수**입니다. fallback과 무행동 사용자도 배정군에 포함합니다. 요청·수락·CTR·D7/D14는 보호·보조 지표로 함께 보며, 주지표를 사후 교체하지 않습니다. E3는 E2와 실제 응답 성과를 비교한 뒤 확대합니다. 수치별 허용 악화폭·최소 개선폭·표본·모집 기간은 실제 baseline을 바탕으로 REC-014에서 고정하고 REC-018의 실험 시작 조건으로 검사합니다. 표본이 부족하거나 결과가 불확실하면 대조군을 유지합니다. 자세한 분모·관찰 종료·판정 규칙은 [온라인 실험 채택 규칙](algorithm-and-experiments.md#온라인-실험-채택-규칙)을 기준으로 합니다.

열기 이벤트는 재열기 원본을 보존하고 CTR에서만 고유 집계합니다. 최근 열기 귀속에는 유효한 재열기도 포함합니다. 실험 배정과 실제 제공 정책은 generation이 없는 fallback에서도 추적하며, userRecommendList 후보 배열 정리와 별개로 delivery 보존 기간까지 배정·정책 메타데이터를 유지합니다.

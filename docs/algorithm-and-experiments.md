# 기존 추천 알고리즘과 실험 기준

원본 코드 검토일: 2026-11-07, 저장·선택 설계 갱신일: 2026-11-11. 코드 기준은 `26GraduationProject/teams@0d3c2945ea487db95f1468a22a922b8af8db3cbf`입니다. 참조 코드는 피드 추천이며 신규 MVP는 피드와 프로필 모두를 지원합니다. 피드 기준선은 재현용으로 보존하고, 목표 운영 경로는 top-M 관심 발행·모델별 현재 피드 매핑과 기존 백엔드의 피드/작성자 선택으로 분리합니다. 기존 코드의 채택 기록과 실제 운영 배포 여부는 구분합니다.

2026-11-11 설계 갱신: 초기 경로는 top-M 관심과 현재 피드 후보의 작성자 선택이다. 아래 원본 알고리즘·기존 E2/E3 reference는 비교 근거로 보존하며 새 DB 계약 구현 완료를 뜻하지 않는다.

## 코드에서 확인한 구성

| 구성 | 확인한 동작 | 재사용 방향 |
| --- | --- | --- |
| `pipeline/embedders.py` | CLIP ViT-L/14, SigLIP 2 SO400M 378, DINOv2 래퍼 | 인코더 어댑터, 정확한 checkpoint와 전처리 버전 추가 |
| `pipeline/extract_embeddings.py` | 피드 첫 이미지, 여러 모델, FP16 파일, checkpoint·incremental 병합 | 변경 이미지 작업으로 전환, 모델별 순차 실행 |
| `pipeline/clustering_factory.py`, `main.py` | 정규화, K-means, 신규 경로는 최종 중심점으로 재할당 | 불변 cluster bundle로 보존 |
| `pipeline/recommender/features.py` | 사용자 × 클러스터의 34개 feature, 행동 기반 선호 벡터 | 재현 baseline, 시점 일관성·감쇠·취소 처리 보강 |
| `pipeline/recommender/train.py` | 사용자 단위 softmax 분포 목적함수의 LightGBM | 기존 모델 재현, 프로필·응답 평가와 구분 |
| `pipeline/recommender/recommend.py` | SigLIP 2, K=1000, 상위 50군집, 최신 피드 500개, 작성자당 최대 2개 | p 생성은 배치, 피드 selector는 기존 백엔드로 이식. 원본은 reference로 보존 |
| `pipeline/recommender/tendency.py` | 행동 집중도·활동량에 따른 규칙 기반 탐색 | 학습 artifact 없는 경우의 별도 기준선 |
| `pipeline/recommender/train_cf_model.py` | 사용자·작성자 및 군집 관계를 활용한 CF/SVD 실험 | 후속 비교군, 현재 채택안으로 간주하지 않음 |
| `pipeline/recommender/api.py` | 로컬 snapshot, 메모리 TTL cache, 피드 ID 반환 | 계약 참고용. 운영 요청 경로는 기존 백엔드로 통합 |
| `experiments/viewer/` | 군집·추천·비교·성향·평가 화면 | 불변 run 비교 화면으로 확장 |

참조 코드에서 채택한 알고리즘은 다음 순서입니다. 아래는 기존 코드 동작이며 변경 후 백엔드 구현이 완료됐다는 뜻은 아닙니다.

1. 피드 대표 이미지의 SigLIP 2 벡터를 1,000개 군집에 할당한다.
2. 사용자별 행동·최근성·연락·군집 작성자 구성 등의 34개 feature를 만든다.
3. LightGBM 점수에 softmax를 적용해 군집 배분 비율을 얻는다.
4. 상위 50개 군집에 500개 슬롯을 배분한다.
5. 군집 안은 최신순으로 선택하고 작성자당 최대 2개로 제한해 섞는다.

별도 `feed_faiss.py`의 CLIP 유사 검색은 위 채택 경로와 다릅니다. 2026-11-07 사용자가 제공한 출력에서 RTX 5080 16GB를 확인했으므로 이미지 추론은 GPU 기준으로 먼저 측정합니다. 기존 SigLIP 모델의 이 서버 처리량과 CPU 성능은 아직 확인하지 않았습니다.

## 분포 발행과 백엔드 선택의 분리

2026-11-11 채택 구조는 전체 p를 artifact에, top-M 재정규화 비중을 DB에 발행한다. 피드 매핑은 이미지 모델별 현재 상태이며 관심 generation과 독립적으로 갱신한다. 기존 백엔드가 최종 대상을 선택하고 h·고정 목록·별도 추천 서버는 초기 경로에서 제외한다.

| 처리 | 배치·DB | 기존 백엔드 |
| --- | --- | --- |
| 공통 | 모델 관계·top-M 형식·완료 관심 generation, 모델별 현재 매핑 | 요청 내 head/모델 고정·신선도·자격·revision 검사 |
| 피드 | 최대 storedM개의 ratio·clusterRank | top-N 재정규화·슬롯 배분·작성자 상한·부족분 보충 |
| 프로필 | 같은 관심 데이터·피드 후보 조회 방식 | 후보 풀의 작성자 중복 제거 후 사람 수 기준 선택·대표 작품 |

프로필은 최종 피드 페이지를 dedupe하는 것이 아니다. 같은 사람의 여러 게시물로 점수를 합산하지 않는다. h 기반 포트폴리오 유사도와도 다른 의미다. 상세 규칙·한계는 [MVP 설계](mvp-design.md#추천-알고리즘)를 따른다.

E0는 원본 입력·반올림·후보를 보존한다. 새 정책은 같은 평가 snapshot·예산·자격·피드백·정책에서 Python reference와 backend를 비교한다. 운영의 현재 매핑은 변하므로 평가 때 사용한 mapping snapshot은 artifact로 별도 고정한다. 실제 DB 읽기량과 로컬 selector의 searchedRows를 동일시하지 않는다.

## 학습 정답의 의미

`data.build_events()`는 최초 연락 직전 10분 안에 본 상대 피드를 연결합니다. `features.future_labels()`는 연락 한 건의 무게를 연결된 피드에 나눈 뒤 사용자별 군집 분포로 정규화합니다. `train.build_groups()`는 미래 정답이 있는 사용자를 중심으로 학습 그룹을 구성합니다.

따라서 모델 출력은 군집 간 상대적 배분이며 개별 상대에 대한 절대 연락·응답 확률이 아닙니다. 피드 조회와 연락의 시간적 연관은 추천의 인과 효과와 구분합니다. `source=explore`는 기존 AI 모델에서 과거 반응 없는 군집이라는 표시이며 탐색 예산 보장을 뜻하지 않습니다.

## 재현과 확장에서 분리할 사항

- `build_cluster_table()`은 전체 임베딩으로 중심 표현을 만들고 as-of 인자를 받지 않는다. 과거 평가에는 미래 콘텐츠가 포함될 수 있으므로 encoder·cluster fit cutoff와 feature cutoff를 분리한다.
- 프로필 조건과 삭제·eligibility는 현재 상태를 읽는다. 과거 상태가 없으면 해당 replay를 현재 상태 기준 평가로 표시하고 완전한 과거 시점 재현이라고 주장하지 않는다.
- `data.load_raw()`는 캐시가 없으면 전체 행동 조회와 메시지 `GROUP BY`를 수행한다. 실험 모드의 캐시 누락이 프로덕션 조회로 연결되지 않도록 fail-closed로 바꾼다.
- `userActionLogId`를 이용한 탐색은 현재 허용 컬럼에 없고, ID와 시간의 단조 관계를 가정한다. 현재 확인한 `(location, createdAt)` 인덱스를 고려한 제한된 추출 계획으로 대체하되 데이터 조회 전에 승인받는다.
- 기존 임베딩 재사용 키는 주로 feedId이므로 같은 피드의 이미지 수정과 encoder 전처리 변경을 별도로 식별해야 한다.
- `paths.MODELS[3].serving_k=500`과 채택 추천의 K=1000은 서로 다른 artifact 경로다. 이를 현재 DB 상태로 단정하지 않고 bundle 검증에서 불일치를 차단한다.
- 기존 FAISS index와 mapping 파일은 각각 교체된다. 새 발행은 여러 파일을 불변 디렉터리에 완성한 후 하나의 manifest 포인터로 전환한다.
- 학습·추론 상수의 변경과 원본 baseline을 구분한다. baseline을 수정해 놓고 과거 결과를 재현했다고 표시하지 않는다.

## 기존 DB 스키마와 코드 차이

사용자가 제공하고 생성했다고 안내한 feedAiModel·feedCluster·userFeedAiModel·userFeedCluster를 재사용한다. feedCluster는 모델별 현재 이미지 분류, 보완한 userFeedCluster는 generation별 top-M 관심 비중을 담당한다. 신규 핵심 테이블은 recommendAiGeneration·recommendAiHead 두 개다. generation은 기존 모델 ID와 별개인 데이터 발행 단위다. 구 feedClusterId를 clusterId로 해석하거나 weight가 없는 기록을 모델 분포로 간주하지 않는다. [저장 스키마](storage-schema.md)의 모델 관계·manifest·전환 규칙을 따른다.

참조 코드의 user_cluster_affinity.py는 userFeedCluster에 userId·feedAiModelId·clusterId를 INSERT하고 viewer도 같은 컬럼을 SELECT한다. 제공 DDL은 userId·userFeedAiModelId·feedClusterId이므로 그대로 실행할 수 없다. 기존 upload_clusters.py의 model 단위 delete/replace와 batch_assign의 변경 처리도 현재 매핑의 유일성·revision 갱신 및 관심 generation 불변성에 맞춰 전환해야 한다. 참조 코드는 보존하고 새 adapter를 REC-005·012에서 작성한다.

## 버전 계약

DB의 `feedAiModelId` 하나에 모든 버전을 압축하지 않습니다. 같은 인코더라도 군집 개수·중심점·학습 데이터가 바뀌면 cluster version이 달라집니다. 다음 항목을 하나의 불변 bundle manifest로 묶습니다.

```json
{
  "bundleId": "interest-model-v1-example",
  "feedAiModelId": "REQUIRED_EXISTING_MODEL_ID",
  "userFeedAiModelId": "REQUIRED_EXISTING_USER_MODEL_ID",
  "encoder": {
    "name": "ViT-SO400M-14-SigLIP2-378",
    "checkpointRevision": "REQUIRED",
    "weightsSha256": "REQUIRED",
    "preprocessVersion": "REQUIRED",
    "dimension": "VERIFY_FROM_ARTIFACT"
  },
  "cluster": {
    "version": "REQUIRED",
    "k": 1000,
    "centroidsSha256": "REQUIRED",
    "fitDatasetVersion": "REQUIRED"
  },
  "ranker": {
    "version": "REQUIRED",
    "modelSha256": "REQUIRED",
    "featureSchemaVersion": "REQUIRED"
  },
  "inputContract": {
    "requiredSources": ["REQUIRED_SOURCE_NAME"],
    "maxInputLagSecondsBySource": { "REQUIRED_SOURCE_NAME": 86400 }
  },
  "fullDistributionFormat": "full-nonzero-v1",
  "servingDistribution": {"preferenceFormatVersion": "top-m-renormalized-v1", "storedM": 50},
  "codeCommit": "REQUIRED"
}
```

위 JSON은 새 DB 연계를 위한 목표 계약 예시이며 현재 로컬 bundle v1 validator에 넣을 실행 파일이 아닙니다. 런타임 선택 정책은 head에서 지정하고 run에는 실제 정책을 별도 기록합니다. placeholder, 차원·feature 순서·hash 불일치, 다른 버전의 cluster ID 혼합이 있으면 로드를 거절합니다. ranker가 없는 규칙 baseline은 별도 kind로 명시하고 학습된 모델과 구분합니다.

실험 run은 bundle, full p·top-M·retained mass·피드 매핑 snapshot (후속 h 실험이면 h도 포함), servingPolicyVersion, 후보 검색 예산·분포 로딩량·결측 처리, 평가 정의, seed, 배치와 백엔드 코드 버전, 의존lock, 실행 환경, 시각, status, metrics, artifact 위치를 고정합니다. 재실행은 새로운 run입니다. 입력·결과 파일에 checksum을 붙이고, 집계 지표 외에 예측 순위와 사용자별 지표를 남깁니다.

## Feature 의미와 모델 호환성

기존 ranker의 입력은 `legacy-v1` 의미로 보존한다. 시간 감쇠·반복 상한·취소 반영 방식·정규화·결측 처리 등 값의 의미가 바뀌면 feature schema version을 바꾸고, ranker가 선언한 schema와 다르면 로드를 거절한다. 컬럼 이름·순서·차원이 같은 것만으로 호환 처리하지 않는다.

REC-010의 새 집계는 초기에는 정책·반복 억제·cold start용 입력으로 분리한다. 기존 ranker 입력에 연결하려면 REC-004·006에서 동일 snapshot의 baseline 입력·예측·순위를 보존하고, REC-014에서 변경 입력의 결측률·분포·예측·순위 변화를 비교한다. 새 의미에 맞춘 재학습·보정 또는 검증된 호환 adapter를 별도 bundle로 등록한 경우에만 연결한다. 원본 artifact가 없으면 호환성 판정도 미완료이며 규칙 baseline만 사용할 수 있다.

## 비교할 실험

| 실험ID | 변경점 | 고정할 조건 |
| --- | --- | --- |
| E0 | 기존 채택 알고리즘 재현 | 원본 snapshot·모델·후보와 집계 정의 |
| E1 | 관심 피드 후보 풀에서 작성자 선택 (초기안) | 같은 snapshot·예산·자격, 사람 수 기준 비교. 기존 최종 피드 순서 dedupe와 구분 |
| E2 (후속) | 순방향 선호와 개별 상대의 직군·지역·분야·페이 조건 | E1 비교 시 후보를 고정. 새 h 역조회 공급원은 별도 조건으로 기록 |
| E3 (후속) | 역방향 선호와 결합 | E2와 동일한 후보 ID·p/h snapshot·자격 조건·고유 profile 수 |
| E4 | 실제 노출 기반 반복 제한과 신규 탐색 | E3, 탐색 예산과 적합도 하한 기록 |
| E5 | 인코더·런타임 비교 | 같은 이미지 집합·평가 snapshot·policy |

피드 운영 개선 실험은 F1(현재 자격·반복 억제), F2(피드 소비 신호 기반 정책)처럼 별도 run 계열로 기록합니다. F2의 목표·label은 아직 미확정이며 기존 연락 label과 숫자를 직접 비교하지 않습니다. 피드와 프로필은 독립 head·정책을 가지며 같은 관심 generation을 공유할 수 있습니다. top20/top50 정책 실험은 공통 top50 데이터로 비교합니다.

포트폴리오 h 역조회는 기존 최신 피드의 작성자 투영과 다른 후보 정책입니다. E1의 재현과 새 후보 검색의 coverage/Recall을 따로 보고하고, E2/E3의 신규 후보 실험에서는 동일한 h 역조회·fallback 결과를 고정합니다. 후보 공급원과 양방향 결합을 동시에 바꾼 결과로 역방향 효과를 단정하지 않습니다.

E0는 기존 피드 지표를 유지합니다. E1 이후에는 같은 수의 고유 프로필을 비교하고 cluster Recall과 profile Recall을 혼동하지 않습니다. 후보 집합을 바꾸는 실험에서는 검색 Recall과 최종 순위 품질을 별도로 측정합니다.

비교 지표는 다음 세 종류로 나눕니다.

- 품질: 고유 상대의 Recall@K·Hit@K·NDCG@K, 사람의 미감·협업 적합도 평가. label이 성립하는 cohort에 한정한 지표임을 표시한다.
- 분배: 신규·저활동 사용자 candidate coverage, 실제 무노출률, 노출 집중도, 반복, fallback률. 오프라인 후보 포함을 실제 노출이라고 부르지 않는다.
- 비용: 배치의 이미지 처리량·분포 계산·DB 적재량과 시간, 백엔드 첫 목록의 검색 쿼리·스캔행·분포 전송량·내적/정렬 시간·메모리·p95, 다음 페이지 조회 비용을 분리한다. 요청 부하와 배치 동시 실행 시 기존 업무 영향을 측정한다.

평가 데이터는 train·validation·test를 시간으로 분리하고, test를 보고 정책을 선택했다면 다음 미사용 기간 또는 온라인 실험에서 재평가합니다. 최종 모델을 validation까지 포함해 재학습하면 온도 등 보정용 데이터의 처리도 기록합니다. 응답 관찰 기간이 끝나지 않은 사례는 실패로 확정하지 않습니다. 신규·무행동 사용자도 포함하는 전향적 계측을 별도로 준비합니다.

## 온라인 실험 채택 규칙

R-04·07은 하나의 채택 계약으로 처리한다. 오프라인 재현 점수는 후보 정책을 거르는 자료이며, E3 양방향 추천의 추가 가치는 E2 대조군과 실제 응답 성과로 판단한다. 현재 초기 경로는 E1이며 E2/E3는 후속 실험이다. E3 통과는 초기 피드·프로필 출시 조건이 아니다.

배정은 각 surface의 첫 실험 대상 조회에서 **응답을 만들기 전** `(experimentId, viewerId)`로 고정한다. 해당 viewer의 최초 배정부터 7일을 활동 관찰 창으로 두고, `recAssignment` 저장 이후 실패 응답·fallback·무행동 사용자도 배정군 분모에 남긴다. 배정 저장 이전 실패는 별도 API 오류로 보고한다. 결과가 잘 나온 노출 사용자만 사후 선택하지 않는다. MVP는 같은 viewer가 피드·프로필 개인화 실험에 동시에 참여하지 않도록 실험 설정으로 분리한다. candidate 지원·푸시는 별도 실험이며 수신자 간 간섭은 결과의 한계로 기록한다.

| 영역 | 채택할 주지표 | 보호·보조 지표 |
| --- | --- | --- |
| 피드 | 배정 viewer당 7일 내 추천 피드 `item_open`의 고유 feedId 수. 같은 피드 재열기·다른 delivery 중복은 한 번, 열기가 없는 viewer도 분모 포함 | 좋아요·스크랩, 고유 열기 CTR, 빈 목록·fallback률, 반복·노출 집중도, API 오류·p95 |
| 프로필 | 배정 viewer당 7일 내 생성한 연락 요청 중 요청 후 7일 내 실제 첫 답장을 받은 고유 상대 수. 시스템 메시지 제외 | 요청 수, 수락률, 요청당 실제 답장률, 신규 사용자 무노출률, 차단·신고, API 오류·p95 |

프로필 주지표는 배정 viewer의 유효 업무 요청 전체를 사용한다. 특정 surface에 마지막 열기가 귀속됐는지로 주지표 표본을 제거하지 않는다. surface별 귀속 성과는 진단용으로 별도 보고한다. E2/E3는 같은 자격·후보 공급 조건으로 비교하고, 활동량·신규 여부별 결과도 확인한다. 피드의 `owner_profile_open`은 피드 열기 주지표에 합산하지 않는다.

요청·답장 관찰을 끝까지 기다리고 늦은 이벤트 허용 48시간이 지난 뒤 확정한다. 피드는 viewer별 7일 + 48시간, 프로필은 viewer별 7일 활동 창 + 마지막 요청의 최대 7일 응답 창 + 48시간 후 최종 판정할 수 있다. D7/D14는 별도 cohort 보조 지표이며 주지표를 결과 확인 후 교체하지 않는다.

실험 시작 전 REC-014에서 버전이 고정된 실험 계획을 작성하고 REC-018에서 다음 항목을 확인한다.

- 대조군·처리군·배정 버전, 주지표 계산식, 최소 의미 개선폭, 보호 지표별 허용 악화폭, 필요한 표본 수, 모집 종료일, 최종 관찰 종료일을 기록한다. 실제 baseline·트래픽을 확인하기 전 개선폭·표본 수를 임의 수치로 채우지 않는다. 미기입 상태에서는 mock·오프라인 개발과 baseline 계측만 진행하고 효과 판정용 실험은 시작하지 않는다.
- 기본 통계 계획은 viewer 단위 비교, 95% 신뢰구간, 유의수준 0.05·검정력 0.8 기준의 사전 표본 산정이다. 반복 측정은 viewer로 묶고, 분포에 맞는 산정·추정 방법을 고정한다. 여러 처리군을 동시에 비교하면 다중 비교 처리도 미리 정한다.
- **확대:** 사전 표본·관찰 조건 충족, 주지표 개선 신뢰구간 하한 > 0, 개선 추정값 ≥ 최소 의미 개선폭, 보호 지표 기준 통과를 모두 만족할 때만 가능하다.
- **중단:** 권한 위반은 즉시 중단한다. 그 밖의 오류·품질 악화 중단 조건과 중간 점검 방식은 실험 계획에 미리 고정한다. 성공 여부는 반복 조회해 조기 선언하지 않는다.
- **불확실:** 모집 종료일까지 목표 표본을 확보하지 못하거나 최종 관찰 종료 후 개선을 판단할 수 없으면 대조군을 유지하고 결과를 탐색적으로 기록한다. 같은 실험을 유리한 결과가 나올 때까지 연장하거나 자동 확대하지 않는다. 추가 검증은 새 계획으로 시작한다.

배정은 기존 배정 저장소 또는 동등한 영속 기록과 request/delivery의 experimentId·assignmentVersion·arm으로 직접 추적한다. listId는 사용하지 않는다. 실제 generation·head revision·정책·typed target·순위·대표 피드·fallback을 함께 남긴다. generation 없는 fallback도 배정은 유지하고 실제 제공한 fallback 정책 버전을 기록한다. 같은 arm 이름을 다른 실험에서 재사용해도 구분되어야 한다.

## 후속 실험의 범위

- **R-06:** 자신의 포트폴리오를 상대 선호로 혼합하는 계수는 초기 운영값 **0**으로 둔다. 행동 부족 시 직군 사전분포·메타데이터 fallback을 사용하며, h 기반 비교는 후속 실험에서만 사용한다. 포트폴리오 선호 혼합은 REC-011·014에서 0과 비교하고 직군 조합·무행동·포트폴리오 없음 cohort의 실제 응답 성과를 확인한 후 별도 정책으로 채택한다.
- **R-09:** E4는 REC-015의 별도 실험이다. 오프라인 Recall·NDCG는 관측된 정답 재현만 뜻하며 과거 미노출 후보를 실제 실패로 단정하거나 해당 수치만으로 E4를 기각·확대하지 않는다. 오프라인에서는 적합도·coverage·반복을 확인하고, 효과는 고정된 탐색 예산과 대조군을 둔 전향적 실험으로 판단한다. 노출 확률 기반의 반사실 평가 시스템은 이번 MVP 범위에 추가하지 않는다.
- **R-10:** 현재 초기 설계의 profile 후보 공급원은 관심 클러스터의 제한된 피드 후보 작성자와 bounded fallback이다. h 역조회는 후속 대안이다. REC-007·013·014에서 후보 0명 비율, 신규·저활동·직군별 coverage와 후보 Recall을 최종 순위 지표와 분리한다. 조회 예산은 필수지만 별도 검색 서비스나 추가 공급원은 부족이 확인된 cohort의 후속 실험으로 둔다.

## 확보한 자료와 재현 조건

확보한 자료는 소스코드와 기술 설명입니다. Python 54개 파일의 구문 분석에서 오류가 없었습니다. 의존lock, 전용 자동 테스트, `output/`의 학습된 모델·원본 데이터·평가 JSON은 이 코드 snapshot에 없습니다. 구문 확인은 추론·성능·운영 검증이 아닙니다.

원본 artifact가 없는 동안에도 합성 fixture, 명시적인 규칙 baseline, feature 명세, 이벤트·발행·API 계약은 구현할 수 있습니다. E0의 수치 재현은 실제 artifact 확보 후 별도 게이트입니다. SSH 취득이나 대규모 모델 실행은 현재 작업 범위에 포함하지 않습니다.

## 소스

- [모델 정의와 경로](https://github.com/26GraduationProject/teams/blob/0d3c2945ea487db95f1468a22a922b8af8db3cbf/AI_code/pipeline/paths.py)
- [특징량과 정답 생성](https://github.com/26GraduationProject/teams/blob/0d3c2945ea487db95f1468a22a922b8af8db3cbf/AI_code/pipeline/recommender/features.py)
- [학습 목적함수](https://github.com/26GraduationProject/teams/blob/0d3c2945ea487db95f1468a22a922b8af8db3cbf/AI_code/pipeline/recommender/train.py)
- [채택 추천 알고리즘](https://github.com/26GraduationProject/teams/blob/0d3c2945ea487db95f1468a22a922b8af8db3cbf/AI_code/pipeline/recommender/recommend.py)
- [데이터 로딩](https://github.com/26GraduationProject/teams/blob/0d3c2945ea487db95f1468a22a922b8af8db3cbf/AI_code/pipeline/recommender/data.py)

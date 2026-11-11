# 추천 저장구조 단순화 제안 — 최종 검토용

작성일: 2026-11-11 (Asia/Seoul)  
상태: **2026-11-11 구조 채택, SQL·설계 반영. runtime·운영 DB 미적용.**

이 문서는 채택 전 검토 내용을 보존한 이력이다. 아래 “제안/기존 안/첨부 SQL” 표현은 검토 당시를 가리킨다. 이후 사용자가 SQL·설계 반영을 요청했으며 현재 계약은 [저장 스키마](storage-schema.md), [SQL](../sql/004_setup_recommendation_ai_writer.sql), [API draft-0.5](recommendation-api.md)다. 운영 DB 실행 승인은 포함하지 않는다.

채택 시 보완: 프로필은 최종 피드 페이지가 아닌 후보 풀에서 사람 수 기준으로 선택한다. top-M 형식·storedM·retained mass를 구분하고, 목록 없는 반복 억제·A/B 로그는 후속 계약으로 남긴다. 모델별 피드 UNIQUE는 중복/consumer 확인을 전제로 SQL에 기록했다. 신선도 24시간 상한은 이번에 유지한다. 기존 runtime·대시보드는 변경하지 않았다.

## 1. 결정이 필요한 핵심

추천의 첫 구현을 다음 흐름으로 단순화할 것을 제안한다.

```text
안정적인 A/B 배정
  → 실험군의 선택 정책 + 관심 데이터 버전 + 호환 이미지 모델 선택
  → 사용자의 상위 M개 관심 클러스터 조회
  → 같은 이미지 모델의 클러스터별 피드 후보를 제한 조회
  → 현재 공개·삭제·차단·이미지 상태 검사
  → 피드 추천: 관심 비율에 맞춰 선택
     프로필 추천: 후보 피드의 작성자를 중복 제거해 선택
  → 실제 노출·행동을 실험과 연결해 기록
```

주요 변경은 네 가지다.

1. 순서 고정용 `userRecommendList`를 새 서빙 경로에서 제외한다.
2. 프로필은 우선 관심 피드의 작성자를 추천한다. `userProfileCluster`와 양방향 점수는 초기 필수 요소에서 제외한다.
3. 전체 관심 분포는 배치 artifact에 보존하고, 서빙 DB에는 상위 M개만 발행한다.
4. 피드 분류는 이미지 모델별 현재 매핑으로 관리한다. 사용자 관심도를 갱신할 때마다 전체 피드 매핑을 generation별로 복제하지 않는다.

**최종 검토의 핵심은 이 단순화가 현재 제품 요구를 충족하는지다.** 특히 프로필을 “관심 있는 작품을 올린 사람”으로 추천해도 되는지, 변경 가능한 후보 집합과 고정하지 않는 페이지를 허용할지 판단해야 한다.

## 2. 사용자가 확정한 요구와 아직 가정인 부분

### 확정한 요구

| 항목 | 사용자 답변·요청 |
| --- | --- |
| 추천 목표 | 내 관심 클러스터에 맞는 피드·프로필 추천부터 구현 |
| 양방향 추천 | 초기 필수 범위에서 제외 |
| 추천 순서 고정 | 필요 없음 |
| A/B 실험 | 필요함 |
| 서빙 주체 | 기존 백엔드가 DB를 읽고 추천 피드·프로필을 선택 |
| 운영 사용 여부 | 기존 운영 백엔드가 사용 중 |
| 백엔드 소스 위치 | 사용자도 당장은 모름. 이번 리뷰에서 확보하지 못함 |
| 이번 작업 | 구조 리뷰 및 다른 에이전트의 최종 판단을 위한 새 문서 작성 |

### 제안에 포함된 가정 — 사용자 확정 사항이 아님

- 초기 프로필 추천은 “취향에 맞는 최근 작품을 올린 작성자”로 시작한다. 전체 포트폴리오 성향 비교와 동일한 알고리즘은 아니다.
- 동일 요청 안에서는 중복을 제거한다. 페이지 간 완전한 중복 방지와 노출 횟수 제한은 별도 계약으로 정한다. 순서 고정 불필요가 반복 노출 무제한 허용을 뜻하지 않는다.
- 과거 요청의 후보 집합과 결과를 완전히 재현할 필요는 없다고 가정한다. 실험 배정·실제 노출·성과 추적은 보존한다.
- M=50은 기존 알고리즘과 연결되는 출발점이다. 최적값·성능 보장·사용자 확정값이 아니다.
- 기존 분석·실험 기능을 재사용할 수 있는지 모른다. 이 문서의 추천 테이블 수가 A/B 전체 구현에 필요한 테이블 수를 뜻하지 않는다.

## 3. 실제 확인한 사실과 한계

2026-11-10 리뷰 중 SSH 공유 연결을 경유해 MySQL 8.4.9의 메타데이터를 조회했다. 기존 추천 테이블 네 개는 `SHOW CREATE TABLE`로 확인했다. 업무 행, 실제 분포, `COUNT(*)`, 실행 계획 및 성능은 조회·측정하지 않았다. 2026-11-11 문서 작성 시 DB를 다시 조회하지 않았다.

| 테이블 | 당시 직접 확인한 구조 |
| --- | --- |
| `feedAiModel` | `feedAiModelId INT` PK, `isActive`, `createdAt`, `title`, `content` |
| `userFeedAiModel` | `userFeedAiModelId INT` PK, `isActive`, `createdAt`, `title`, `content`. `feedAiModelId` 연결 컬럼 없음 |
| `feedCluster` | `feedClusterId INT` PK, `feedId`, `clusterId`, `feedAiModelId`, `createdAt` |
| `userFeedCluster` | `userFeedClusterId INT` PK, `userId`, `userFeedAiModelId`, `feedClusterId`, `clusterRank`, `ratio DECIMAL(6,5)`, `createdAt` |

기존 네 테이블 모두 InnoDB이며 FK가 없었다. `feedCluster`에는 일반 인덱스 `(feedAiModelId, feedId, clusterId)`, `(feedAiModelId, clusterId, feedId)`가 있었다. `userFeedCluster`에는 `(userId, userFeedAiModelId, clusterRank)` 인덱스가 있었다. 모델별 피드 매핑의 유일성은 기존 인덱스만으로 보장되지 않는다. 실제 중복 존재 여부는 확인하지 않았다.

현재 접속 대상의 기존 네 테이블에는 첨부 SQL의 `generationId`, 직접적인 `clusterId` 추가, 모델 연결, ratio 정밀도 확장 등이 반영되지 않은 상태였다. 신규 `userProfileCluster`, `recommendAiGeneration`, `recommendAiHead`, `userRecommendList`는 메타데이터 결과에 나타나지 않았고 `SHOW CREATE TABLE`도 권한 거절이었다. **신규 네 테이블이 없다고 단정할 수 없다.** 적용 대상 DB·계정·시점이 다른지도 미확인이다.

사용자가 첨부한 변경 기록 SQL은 리뷰 당시 저장소의 [004_setup_recommendation_ai_writer.sql](../sql/004_setup_recommendation_ai_writer.sql)과 내용이 같았다. 이 SQL은 자동 재실행용 마이그레이션이 아니다. 기록 문서가 있다는 사실과 실제 적용 상태를 구분해야 한다.

원시 메타데이터 조회 결과는 리뷰 당시 로컬 `/tmp/inpose-schema-review-2026-11-10.txt`에 남겼다. 다른 환경에서 이 임시 파일을 사용할 수 있다고 전제하지 않도록 핵심 사실을 위에 옮겼다. AUTO_INCREMENT 값으로 실제 행 수를 추정하지 않았다.

## 4. 기존 안에서 비용과 복잡도가 생기는 지점

기존 [저장 설계](storage-schema.md)는 p·h·피드 매핑을 불변 generation으로 묶고, 영역별 head를 선택한 뒤 첫 추천 결과를 `userRecommendList`에 저장하는 구조다.

| 기존 요소 | 이번 요구에서의 판단 | 변경 제안 |
| --- | --- | --- |
| 최대 500개 목록 JSON, 30분 만료·정리·cursor 연결 | 순서 고정 요구가 없어짐 | 새 경로에서 목록 저장 제외 |
| `p(A)·h(B)`와 `p(B)·h(A)`를 함께 계산 | 양방향 입력·결측 처리·조회가 불필요 | 역방향 계산 제외 |
| 전체 비영 p 좌표 저장 | softmax는 대부분의 좌표가 양수일 수 있어 희소 저장이 되지 않을 수 있음 | 전체 p는 artifact, 서빙은 top-M |
| 관심 갱신마다 피드 매핑 전체 복제 | 관심 변화와 이미지 분류 변화는 별개 | 모델별 현재 매핑 공유 |
| 피드·프로필·A/B별 동일 데이터 발행 | 선택 정책만 다를 때도 데이터가 중복될 수 있음 | 데이터 버전과 서빙 정책 분리 |
| `UNIQUE(generationId, surface)` | 단독 PK인 generationId가 이미 유일성을 보장 | 별도 사용 근거가 없으면 제외 |
| h의 사용자별 rank 및 rank UNIQUE | 현재 내적·클러스터 역조회에 필수 아님 | h 도입 시에도 필요성 재검토 |
| 입력·검증 상세 JSON과 다수 버전 필드 | 배치 추적에는 유용하지만 요청마다 필요하지 않음 | artifact 참조 중심으로 축소 가능 |

우선순위는 목록 저장과 반복 적재, 불필요 분포 조회를 줄이는 것이다. generation은 배치당 소수 행이므로 메타데이터 컬럼 몇 개를 삭제하는 것이 큰 용량 절감으로 이어진다고 주장하지 않는다. 긴 문자열 ID와 숫자 타입 변경도 후순위다.

원래 전체 K개를 저장한다는 조건에서 K=1,000, M=50이면 사용자당 관심 행은 최대 1,000→50이 된다. 이는 계산상 95% 감소이며 실제 저장 바이트·지연·품질 개선을 측정한 값은 아니다. 모델별 피드 매핑을 공유하면 관심 generation 보존 개수에 따라 같은 피드 행이 반복 증가하는 것도 피할 수 있다.

## 5. 제안하는 논리 저장 계약

아래는 목표 계약이다. 기존 운영 컬럼을 즉시 삭제하거나 그대로 ALTER하라는 DDL이 아니다. 물리 타입, 기존 행 처리, 새 테이블 격리 여부는 운영 consumer 확인 후 결정한다.

### 5.1 이미지 모델과 관심 모델

기존 `feedAiModel`, `userFeedAiModel`의 등록 역할은 유지한다. 두 모델의 역할이 다르므로 단순히 합치지 않는다.

- `feedAiModelId`는 인코더, 전처리, 이미지 집계 방식, 중심점, K와 clusterId 대응을 고정한다. 의미가 달라지면 새 ID를 사용한다.
- 관심 모델이 어느 이미지 모델의 좌표계를 사용하는지 명시적으로 연결한다. 같은 숫자의 모델 ID가 같은 모델 관계라는 가정은 금지한다.
- 모델 파일 hash·상세 feature 정의는 artifact로 추적할 수 있다. backend가 모델 파일을 로딩할 필요는 없다.
- 새 경로의 선택 기준은 head에 고정한 모델 관계다. 기존 `isActive`는 기존 reader 호환성을 확인하기 전 변경하지 않는다.

### 5.2 `feedCluster`: 모델별 현재 피드 분류

| 논리 필드·키 | 용도 |
| --- | --- |
| `feedAiModelId`, `feedId` | 모델별 피드의 현재 분류를 식별. 목표 유일 키 |
| `clusterId` | 해당 모델 좌표계의 클러스터 번호 |
| `assetRevision` | 실제 분류에 사용한 이미지 버전 |
| `feedCreatedAt` | 원천 피드 게시 시각. 매핑 삽입 시각과 구분 |
| 기존 PK·생성 시각 | 운영 호환에 따라 유지. 추천 의미의 게시 시각으로 사용하지 않음 |

추천용 조회 인덱스 후보는 `(feedAiModelId, clusterId, feedCreatedAt DESC, feedId DESC)`다. 기존 중복·사용처를 확인한 뒤 `(feedAiModelId, feedId)` 유일성을 확보한다. UNIQUE를 지금 바로 추가할 수 있다는 뜻은 아니다.

작성자는 제한된 feed ID를 원천 테이블에서 일괄 조회할 때 가져오는 안을 우선한다. `ownerUserId` 복사와 작성자 전용 인덱스는 실제 조회 비용상 이점이 있을 때 추가한다. `feedCreatedAt`은 클러스터 안 최신순 후보를 제한 조회하기 위한 복사값이므로 다른 중복 컬럼과 동일하게 취급하지 않는다.

이미지 revision의 실제 원천 컬럼·계산 방법은 미확인이다. 이미지 교체를 감지할 수 있는 계약이 필요하며 URL만으로 내용 변경을 항상 감지한다고 가정하지 않는다. 분류 완료 시 clusterId와 revision을 함께 갱신하고, 늦게 끝난 구 이미지 작업이 새 결과를 덮어쓰지 않도록 원천 revision 확인과 동시성 처리를 설계해야 한다. 응답 직전에도 현재 이미지·노출 자격을 검사한다.

이 안에서는 `feedCluster.generationId`를 새 서빙의 분류 기준으로 요구하지 않는다. 관심 배치와 독립적으로 신규·변경 피드를 분류한다. 지원하는 모델마다 매핑을 유지하므로 A/B 또는 rollback용 모델이 늘면 저장량·분류 비용도 늘어난다.

### 5.3 `userFeedCluster`: top-M 관심 분포

| 논리 필드·키 | 용도 |
| --- | --- |
| `generationId`, `userId`, `clusterId` | 관심 발행 버전별 사용자 좌표. 유일 키 |
| `ratio` | 저장한 top-M 안에서 재정규화한 선택 비중 |
| `clusterRank` | 비중 내림차순의 순위. 동률은 clusterId 등 고정 규칙 사용 |
| `(generationId, userId, clusterRank)` | 사용자 한 명의 상위 관심 조회 및 순위 중복 방지 |

정상 분포는 중복 좌표 없이 양수 비중을 가지며 합계 1을 수치 오차 범위에서 만족한다. M 및 재정규화 규칙을 버전 계약에 포함한다. 실제 ratio 타입·정밀도는 업로더의 반올림과 허용 오차를 함께 검토해 정한다. 컬럼만 넓혀도 기존 반올림 손실이 복원되지는 않는다.

전체 p와 잘린 질량 등 분석 자료는 artifact에 보존한다. 원래 확률과 top-M 내 비중을 혼동하지 않는다. top20 대 top50 실험은 공통 top50 데이터를 읽고 top20 정책에서 다시 재정규화할 수 있다. 저장된 M보다 넓은 후보 공간을 실험하려면 새 관심 데이터를 발행해야 한다.

신규·무행동 사용자를 위해 동일한 균등분포 K행을 사용자마다 생성하지 않는다. 관심 정보가 없으면 공통 기본 정책을 사용한다. 발행 검증에서는 예정 사용자와 ready/missing 상태를 구분해 누락을 숨기지 않는다. 검증된 generation에 없는 신규 사용자는 fallback 대상이다.

기존 `feedClusterId`의 업무 의미는 현재 운영 reader/writer를 확인해야 한다. 새 계약은 클러스터 번호인 `clusterId`를 직접 사용한다. 기존 값을 일괄 복사하거나 컬럼 이름만 바꾸는 변환은 제안하지 않는다. 기존 모델 ID·PK·구 컬럼의 호환 유지 방식도 별도 전환 사항이다.

### 5.4 `recommendAiGeneration`: 완료된 관심 데이터의 발행 단위

핵심 정보는 generationId, userFeedAiModelId, 호환 feedAiModelId, top-M 형식 버전, 생성·입력 기준·발행 시각, 상태, 검증 artifact 참조다. 실제 source cutoff가 여러 개면 상세 값은 artifact에 남긴다.

- 한 generation은 완료된 관심 분포 집합을 가리키며 공개 후 수정하지 않는다.
- `surface`에 종속시키지 않아 피드·프로필이 같은 관심 데이터를 공유할 수 있게 한다. 목표나 관심 모델이 실제로 다르면 다른 generation을 선택한다.
- runtime 선택 정책은 generation과 분리한다. 정책만 다른 실험을 위해 데이터를 복제하지 않는다.
- 부분 적재, 모델 불일치, 잘못된 좌표·비중·누락 검증에 실패한 generation은 head에 연결하지 않는다.
- 신선도 한도와 장애 시 fallback은 필요하다. 기존의 고정 24시간 CHECK는 제품·운영 정책으로 재검토하며, 오래된 데이터를 무기한 쓰자는 뜻은 아니다.

### 5.5 `recommendAiHead`: 영역·실험군별 데이터와 정책 선택

목표 매핑은 `(surface, experimentKey, experimentArm) → generationId + servingPolicyVersion`이다. revision 등 동시 발행 제어는 유지할 수 있다. 비실험 default/control 경로도 둔다.

head와 generation의 호환 관계를 요청 시작에 한 번 읽고 요청 끝까지 사용한다. 요청 도중 각각의 최신 active 모델을 다시 찾아 섞지 않는다. 발행은 검증된 generation에 대한 원자적 전환으로 처리하고, 오래된 작업의 덮어쓰기를 막는다. generation은 실행 중 요청과 rollback 보존 기간이 끝나기 전에 정리하지 않는다.

피드 후보 자체는 같은 모델 안에서 갱신될 수 있다. 따라서 같은 generation이라도 시간이 지나면 후보가 달라진다. 과거의 완전한 결과 재현은 보장하지 않는다. rollback 역시 관심·정책·모델 선택의 복구이며, 해당 모델 매핑 전체를 과거 시점으로 되돌리는 기능은 아니다.

## 6. 백엔드 조회와 선택 예시

다음은 새 계약을 설명하는 의사 SQL이다. `:name`은 바인딩 변수를 뜻하며 현재 스키마에 그대로 실행할 SQL이 아니다. 운영에서 실행하거나 EXPLAIN한 적이 없다.

```sql
-- 1. 안정적으로 배정한 arm의 데이터·정책을 한 번 선택한다.
SELECT h.generationId, h.servingPolicyVersion,
       g.feedAiModelId, g.userFeedAiModelId
FROM recommendAiHead h
JOIN recommendAiGeneration g ON g.generationId = h.generationId
WHERE h.surface = :surface
  AND h.experimentKey = :experimentId
  AND h.experimentArm = :arm;
-- 애플리케이션은 상태·입력 신선도·지원 정책·모델 호환성을 검사한다.

-- 2. 사용자 관심을 읽는다.
SELECT clusterId, ratio
FROM userFeedCluster
WHERE generationId = :generationId AND userId = :viewerId
ORDER BY clusterRank
LIMIT :topM;

-- 3. 선택한 각 클러스터의 후보를 제한 조회한다.
SELECT feedId, clusterId, feedCreatedAt, assetRevision
FROM feedCluster
WHERE feedAiModelId = :feedModelId AND clusterId = :clusterId
ORDER BY feedCreatedAt DESC, feedId DESC
LIMIT :candidateLimit;
```

클러스터별 LIMIT가 있는 쿼리를 묶어 왕복을 줄일 수 있다. `clusterId IN (...)`에 전체 LIMIT만 붙이면 특정 클러스터가 후보를 차지할 수 있다. 전체 분포×전체 피드를 조인하고 사용자별 GROUP BY·정렬하는 형태는 초기 조회 경로로 제안하지 않는다.

제한된 ID를 대상으로 feed·user·profile과 차단·공개 상태를 일괄 조회한다. 피드·프로필별 실제 자격 조건은 기존 backend의 업무 규칙을 재사용해야 한다. 후보마다 DB를 한 번씩 조회하는 N+1을 만들지 않는다.

피드는 관심 비율에 맞춰 수량을 배분하고 작성자 상한을 적용한다. 프로필은 같은 후보에서 작성자를 한 번씩 선택한다. 작성자의 피드 개수를 단순 합산해 사람 점수를 높이지 않으며, 해당 작성자를 찾게 한 유효 피드를 대표 작품으로 사용한다. 양쪽 영역의 노출·지표는 별도로 기록한다.

후보를 먼저 제한하고 필터하므로 충분한 결과 수나 전역 최상위 결과를 보장하지 않는다. 추가 탐색 횟수·누적 후보·시간 예산을 정하고, 부족하면 짧은 결과 또는 동일 자격 조건의 기본 추천을 반환한다. M=50, 클러스터당 100개는 기존 reference와 비교하기 위한 예시이며 출시 설정은 부하·후보 부족률·품질로 결정한다.

순서 목록을 없애면 다음 페이지를 요청할 때 선택을 다시 수행할 수 있다. 반복 방지는 최근 노출 기록, 제한된 제외 ID, 클러스터별 탐색 위치 등의 선택지가 있다. 어느 방식을 채택할지는 미정이며 “순서 고정 불필요”만으로 이 계약이 결정되지는 않는다. 완전한 세션 중복 방지가 필요하면 일정한 상태 저장이 다시 필요하다.

## 7. 프로필 h를 보류하는 이유와 다시 도입할 조건

p는 “내가 보고 싶은 작업”, h는 “내가 올린 작업의 분포”다. 서로 같은 정보가 아니다.

| 안 | 프로필 추천 의미 | 비용·한계 |
| --- | --- | --- |
| 제안한 초기안: 피드 작성자 선택 | 관심 클러스터의 작품을 올린 사람 | 후보 조회 공유. 최근 업로드·다작 작성자가 후보를 선점할 수 있음 |
| 대안: h 역조회 후 `Σ p(A,c)h(B,c)` | 전체 작업물 구성이 내 취향에 맞는 사람 | h 집계·저장·역조회 필요. 단방향이면 상대 p와 내 h는 불필요 |
| 기존 양방향 | 나와 상대의 관심이 서로 맞는 사람 | 후보 p·조회자 h·역방향 결측·점수 결합이 추가로 필요. 초기 범위 제외 |

작성자 중복 제거만으로 후보 단계의 다작 편향이 없어지지는 않는다. 오래된 좋은 포트폴리오 누락, 프로필 후보 부족, 특정 작성자 집중이 문제라면 h 기반 대안을 비교한다. h를 유지하는 것이 단순 조회를 더 잘 지원한다는 판단도 가능하다. h 삭제를 동일 알고리즘의 무손실 최적화로 설명해서는 안 된다.

h를 도입한다면 `(모델 또는 h 버전, clusterId, weight DESC, userId)`로 제한된 후보를 찾고 필요한 좌표만 일괄 로딩한다. p와 h는 같은 클러스터 좌표계여야 하지만 갱신 시각까지 같을 필요는 없다. 후보 h를 임의로 잘라 재정규화하면 원래 내적과 의미가 달라진다. 요청마다 전체 feed를 GROUP BY해 h를 재계산하는 대안은 권하지 않는다.

## 8. A/B와 피드백의 최소 계약

`userRecommendList` 제외는 A/B 기록 제거가 아니다. head의 arm 이름만으로도 실험은 완성되지 않는다.

| 정보 | 최소 요구 |
| --- | --- |
| 실험 정의 | experimentId, 적용 영역, 정책·배정 버전, 배정 규칙과 기간 |
| 안정 배정 | 동일 실험의 사용자는 arm을 유지. 배정 시점과 무행동·fallback·조회 실패를 포함하는 모집 분모 추적 |
| 요청 맥락 | requestId, 실제 generationId·feedModelId·policyVersion, arm, fallback 여부·사유 |
| 노출·행동 | requestId와 대상 종류·ID, 실제 impression·open·업무 성공 행동, 발생·수신 시각, 중복 제거 키 |
| 검증 | 클라이언트가 보낸 임의 대상·arm을 그대로 신뢰하지 않고 서버가 제공한 맥락과 연결 |

기존 실험 시스템이 이 기능을 제공하면 재사용한다. 그렇지 않으면 배정 저장 또는 동일 역할의 영속 로그, 요청 맥락·이벤트 저장 경로를 구현해야 한다. 안정 해시 배정만 도입하고 실제 모집·무행동 사용자를 복원할 기록을 생략해서는 안 된다.

노출 검증은 실제 반환한 페이지 대상 기록 또는 서버가 서명한 대상별 맥락 토큰 등으로 설계할 수 있다. 최대 500개짜리 고정 순위 목록 전체를 저장해야만 가능한 것은 아니다. 다만 목록을 없애고도 기존 delivery가 listId를 통해 배정·정책을 찾는 구조를 그대로 둘 수는 없다.

API 응답을 impression으로 세지 않는다. feedId와 userId가 같은 숫자일 수 있으므로 대상 종류와 추천 영역을 함께 기록한다. 실제 요청 시 순위를 계측하는 것과 페이지 간 순서를 고정하는 것은 별개다. 지표·관찰 기간·보존 기간은 출시 전에 정한다. 이전 양방향 협업 실험의 지표를 이번 단순 프로필 추천의 확정 지표로 자동 승계하지 않는다.

## 9. 실제 코드·인덱스에서 확인한 문제

- [upload_clusters.py](../references/teams/AI_code/pipeline/upload_clusters.py)의 모델 교체 경로는 `DELETE FROM feedCluster WHERE feedAiModelId = ?`를 수행한다. 활성 모델의 매핑을 지우고 재삽입하는 실행은 새 구조에서도 조회 공백을 만들 수 있다. 새 모델에 적재 후 head 전환하거나 호환되는 증분 writer로 바꿔야 한다.
- [batch_assign.py](../references/teams/AI_code/pipeline/batch_assign.py)는 모델+피드 기준으로 JOIN·존재 검사·UPDATE를 수행한다. 기존 snapshot형 변경안에 그대로 사용하면 generation을 구분하지 못한다. 제안한 현재 매핑 구조에서도 유일성·revision·동시성 검증을 추가해야 하므로 그대로 재사용 가능하다는 결론은 아니다.
- [data.py](../references/teams/AI_code/pipeline/recommender/data.py)는 전체 로그 조회와 메시지 전역 GROUP BY를 포함한다. 이는 학습·배치용 코드이며 온라인 요청 경로에 옮기지 않는다.
- [feed_selector.py](../inpose_batch/feed_selector.py)는 전체 snapshot 피드를 순회·정렬하고 나서 클러스터별 100개로 자른다. [profiles.py](../inpose_batch/profiles.py)는 fallback에서 전체 사용자 점수를 정렬한다. 이 코드의 searchedRows는 실제 DB 읽기량·전체 계산량 상한이 아니다.
- [참조 API](../references/teams/AI_code/pipeline/recommender/api.py)는 시작 시 모델·캐시를 읽고 메모리 목록을 잘라 반환한다. 현재 운영 백엔드 SQL이라고 볼 근거는 없다.
- 기존 feedCluster의 두 복합 인덱스는 각각 모델+피드와 모델+클러스터 조회를 지원한다. 순서가 다르므로 무조건 중복 인덱스가 아니다.
- 첨부 `(generationId, ownerUserId, clusterId, feedCreatedAt, feedId)` 인덱스는 clusterId를 제한하지 않는 작성자 전체 최신순 조회와 정렬 순서가 다르다. 대표작 조회 목적에 맞춰 재검토해야 한다.

MySQL 인덱스 판단의 일반 근거는 [복합 인덱스](https://dev.mysql.com/doc/refman/8.4/en/multiple-column-indexes.html), [LIMIT 최적화](https://dev.mysql.com/doc/refman/8.4/en/limit-optimization.html), [InnoDB 보조 인덱스](https://dev.mysql.com/doc/refman/8.4/en/innodb-index-types.html) 문서다. LIMIT가 있어도 인덱스 정렬을 사용하지 못하면 정렬 전 읽기량이 클 수 있다. 긴 PK는 보조 인덱스에도 영향을 준다. 실제 실행 계획·효과는 아직 미검증이다.

참조 AI 코드는 저장소에서 관리하지 않는 별도 checkout이다. 다른 환경에 파일이 없다면 위에 적은 확인 사실과 아래 소스 목록을 출발점으로 하되, 운영 코드와 동일하다고 가정하지 않는다.

## 10. 전환 조건과 검증 범위

운영 backend가 사용 중이므로 논리적으로 단순한 구조를 바로 공용 테이블에 적용할 수는 없다.

1. 운영 reader/writer, 모델 isActive 사용처, feedClusterId 의미, 현재 배치 스케줄과 권한을 확인한다.
2. 실제 적용 DB의 스키마와 첨부 SQL 적용 여부를 다시 대조한다. 메타데이터 가시성 제한을 해소할 증거가 필요하다.
3. 기존 중복·구 행을 처리할 계획과 writer 전환 순서를 정한다. 필요하면 새 서빙 테이블을 격리해 검증한다. 격리 여부는 미결정이다.
4. 완성된 관심 generation 발행, 모델 호환성, 이미지 갱신 경쟁, 현재 자격 검사, fallback을 검증한다.
5. A/B 배정·실제 노출·성과 연결을 함께 검증한다. 목록 제거로 기존 listId 경유 추적이 끊기지 않아야 한다.
6. 대표 분포에서 읽은 행·전송량·첫/후속 페이지 지연·후보 부족률·작성자 집중도를 측정한다. 모델별 매핑 보존과 rollback 시 유효 후보도 확인한다.
7. 전환 완료 후 사용하지 않는 컬럼·인덱스·테이블을 별도 정리한다. 이번 제안은 DROP 승인이 아니다.

현재 프로젝트의 프로덕션 접근 규칙은 스키마·인덱스 메타데이터 확인은 가능하고, 실제 데이터 조회는 구체적인 SQL·범위를 먼저 제시해 승인받는 것이다. 이 문서는 데이터 조회·DDL·GRANT·배포 실행 승인이 아니다.

## 11. 독립 리뷰 결과와 최종 검토 질문

이번 리뷰에는 주 에이전트와 세 서브 에이전트가 참여했다.

| 관점 | 판단 |
| --- | --- |
| 저장구조 | 목록 저장 제거와 중복 snapshot 축소에 동의. h는 전체 포트폴리오 조회용 집계로 가치가 있어 조건부 유지 의견 |
| 쿼리 | 제한된 피드 후보를 공유하고 프로필은 작성자로 투영하는 경로가 가장 단순. 기존 writer와 운영 reader 호환 확인 필요 |
| 알고리즘 | top-M 서빙, 단방향 전환, 작성자 기반 프로필 baseline에 동의. h 생략의 품질·후보 의미 변화는 명시해야 함 |
| 주 에이전트 | 모델별 현재 피드 매핑과 관심 generation을 분리하는 안을 우선 권고. 모델 좌표계 일치와 완료된 p 공개는 유지 |

주 에이전트의 매핑/관심 갱신 분리안을 저장·알고리즘 에이전트가 추가 검토했다. 두 에이전트 모두 동일 batch snapshot 강제가 알고리즘상 필수는 아니라고 판단했다. 공통 조건은 불변 모델 의미, 요청 내 모델 호환성, revision 갱신 경쟁 처리, 완료된 관심 데이터만 공개, 실험 맥락 기록이다. 이 합의는 운영 검증이나 최종 채택을 대신하지 않는다.

다음 검토자는 특히 아래 항목을 판단해 주면 된다.

1. 프로필을 관심 피드 작성자로 추천하는 의미가 제품 요구에 충분한가? h를 처음부터 유지해야 할 구체적 근거가 있는가?
2. 상위 M개 재정규화 분포로 충분한가? 목표 실험이 더 넓은 분포를 요구하는가?
3. 모델별 현재 매핑과 관심 generation의 분리가 적절한가? 과거 후보 재현을 포기할 수 없는 요구가 있는가?
4. head로 데이터·정책을 분리했을 때 필요한 최소 필드와 동시 발행 보장은 무엇인가?
5. 목록 저장 없이 페이지 이동·반복 노출 요구를 충족할 수 있는가? 필요한 상태가 있다면 최소 범위는 무엇인가?
6. 기존 실험·로그 시스템을 재사용할 수 있는가? 없다면 배정·요청·노출·성과 기록의 최소 구현은 무엇인가?
7. 코드·스키마 근거가 있는 비효율과 실제 측정이 필요한 가설이 명확히 구분되어 있는가?
8. 운영 consumer 미확보 상태에서 진행할 수 있는 작업과 진행하면 안 되는 변경을 구분했는가?

### 다른 에이전트에게 전달할 요청문

> 이 문서는 Inpose 추천 저장구조 단순화 제안이다. 확정 요구는 관심 클러스터 기반 피드·프로필 추천, 순서 고정 불필요, A/B 필수다. 운영 backend는 사용 중이나 소스는 미확보다. 제안의 채택을 전제하지 말고, 각 핵심 변경을 채택/수정/보류로 판정하라. 특히 h 생략, top-M, 모델별 현재 매핑과 관심 generation 분리, 목록 없는 페이지·실험 추적을 검토하라. 문제를 지적할 때 구체적인 실패 시나리오, 근거, 가장 작은 수정안, 판단에 추가로 필요한 증거를 적어라. 실제 코드로 확인한 사실과 설계 가정을 구분하고, 측정하지 않은 성능·품질을 단정하지 말라. 운영 DB나 파일을 변경하지 말고 리뷰 결과를 반환하라.

## 12. 근거 자료

- [기존 저장구조 문서](storage-schema.md): 이전 불변 generation·h·목록 저장 계약과 기존 스키마.
- [첨부와 동일했던 변경 기록 SQL](../sql/004_setup_recommendation_ai_writer.sql): 검토 대상. 새 제안을 구현한 SQL이 아님.
- [기존 API 계약](recommendation-api.md): listId 경유 추적, 페이지, 배정·노출 계약. 채택 후 변경이 필요한 문서.
- [기존 MVP 설계](mvp-design.md), [작업 계획](work-plan.md): 양방향·전체 분포·snapshot을 전제로 한 이전 계획.
- [관심 분포 검증](../inpose_batch/distribution.py): 현재 full-distribution 계약. top-M 도입 시 형식 버전과 검증 변경 필요.
- [프로필 reference](../inpose_batch/profiles.py): h 집계, 순방향·역방향 계산, 대표 피드 선택.
- [피드 reference](../inpose_batch/feed_selector.py): 비율 배분과 작성자 제한.
- [기존 추천 알고리즘](../references/teams/AI_code/pipeline/recommender/recommend.py): K=1000, top50 재정규화, 클러스터 내 최신순 baseline. 품질 수치는 이번 리뷰에서 재현하지 않음.
- [배치 artifact·run 계약](bundles-and-runs.md): 전체 분포·입력·모델 추적을 DB 밖에서 보존할 기존 기반.

검토 이후의 채택 계약은 상단 링크를 따른다. SQL·설계 반영과 runtime 구현·DB 적용·실제 성능 검증을 구분한다.

# 프로필·피드 추천 API 계약 초안

버전: `draft-0.4` · 기준일: 2026-11-07 · 상태: 리뷰 후 계획 결정 반영, 미구현.

이 문서는 기존 GCP 백엔드와 앱·웹 사이의 새 계약 제안이다. 기존 서비스의 라우트·인증 미들웨어·카드 DTO는 아직 대조하지 않았다. 아래 경로와 필드명을 이미 운영 중인 것으로 해석하지 않는다. 채택한 계획 규칙과 실제 서비스에서 확인할 항목은 [계약 결정과 남은 확인 사항](open-contracts.md)에 모았다. 모델이나 실험 산출물이 없어도 이 계약으로 mock 응답과 계측을 개발할 수 있다.

이 문서의 API는 **전부 기존 백엔드가 제공하는 기능**이다. 추천 배치는 DB에 선호·포트폴리오 분포와 피드 클러스터 매핑을 쓰고 종료한다. 기존 백엔드가 이 값으로 후보 선택·정렬을 수행하며 별도 추천 HTTP/RPC 서버를 띄우지 않는다. 아래 GET 경로는 논리 계약을 설명하는 초안이다. 기존 프로필·피드 목록 API 내부의 조회 구현 교체를 우선하고, DTO·페이지·계측 호환성을 대조한 뒤 필요한 경우에만 기존 백엔드에 경로를 추가한다.

## 1. 범위와 책임

| 항목 | 프로필 추천 | 피드 추천 |
| --- | --- | --- |
| `surface` | `profile_discovery` | `feed_discovery` |
| 추천 대상 | 다른 사용자 | 개별 피드 |
| 대상 키 | `userId` | `feedId` |
| 대표 이미지 | `representativeFeedId`는 선택적 표시 보조값 | 피드 자체의 이미지 |
| 중복 제거 | 목록 안에서 같은 사용자 한 번 | 목록 안에서 같은 피드 한 번 |
| 같은 작성자 여러 카드 | 불가 | 허용. 작성자별 상한은 정책 버전으로 관리 |
| 관심 없음 기본 범위 | 해당 surface의 해당 사용자 | 해당 surface의 해당 피드만 |
| 주요 품질 지표 | 프로필 열기, 연락, 수락, 답장 | 피드 열기, 좋아요, 스크랩. 연락은 별도 보조 지표 |

두 surface는 임베딩·이벤트 처리·발행 코드를 공유하지만 추천 목록, 활성 generation, 실험 배정, 지표를 분리한다. 피드 출시가 프로필의 양방향 모델 완료를 기다릴 필요는 없다. 프로필에서 대표 피드를 눌렀다고 피드 추천 노출이 추가된 것으로 세지 않는다.

- 물리 서버의 예약 배치: p·h·피드 클러스터 매핑을 불변 generation으로 MySQL에 적재하고 검증 후 활성 포인터를 바꾼다. 최종 추천 ID 목록을 사전 저장하지 않으며 사용자 요청은 받지 않는다.
- 기존 백엔드: 분포 기반 후보 검색, 피드 슬롯 배분·정렬, 프로필 양방향 점수, 최신 자격 검사, 카드 조회, userRecommendList 페이지 고정, fallback, delivery·추적 토큰 발급을 담당한다. 모델 추론이나 배치 서버 호출은 하지 않는다.
- 앱·웹: 응답 순서를 유지하고 실제 표시·클릭을 보고한다. 클러스터나 점수로 재정렬하지 않는다.
- 좋아요·스크랩·팔로우·메시지는 기존 업무 API를 사용한다. 추천 이벤트 API로 업무 상태를 변경하지 않는다.

## 2. 공통 규칙

인증은 기존 서비스 인증을 재사용한다. viewer는 인증 정보에서 결정하며 요청에 `viewerId`나 `userId`를 받아 다른 사람의 목록을 조회하지 않는다. 비로그인 추천은 이번 계약에서 제외한다.

- 외부 ID는 문자열로 전달하는 안을 제안한다. 기존 숫자 ID DTO와의 호환은 C-02에서 확정한다.
- 시간은 UTC RFC 3339 문자열이다. 예: `2026-11-07T03:00:00Z`.
- `limit` 기본값 20, 최댓값 50. 범위 밖 값은 `400 INVALID_ARGUMENT`.
- 응답은 `Cache-Control: private, no-store`. 인증 사용자 간 CDN 캐시를 공유하지 않는다.
- 클러스터 ID, 모델 점수, 실험군, bundle ID는 외부 응답에 필수로 넣지 않는다. delivery를 통해 내부에서 추적한다.
- 아래 TTL·시간창·상한은 구현·검증에 사용할 계획 기본값이다. 운영 보장이 확인된 수치는 아니며, 변경 시 계약 버전과 관련 fixture를 함께 갱신한다.

## 3. 추천 조회

| 메서드 | 경로 | 용도 |
| --- | --- | --- |
| GET | `/v1/recommendations/profiles` | 프로필 목록 |
| GET | `/v1/recommendations/feeds` | 피드 목록 |

### 요청

```http
GET /v1/recommendations/profiles?limit=20
GET /v1/recommendations/feeds?limit=20
GET /v1/recommendations/feeds?cursor=<opaque-cursor>
```

첫 요청은 `limit`만 사용한다. 다음 요청은 서버가 반환한 `cursor`만 전달한다. cursor는 viewer, surface, 목록, 조회 위치, limit, 필터 fingerprint, 만료에 결합된 불투명 값이다. 클라이언트는 해석·변경하지 않는다. 잘못된 조합은 400, 만료된 목록은 410이다.

**필터 파라미터는 아직 미확정이다.** 직군·지역·분야·페이의 기존 화면 의미와 enum을 확인하기 전에는 임의의 `type`, `areaId`, `payType`을 공개 계약으로 확정하지 않는다. 초안 mock은 필터 없는 요청을 지원한다. 필터를 받는 출시라면 C-04를 먼저 닫고 첫 페이지 필터와 cursor fingerprint에 같은 정규화 규칙을 적용한다. 알 수 없는 파라미터는 조용히 무시하지 않고 400으로 거절한다.

### 프로필 응답 예시

```json
{
  "listId": "rl_profile_example",
  "deliveryId": "rd_profile_example",
  "surface": "profile_discovery",
  "items": [
    {
      "itemId": "profile:1203",
      "target": { "type": "profile", "userId": "1203" },
      "representativeFeedId": "8801",
      "card": { "userId": "1203" },
      "trackingToken": "opaque-item-token"
    }
  ],
  "nextCursor": null,
  "expiresAt": "2026-11-07T03:30:00Z"
}
```

### 피드 응답 예시

```json
{
  "listId": "rl_feed_example",
  "deliveryId": "rd_feed_example",
  "surface": "feed_discovery",
  "items": [
    {
      "itemId": "feed:8801",
      "target": { "type": "feed", "feedId": "8801", "ownerUserId": "1203" },
      "card": { "feedId": "8801" },
      "trackingToken": "opaque-item-token"
    }
  ],
  "nextCursor": null,
  "expiresAt": "2026-11-07T03:30:00Z"
}
```

`card`는 기존 `ProfileCardDTO` / `FeedCardDTO`를 재사용할 자리이며 예시에는 식별자만 넣었다. 완전한 카드 schema가 아니다. 이름·이미지·직군·좋아요 상태 등의 정확한 필드, null 허용, 미디어 구조를 C-02에서 기존 DTO와 연결해야 SDK나 엄격한 OpenAPI schema를 확정할 수 있다. `target`과 `card`의 ID는 일치해야 한다. 프로필의 `representativeFeedId`는 null일 수 있으며 대체 이미지 규칙은 C-03에서 정한다.

`itemId`는 대상의 안정적인 식별자이고 노출 ID가 아니다. 노출·클릭의 귀속 단위는 `(deliveryId, itemId)`이다. `ownerUserId`는 서버가 원천에서 결정한다. 클라이언트가 전달한 소유자 정보로 성과를 귀속하지 않는다.

### 목록과 페이지 수명

1. 첫 요청에서 해당 surface·실험군의 활성 generationId와 servingPolicyVersion을 한 번 읽어 고정한다. 같은 generation의 분포·매핑으로 아래 선택 정책을 실행하고 bounded fallback을 포함한 최대 500개의 **후보 ID 순서**를 userRecommendList에 저장한다. 이 수치는 초기 상한이며 규모 검증 후 조정한다.
2. 같은 피드 또는 프로필을 중복 제거한다. feed 작성자 상한은 정책에 따른다. 목록에 포함된 것 자체는 노출이 아니다.
3. 각 페이지에서 현재 권한·차단·삭제·관심 없음 등을 다시 검사한다. 카드 hydration은 일괄 조회한다. 전체 고정 목록 내 최대 500개까지만 스캔하므로 무제한 보충 조회가 없다.
4. 반환할 수 없는 항목은 건너뛴다. cursor는 마지막으로 **검사한** 위치를 가리킨다. 이미 반환한 앞부분으로 돌아가지 않는다.
5. 뒤에 검사할 후보가 없으면 `nextCursor: null`. 후보가 전혀 없으면 200과 `items: []`를 반환한다. 정상적인 후보 부족은 5xx가 아니다.
6. 새 generation이 발행돼도 진행 중인 목록의 순서는 유지한다. 순서만 고정하며 오래된 개인정보·카드 내용·공개 권한은 고정하지 않는다.

목록 수명은 최대 30분이며 페이지 조회로 연장하지 않는다. generation 항목을 포함하면 `expiresAt = min(생성 시각 + 30분, generation.serveUntil)`로 제한한다. `expiresAt`은 목록 만료 시각이다. 새로고침은 cursor 없는 새 요청이다. 새 목록에서는 이전 목록의 대상이 다시 나올 수 있으며 반복 억제는 정책으로 수행한다. 서로 다른 surface 간 동일 작성자까지 강제로 제거하지 않는다.

같은 cursor 재시도는 같은 시작 위치에서 읽되 최신 자격 조건 때문에 반환 항목이 줄거나 달라질 수 있고 새 delivery가 만들어진다. 클라이언트는 실패한 페이지 요청을 재시도한 응답을 중복 append하지 않고 요청 단위로 교체한다. cursor 기반의 정확히 한 번 응답 전송을 보장하지 않는다. 아직 표시하지 않은 폐기 응답의 노출은 보고하지 않는다.

### 기존 백엔드의 후보 선택

- **피드:** viewer p의 상위 50개 클러스터를 정규화해 최대 500개 목록의 슬롯을 배분한다. 같은 generation의 feedCluster에서 최신순으로 후보를 읽고 현재 자격·차단·미디어 revision을 검사한다. baseline 작성자 상한 2개·중복 제거·부족분 재배분·비율 섞기를 적용한다. 이 선택은 페이지마다가 아니라 목록 생성 시 한 번 수행한다.
- **프로필:** viewer p의 상위 클러스터로 userProfileCluster를 역조회해 제한된 사용자 후보를 얻는다. 그 후보들의 p·h와 viewer p·h를 같은 generation에서 일괄 로딩하고 순방향·역방향 내적과 채택된 협업 조건을 적용한다. E3는 유효한 양방향 값의 기하평균, 역방향 결측은 순방향 정책, 순방향도 결측이면 메타데이터 fallback이다. scoreMode를 내부에 기록한다. 후보당 쿼리·전체 사용자 쌍 비교는 금지한다.
- 검색 기본 한도는 클러스터 50개, 클러스터당 매핑 100행, 부족분·fallback 포함 누적 검색 반환행 5,000개다. 프로필 점수 계산은 최대 500명, 최종 목록도 최대 500개다. 후보 분포는 별도로 최대 `(후보 수+1) × 2 × K`행이므로 검색 LIMIT과 전송량 예산을 혼동하지 않는다. SQL 실제 스캔량·쿼리 수·deadline은 REC-001·013·017에서 측정해 출시 전에 고정한다.
- 정상적으로 조회 예산이 소진되면 `candidate_budget_exhausted`를 기록하고 남은 예산 안의 fallback 또는 짧은 결과를 반환한다. 필수 DB·권한 검사 실패는 정상 후보 부족으로 숨기지 않고 503을 반환한다.
- userRecommendList에는 generationId, servingPolicyVersion, 선택 시각·피드백 기준 시각·검색 예산 등 selectionContext와 최종 target·rank·source를 고정한다. 점수는 확률로 외부에 노출하지 않는다. 다음 페이지는 기존 목록의 자격 검사·hydration만 수행하며 후보 검색과 재정렬을 다시 하지 않는다.

세부 분포 의미·정렬·결측 규칙과 인덱스는 [추천 알고리즘](mvp-design.md#추천-알고리즘), [저장 모델](mvp-design.md#추가-데이터-모델)을 따른다. 새 generation 또는 새 피드 때문에 진행 중인 페이지 순서를 바꾸지 않는다.

### 현재 자격 조건과 fallback

두 surface 모두 본인·비정상 계정·양방향 사용자 차단·해당 추천 제외를 검사한다. 피드는 삭제·처리 상태·성인 콘텐츠 접근·미디어 지원·개별 피드 차단을 추가 검사한다. 프로필 공개 여부가 피드 공개까지 제한하는지는 별도 업무 규칙 확인이 필요하다. 추측으로 두 권한을 동일시하지 않는다.

추천 generation이 없거나, 대상 viewer의 유효한 선호 분포가 없거나, 허용 freshness를 넘으면 기존 목록 정책 기반 fallback을 사용한다. fallback만 사용한 목록과 delivery의 generationId는 null이다. fallback도 같은 자격 조건·중복 제거·계측을 적용하고 항목별 `source`와 `fallbackPolicyVersion`, `fallbackReason`을 내부 기록에 남긴다. reason은 `no_generation`, `viewer_missing`, `stale_input`, `stale_generation`, `candidate_shortage`, `candidate_budget_exhausted`, `unsupported_policy`, `distribution_unavailable`을 구분한다. generation이 다른 분포를 섞거나 누락된 분포를 0벡터로 대체하지 않는다. 허용된 인덱스와 조회 예산 안에서만 후보를 가져온다. 기존 목록의 정확한 정렬·필터 규칙 확인은 C-05의 출시 조건이다.

신선도는 다음 계약을 사용한다.

- snapshot manifest에 원천별 `completeThrough`를 기록한다. 이는 해당 원천의 변경을 어디까지 읽고 feature·후보 입력에 반영했는지 나타내는 처리 watermark다. snapshot 파일 생성 시각이나 마지막 이벤트 발생 시각으로 대체하지 않는다. 이벤트가 없어도 정상 수집을 완료했다면 watermark를 진행할 수 있다.
- bundle은 필수 원천과 원천별 최대 지연을 선언한다. MVP 기본 입력 지연 한도는 24시간이다. `inputFreshUntil = min(각 필수 원천의 completeThrough + 허용 지연)`이며 `serveUntil = min(inputFreshUntil, publishedAt + 24시간)`이다. 필수 watermark 누락·미래 값·발행 시점 만료는 발행을 거절한다. 필수 원천을 임의로 빼서 통과시키지 않으며 정책 변경은 새 bundle로 기록한다.
- 새 목록은 `serveUntil` 이전에만 generation을 사용한다. 기존 목록은 위 만료 시각을 넘으면 `410 CURSOR_EXPIRED`로 첫 페이지를 다시 요청하게 한다. 재요청은 유효 generation 또는 fallback을 사용한다. 재발행으로 입력 시각을 갱신하지 않는다.
- 오래된 입력과 오래된 발행을 구분해 관측하고, 지연 원천·watermark·fallback 사유를 남긴다. 현재 권한 검사는 이 시간 계약과 별도로 매 페이지 수행한다.

### 신규 사용자와 첫 행동

가입 직후 generation에 선호 분포가 없는 viewer는 위 `viewer_missing` fallback으로 첫 세션을 시작한다. 요청 시 분포 생성용 모델 추론이나 가입 시 별도 generation 발행은 MVP에 도입하지 않는다. 기존 백엔드의 분포 내적·정렬은 요청 경로에서 수행한다. 첫 추천 요청은 실험 참여 여부와 무관하게 userRecommendList의 viewerId·createdAt으로 기록하고, 가입·수집된 행동과 함께 viewer를 다음 배치 대상에 포함시키는 근거로 사용한다. 다음 snapshot cutoff 이전에 수신·처리된 가입·첫 요청·행동으로 선호 분포를 갱신해 다음 generation에 포함하고, 이후 첫 목록 요청에서 백엔드가 새 분포로 대상을 선택한다. 행동이 없으면 cold start 정책을 적용하며 데이터 없음과 처리 누락을 구분한다.

정상 운영에서 첫 요청 또는 서버가 수락한 첫 행동부터 이를 반영한 generation 발행까지 **최대 6시간을 출시 검증 목표**로 둔다. 3시간 발행 주기에 집계·feature 처리·배치 완료 시간을 포함한 예산이며 측정된 보장은 아니다. 오프라인 이벤트의 전송 대기 시간과 이미 열린 목록의 최대 30분 수명은 별도로 보고한다. 초과 시 지연 경고와 실제 반영 시각을 기록하고, 유효한 기존 결과 또는 fallback을 제공한다. REC-017·018에서 목표를 충족하지 못하면 신규 사용자 대상 출시를 보류하거나 제품 지연 계약을 명시적으로 수정한다. 첫 세션 fallback 사용자는 실험에서 제외하지 않고 별도 cohort로도 보고한다.

### 롤백과 실험 추적

MVP rollback은 이전 generation의 publishedAt·watermark·serveUntil을 재설정하지 않고 새 목록이 읽는 분포·매핑·servingPolicyVersion을 함께 되돌린다. 기존 백엔드는 해당 정책 버전을 지원해야 하며, 호환되는 유효 generation이 없으면 fallback으로 전환한다. 백엔드 선택 코드 자체의 회귀에는 기존 백엔드 배포 rollback이 별도로 필요하다. 진행 중인 목록의 순위는 기존 만료까지 최대 30분 유지하는 것을 허용한다. 차단·공개·삭제·관심 없음은 매 페이지 즉시 재검사한다. generation 긴급 철회 레지스트리는 이번 범위에 추가하지 않는다. 따라서 rollback을 모든 화면에서 즉시 순위 철회하는 기능으로 설명하지 않는다.

응답 생성 전에 `recAssignment`에 `(experimentId, viewerId)` 배정과 `assignedAt`을 영속화한다. 배정 저장에 실패하면 실험 응답을 제공하지 않으며, 저장 이전 실패는 별도 API 오류로 보고한다. 저장 이후 조회·delivery 실패와 무행동도 실험 분모에 남긴다. `userRecommendList`에 `experimentId`, `assignmentVersion`, `experimentArm`을 함께 고정하고 delivery는 `listId`로 이를 추적한다. 실험 미참여는 세 필드 모두 null이며, 참여자는 fallback이 발생해도 배정을 유지한다. 실제 제공 정책은 generation의 bundle·servingPolicyVersion과 userRecommendList의 selectionContext 또는 기록된 fallbackPolicyVersion으로 구분한다. 목록 삭제 후에도 delivery의 보존 기간 동안 배정·정책을 복원할 수 있도록 목록 메타데이터를 보존한다. 실험 참여 시 `experimentKey = experimentId`다. head 키는 `(surface, experimentKey, experimentArm)`으로 두며 비실험 기본 경로에는 예약값 `default/control`을 사용한다. 예약값은 실제 실험 ID로 쓰지 않는다.

MySQL 또는 필수 자격 검사에 실패하면 503이다. 물리 서버 장애만으로는 503을 내지 않는다. delivery 저장 실패 시 기본안은 503으로 하며, 계측 없이 서비스하는 별도 degraded 모드는 이 계약에 포함하지 않는다.

## 4. 실제 노출·클릭 수집

```http
POST /v1/recommendations/events
Content-Type: application/json
```

```json
{
  "events": [
    {
      "clientEventId": "9f249df2-8249-40da-8d35-95c9f51da3f1",
      "type": "impression",
      "trackingToken": "opaque-item-token",
      "occurredAt": "2026-11-07T03:00:02Z",
      "visibleRatio": 0.8,
      "visibleDurationMs": 1200
    },
    {
      "clientEventId": "e95dfa5d-261b-4b5a-b506-8ab30c1a80da",
      "type": "item_open",
      "trackingToken": "opaque-item-token",
      "occurredAt": "2026-11-07T03:00:04Z"
    }
  ]
}
```

- `impression`: 앱이 foreground이고 카드 면적 50% 이상이 연속 1초 이상 보인 경우. 응답 수신·prefetch는 해당하지 않는다. 수치는 클라이언트 보고값이며 서버가 실제 시청을 독립 증명하는 것은 아니다.
- `item_open`: 프로필 카드에서는 프로필 상세, 피드 카드에서는 피드 상세 열기. 피드 카드의 작성자 버튼으로 프로필을 연 경우는 `owner_profile_open`으로 구분한다. 이 이벤트는 피드 카드에서만 허용한다.
- 목록 카드의 대표 이미지를 눌러 별도 피드 상세로 가는 UI가 있다면 그 동작은 추가 계약이 필요하다. 초안은 프로필 카드의 기본 상세 이동만 계측한다.
- 클라이언트는 이벤트를 만든 시점에 UUID를 생성하고 재전송에서 재사용한다. 서버는 `(viewerId, clientEventId)`로 중복 제거하고, 같은 ID의 다른 payload는 해당 항목을 `EVENT_ID_CONFLICT`로 거절한다.
- `impression`은 UUID가 달라도 `(deliveryId, itemId, type)`당 한 번만 저장·집계한다.
- `item_open`, `owner_profile_open`은 실제 재열기마다 새 `clientEventId`를 발급해 원본을 보존한다. 같은 열기의 네트워크 재전송은 같은 ID를 유지한다. 열기 원본을 `(deliveryId, itemId, type)`로 제거하지 않는다.
- CTR용 고유 열기는 `(deliveryId, itemId, type)`별 한 번으로 집계하고, 성과 귀속은 재열기를 포함한 유효 원본 전체를 사용한다. feature용 반복 상한은 집계 단계에서 적용하며 원본을 지우지 않는다.
- 서버는 토큰에서 viewer·surface·대상·delivery·원래 위치를 복원한다. 토큰만 보유한 다른 사용자는 제출할 수 없다. 클릭이 impression보다 먼저 도착하거나 impression 없이 발생해도 기록하되 가짜 impression을 만들지 않는다.

한 요청은 1~100개, 전체 body 64KiB 이하를 제안한다. 구조 오류는 전체 400, 너무 큰 body는 413이다. 형식이 올바른 배치는 항목별로 처리하고 영속 저장 후 200을 반환한다.

```json
{
  "results": [
    { "clientEventId": "9f249df2-8249-40da-8d35-95c9f51da3f1", "status": "accepted" },
    { "clientEventId": "e95dfa5d-261b-4b5a-b506-8ab30c1a80da", "status": "duplicate" }
  ]
}
```

`accepted`는 저장 완료를 뜻하며 feature 반영 완료가 아니다. 항목 실패는 `status: rejected`와 `code`를 반환한다. 코드는 `INVALID_TOKEN`, `TOKEN_EXPIRED`, `EVENT_TOO_OLD`, `CLOCK_SKEW`, `INVALID_EVENT`, `EVENT_ID_CONFLICT`를 사용한다. accepted·duplicate는 큐에서 삭제하고 rejected는 해당 코드에 따라 폐기한다. timeout·429·5xx는 같은 ID로 지수 backoff 재시도한다. 일부 커밋 뒤 응답 유실도 같은 규칙으로 복구한다.

제안값: tracking token 유효 7일, 오프라인 수신 지연 최대 48시간, 미래 시각 오차 최대 5분. `receivedAt`은 서버가 기록한다. 검증은 `receivedAt - 48h <= occurredAt <= receivedAt + 5m`, `occurredAt >= delivery.createdAt - 5m`와 token 만료를 함께 적용한다. 목록 cursor 만료와 이벤트 token 만료는 별개다. 토큰은 서명 또는 서버 저장 참조로 위조를 막고 delivery 기록은 최소 토큰 수명과 처리 지연을 감당하도록 보존한다.

## 5. 관심 없음과 취소

관심 없음은 지연 집계 이벤트만으로 처리하지 않는다. 다음 추천 조회에서 즉시 제외할 수 있도록 별도 쓰기 API가 제외 상태와 이벤트를 같은 트랜잭션에 저장한다.

```http
POST /v1/recommendations/exclusions
```

```json
{
  "clientEventId": "f1978ead-06bb-42aa-b17a-e7abdf1eb629",
  "trackingToken": "opaque-item-token",
  "reason": "not_interested"
}
```

```json
{
  "exclusionId": "rx_example",
  "surface": "feed_discovery",
  "target": { "type": "feed", "feedId": "8801" },
  "hiddenUntil": "2026-12-07T03:00:00Z"
}
```

성공은 200. 30일 제외를 제안한다. 같은 `(viewerId, clientEventId)`의 같은 요청 재시도는 최초 결과를 반환하고 만료를 연장하지 않는다. 다른 payload면 409다. 제외 범위는 토큰이 결정하며 클라이언트가 다른 target을 임의 지정하지 않는다. 현재 목록도 다음 페이지부터 재검사한다. 이미 표시된 카드는 앱이 성공 응답을 받고 제거한다.

`DELETE /v1/recommendations/exclusions/{exclusionId}`는 본인 제외를 취소하고 204를 반환한다. 이미 취소했거나 존재하지 않는 ID도 204로 처리하며 다른 사용자의 상태는 변경하지 않는다. 각 새 제외 명령에 별도 ID를 발급해 오래된 취소가 나중의 제외까지 지우지 않게 한다. 동일 대상에 활성 제외가 여럿이면 하나라도 남아 있는 동안 제외한다. 클라이언트는 같은 조작 재시도에서 ID를 유지한다.

피드 관심 없음은 작성자 전체 또는 그 사람의 프로필을 숨기지 않는다. 프로필 관심 없음도 그 사람의 피드를 자동 숨기지 않는다. 사용자 차단은 기존 차단 API의 양방향 접근 정책을 두 surface 모두에 적용한다. 관심 없음·차단·신고를 같은 행동으로 합치지 않는다.

## 6. 업무 이벤트와 두 영역 사이 귀속

클라이언트 수집 API에는 `like`, `scrap`, `follow`, `contact_requested`, `contact_accepted`, `first_reply`를 허용하지 않는다. 기존 업무 API가 성공한 상태 전이를 서버에서 기록한다. 좋아요 취소 후 재등록은 새 전이이고, 요청 재시도는 같은 전이다.

기존 업무 요청에 선택적 `recommendationContext: { trackingToken }`을 추가하는 안을 제안한다. 실제 추가 위치(body/header)는 기존 endpoint별로 C-09에서 확정한다. 피드 → 작성자 프로필 → 연락 화면까지 context를 전달하고, 다른 사람에게 이동하면 기존 context를 제거한다.

- 피드 좋아요·스크랩: 토큰의 피드와 업무 대상 피드가 정확히 일치해야 한다.
- 팔로우·연락: 프로필 토큰의 사용자 또는 피드 토큰의 작성자와 업무 대상 사용자가 일치해야 한다.
- 프로필 대표 피드에 대한 좋아요 귀속은 초안에 포함하지 않는다. UI가 지원하면 별도 하위 대상 검증을 정의한다.
- 잘못되거나 만료된 추천 context가 기존 좋아요·연락 자체를 실패시키지는 않는다. 업무는 정상 권한 검사를 거쳐 처리하고 추천 귀속만 제외·관측한다.
- domain event는 source entity와 상태 전이 ID로 중복 제거한다. clientEventId만으로 업무 이벤트의 유일성을 보장하지 않는다.

온라인 귀속 규칙은 **행동 전 7일 이내 같은 상대에 대한 가장 최근의 유효한 추천 열기**다. 두 surface의 열기를 함께 비교해 연락 요청 한 건에 승자 하나만 지정한다. 귀속은 처음에는 잠정 상태로 저장하고 업무 행동 후 48시간 동안 늦게 도착한 열기를 반영한 뒤 확정한다. 유효한 context가 있는 경우에도 가장 최근 열기 규칙을 유지하며 context 자체를 열기 증거로 만들지 않는다. context가 없으면 같은 viewer·상대의 서버 기록에서 최근 열기를 찾는다. 기간 내 열기 근거가 없으면 미귀속으로 남긴다. 동률은 서버 수신 시각과 eventId로 결정한다. 단순 impression만으로 연락 성과를 가져오는 view-through 귀속은 MVP에서 끈다.

요청 수락·첫 답장은 해당 요청의 귀속을 상속한다. 요청 후 7일을 관찰하며 아직 기간이 끝나지 않은 요청은 실패로 세지 않는다. 연락 시작, 수락, 답장, 실제 협업 완료는 별도 사건이다. 기존 코드의 연락 직전 10분 조회 기반 오프라인 label은 재현 실험에 보존하고 이 온라인 귀속과 혼합하지 않는다.

프로필 CTR과 피드 CTR의 분모는 surface별 실제 impression이다. impression 없이 먼저 도착한 열기는 별도 보관하고, 양쪽이 연결된 표본에서 CTR을 산출한다. 사용자별 D7/D14는 사용자 cohort 기준으로 한 번 계산한다. 두 영역에서 활동했다고 사용자 리텐션을 두 번 합산하지 않는다. 성과 귀속은 추천의 인과 효과 증명이 아니다. CTR은 재열기로 분자가 늘지 않으며, 실험 주지표·배정 단위·관찰 기간은 [실험 채택 규칙](algorithm-and-experiments.md#온라인-실험-채택-규칙)을 따른다.

## 7. 공통 오류와 클라이언트 처리

```json
{
  "error": {
    "code": "CURSOR_EXPIRED",
    "message": "추천 목록이 만료되었습니다.",
    "requestId": "req_example"
  }
}
```

| HTTP | code | 처리 |
| --- | --- | --- |
| 400 | `INVALID_ARGUMENT`, `INVALID_CURSOR` | 요청 수정. cursor 다른 surface 사용도 포함 |
| 401 | `UNAUTHENTICATED` | 기존 인증 갱신·로그인 처리 |
| 403 | `FORBIDDEN` | 다른 viewer의 cursor/token 사용 등 권한 불일치 |
| 409 | `EVENT_ID_CONFLICT` | 제외 명령 ID 재사용 오류. 자동으로 새 ID를 만들어 재전송하지 않음 |
| 410 | `CURSOR_EXPIRED`, `TOKEN_EXPIRED` | 목록은 첫 페이지로 재시작, 만료된 조작은 현재 카드에서 다시 수행 |
| 413 | `PAYLOAD_TOO_LARGE` | 이벤트 배치 축소 |
| 429 | `RATE_LIMITED` | `Retry-After` 이후 재시도 |
| 503 | `RECOMMENDATION_UNAVAILABLE` | backoff. 차단 검사를 생략하지 않음 |

이벤트 배치 내부의 개별 권한·토큰 오류는 전체 HTTP 403/410 대신 해당 항목의 rejected로 반환한다. 인증 자체 실패는 전체 401이다. 기존 공통 오류 envelope가 있으면 C-02에서 그 형식에 맞춘다.

## 8. 내부 배치 → 백엔드 계약

writer는 기존 userFeedCluster에 p, 기존 feedCluster에 피드 매핑, 신규 userProfileCluster에 h를 적재한다. userFeedAiModel은 feedAiModelId로 기준 클러스터 모델과 연결하고 recommendAiGeneration이 두 모델과 generation별 데이터를 고정한다. 상세 물리 변경안과 기존 DDL 차이는 [저장 스키마](storage-schema.md)를 따른다. 최종 targetId·rank는 백엔드가 첫 요청에서만 선택한다. 아래는 profile generation에 들어가는 일부 입력의 논리 예시이며 외부 API나 완성된 publish 요청이 아니다. 전체 예정 사용자·후보·매핑의 행 수와 checksum·watermark 검증이 끝난 뒤에만 head를 전환한다.

```json
{
  "generationId": "rg_profile_example",
  "surface": "profile_discovery",
  "bundleId": "profile-cluster-v1",
  "feedAiModelId": "3",
  "userFeedAiModelId": "7",
  "clusterVersion": "siglip-clusters-v1",
  "clusterK": 1000,
  "featureSnapshotId": "fs_example",
  "servingPolicyVersion": "profile-reciprocal-v1",
  "userDistributions": [
    {
      "userId": "101", "kind": "p", "state": "ready", "source": "model",
      "confidence": 0.8, "sourceCount": 10, "rowCount": 2,
      "weights": [{"clusterId": 12, "weight": 0.7, "rank": 1}, {"clusterId": 37, "weight": 0.3, "rank": 2}]
    },
    {
      "userId": "101", "kind": "h", "state": "ready", "source": "portfolio",
      "confidence": 0.8, "sourceCount": 5, "rowCount": 2,
      "weights": [{"clusterId": 12, "weight": 0.4, "rank": 2}, {"clusterId": 37, "weight": 0.6, "rank": 1}]
    }
  ],
  "feedClusters": [
    {"feedId": "8801", "clusterId": 12, "ownerUserId": "101", "feedCreatedAt": "2026-11-07T02:00:00Z", "assetRevision": "rev-1"}
  ]
}
```

feed generation은 p와 피드 매핑을 포함한다. profile generation은 viewer·candidate의 p·h와 대표 피드용 매핑을 포함한다. 각 generation은 하나의 clusterVersion·K·feature schema·servingPolicyVersion을 고정한다. p/h의 0 아닌 전체 좌표를 저장하고 검색용 상위 50개와 점수용 전체 분포를 분리한다. confidence·sourceCount 정의도 bundle에 고정하며 확률로 해석하지 않는다. 예시의 userDistributions 상태·source·confidence·예상 rowCount는 불변 validation manifest에 기록하고 weights만 p/h 테이블로 저장한다. manifest URI·hash는 recommendAiGeneration에 고정하고 발행 전 DB 행과 대조한다. 백엔드는 이 artifact를 요청 경로에서 조회하지 않는다.

| 저장 모델 | 핵심 계약 |
| --- | --- |
| `feedAiModel` / `userFeedAiModel` | 기존 모델 등록 재사용, userFeedAiModel.feedAiModelId 관계 추가. 새 활성 경로는 isActive가 아닌 recommendAiHead |
| `recommendAiGeneration` | surface, feedAiModelId·userFeedAiModelId, bundle, clusterVersion·K, feature snapshot, servingPolicyVersion, inputManifest·validationManifestUri/Hash, 예정 대상·원천 completeThrough·신선도 기한 |
| `userFeedCluster` | 기존 PK·userFeedAiModelId 유지. generationId·clusterId·weight·rank 추가, UNIQUE `(generationId, userId, clusterId)` 및 `(generationId, userId, rank)`. 새 p는 feedClusterId를 사용하지 않음 |
| `userProfileCluster` | 신규 PK `(generationId, userId, clusterId)`, weight·rank, 동일 사용자 rank 유일. 작업물 h와 cluster→user 역조회 |
| 검증 manifest | ready/missing·source·confidence·sourceCount·예상 rowCount를 사용자·kind별 저장하는 불변 artifact. 별도 상태 테이블 아님 |
| `feedCluster` | 기존 PK·feedAiModelId 유지. generationId·ownerUserId·feedCreatedAt·assetRevision 추가, UNIQUE `(generationId, feedId)`. 기존 createdAt은 삽입 시각 |
| `recommendAiHead` | PK `(surface, experimentKey, experimentArm)`; 비실험 default/control, 독립 발행·rollback |
| `recAssignment` | PK `(experimentId, viewerId)`, surface·assignmentVersion·experimentArm·assignedAt. 실험 종료·재분석 기간까지 유지 |
| `userRecommendList` | 백엔드 선택 결과의 listId·viewer·surface·generation·servingPolicyVersion·selectionContext, 배정, typed target·rank·scoreMode·source·fallback 정책/사유, filter fingerprint·만료 |
| `recDelivery` | 실제 반환한 대상·순서·source·listId·generation·토큰 만료. listId로 배정·선택 정책 추적 |
| `recExclusion` | 명령 ID, viewer, surface, typed target, hiddenUntil, 취소 상태; viewer·clientEventId UNIQUE |
| `recTargetFeedback` | viewer·surface·typed target별 반복 노출·최근 행동 집계 |
| `recEvent` | surface·typed target·ownerUserId·delivery, clientEventId 또는 업무 전이 ID, 발생·수신 시각, schemaVersion. 재열기 보존 |

각 ready 분포는 중복 clusterId·rank가 없고 weight는 유한한 비음수이며 합계는 1(오차 1e-6 이내)이다. missing은 manifest에 행 수 0과 사유를 명시한다. 새 경로의 행은 generationId가 필수이며 legacy의 null generation 행과 혼합하지 않는다. ready에서 생략된 좌표만 0이며, 예정된 ready 분포의 일부 행 누락은 발행 실패다. 같은 clusterId라도 다른 generation·clusterVersion의 행을 합치지 않는다. 백엔드가 지원하지 않는 servingPolicyVersion은 발행을 거절하고 조회에서도 fallback한다.

recItem 최종 순위 사전 적재는 제거한다. typed target·rank는 백엔드가 만든 userRecommendList·delivery에만 저장한다. feed는 targetType=feed·targetId=feedId, profile은 targetType=profile·targetId=userId이며 대표 피드는 선택적 보조 정보다. rank는 실제 반환 순서다. 현재 차단·공개·삭제·assetRevision은 발행 시점 검사로 대체하지 않는다.

매핑을 포함한 generation은 발행 후 불변이다. 신규 피드는 분류 후 다음 generation에 포함되어야 후보가 된다. 이전 generation은 열린 목록·진행 중 조회와 운영 rollback 보존 기간 동안 정리하지 않는다. userRecommendList 후보 배열은 cursor 수명, 배정·정책 메타데이터와 이벤트는 delivery·token·관찰·재집계 기간을 감당하도록 보존한다. 구체 보존 기간은 C-11에서 확정한다.

## 9. 구현 순서와 계약 검증

1. C-01~05의 라우트·DTO·자격·필터·목록 정책을 백엔드/제품 담당과 확인한다. 이 문서는 확정되지 않은 부분도 검토할 수 있도록 먼저 공유한다.
2. 두 GET mock과 공통 이벤트 client를 만든다. 다음 페이지·빈 결과·만료·차단 후 재조회 예제를 fixture로 제공한다.
3. delivery·event·exclusion 저장과 기존 업무 이벤트를 연결한다. 기존 목록에 계측부터 붙일 수 있다.
4. 분포·매핑 writer와 기존 백엔드의 피드 selector·프로필 ranker를 연결하고 Python reference와 같은 fixture로 비교한 뒤 독립 shadow 검증한다.

계약 검증에는 두 surface 간 cursor 혼용, 같은 숫자의 userId/feedId, 페이지 도중 generation 교체, 피드 삭제·차단, 이벤트 재전송·순서 역전, 관심 없음 취소, 피드→프로필→연락 귀속, 두 영역 중 한쪽 배치 실패를 포함한다. mock 성공은 모델 성능·실제 서비스 연동 완료가 아니다.


draft-0.2 추가 검증: generation에 없는 신규 viewer의 fallback과 다음 배치 편입, 첫 행동 반영 6시간 목표, 이틀 지난 입력의 재발행 거절, 페이지 도중 serveUntil 만료, head rollback 후 기존 목록의 최대 30분 유지, arm 이름을 재사용한 두 실험과 비실험·fallback delivery의 추적을 확인한다. 열기 시나리오는 같은 상대의 프로필 10:00 → 피드 10:05 → 원래 프로필 카드 재열기 10:10 → 연락 순서에서 프로필에 귀속되어야 한다. 역순 도착·재전송에도 귀속은 같고 해당 프로필 카드의 고유 열기는 한 번이어야 한다.


draft-0.3 추가 검증: 다른 clusterVersion의 동일 clusterId 혼합 거절, p/h 정상화·결측·부분 적재, 클러스터 슬롯 나머지·부족분·작성자 상한, 프로필 역조회·역방향 입력 결측·실제 0내적, 검색 예산 소진, 대표 피드 revision 불일치, generation 전환 중 일관된 읽기, 페이지 이동 중 재검색 없음, 지원하지 않는 백엔드 정책 버전과 코드 rollback을 확인한다. 동일 fixture의 reference·백엔드 결과 및 DB 실행 계획·읽은 행·전송량·첫 페이지 p95를 출시 증거로 남긴다.


draft-0.4 추가 검증: 기존 PK 보존, userFeedAiModel→feedAiModel 관계, generation과 두 모델 ID 일치, 매핑 삽입 시각과 feedCreatedAt 구분, 가중치 없는 구 행 제외, 기존 feedClusterId 의미의 오해 없는 전환, manifest의 missing과 적재 누락 구분을 확인한다. 기존 consumer가 modelId만으로 여러 generation을 합쳐 읽지 않고 구 writer가 발행된 행을 삭제·교체하지 않도록 호환 전환을 선행한다.

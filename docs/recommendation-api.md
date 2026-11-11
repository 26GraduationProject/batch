# 프로필·피드 추천 API 계약 초안

버전: `draft-0.5` · 기준일: 2026-11-11 · 상태: 단순화 설계 반영, 미구현·DB 미적용.

이 문서는 기존 GCP 백엔드와 앱·웹 사이의 새 계약 제안이다. 기존 서비스의 라우트·인증 미들웨어·카드 DTO는 아직 대조하지 않았다. 아래 경로와 필드명을 이미 운영 중인 것으로 해석하지 않는다. 채택한 계획 규칙과 실제 서비스에서 확인할 항목은 [계약 결정과 남은 확인 사항](open-contracts.md)에 모았다. 모델이나 실험 산출물이 없어도 이 계약으로 mock 응답과 계측을 개발할 수 있다.

이 문서의 API는 **전부 기존 백엔드가 제공하는 기능**이다. 추천 배치는 DB에 top-M 선호 분포와 모델별 현재 피드 클러스터 매핑을 쓰고 종료한다. 기존 백엔드가 이 값으로 후보 선택·정렬을 수행하며 별도 추천 HTTP/RPC 서버를 띄우지 않는다. 아래 GET 경로는 논리 계약을 설명하는 초안이다. 기존 프로필·피드 목록 API 내부의 조회 구현 교체를 우선하고, DTO·페이지·계측 호환성을 대조한 뒤 필요한 경우에만 기존 백엔드에 경로를 추가한다.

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

두 surface는 관심 generation과 후보 조회 방식을 공유할 수 있으며 head·선택 정책·응답·지표는 구분한다. 프로필은 관심 후보의 작성자를 선택하고 h·양방향 점수는 초기 범위에서 제외한다. 프로필에서 대표 피드를 눌렀다고 피드 추천 노출이 추가된 것으로 세지 않는다.

- 물리 서버의 예약 배치: 완료된 top-M 관심 generation을 발행하고, 이미지 모델별 현재 피드 매핑은 독립 갱신한다. 최종 추천 ID 목록을 사전 저장하지 않으며 사용자 요청은 받지 않는다.
- 기존 백엔드: 후보 검색, 피드 슬롯 배분·프로필 작성자 중복 제거, 현재 자격 검사, 카드 조회, 반복 억제, fallback, delivery·추적 토큰 발급을 담당한다. userRecommendList는 저장하지 않는다. 모델 추론이나 배치 서버 호출은 하지 않는다.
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
```

페이지 기본 크기는 20, 최대 50이다. 다음 페이지에서도 후보를 다시 선택한다. 고정 목록의 listId·offset cursor·30분 목록 TTL 계약은 폐기한다. **연속 페이지의 토큰 형식은 C-05에서 미확정**이다. 제한된 최근 제외 ID, 최근 노출 기록, 클러스터별 탐색 위치 중 기존 백엔드에 맞는 방식을 정하고 viewer·surface·필터·만료를 검증해야 한다. 이번 초안은 cursor 필드를 확정하지 않으며 단일 요청 예시만 제공한다. 방식 확정 전 무중복 페이지 제공 완료로 간주하지 않는다.

필터 파라미터와 기존 DTO·오류 형식도 C-02·04에서 확인한다. 다른 viewer의 조회는 허용하지 않으며 알 수 없는 파라미터를 조용히 무시하지 않는다.

### 프로필 응답 예시

```json
{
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
  ]
}
```

### 피드 응답 예시

```json
{
  "deliveryId": "rd_feed_example",
  "surface": "feed_discovery",
  "items": [
    {
      "itemId": "feed:8801",
      "target": { "type": "feed", "feedId": "8801", "ownerUserId": "1203" },
      "card": { "feedId": "8801" },
      "trackingToken": "opaque-item-token"
    }
  ]
}
```

`card`는 기존 `ProfileCardDTO` / `FeedCardDTO`를 재사용할 자리이며 예시에는 식별자만 넣었다. 완전한 카드 schema가 아니다. 이름·이미지·직군·좋아요 상태 등의 정확한 필드, null 허용, 미디어 구조를 C-02에서 기존 DTO와 연결해야 SDK나 엄격한 OpenAPI schema를 확정할 수 있다. `target`과 `card`의 ID는 일치해야 한다. 프로필의 `representativeFeedId`는 null일 수 있으며 대체 이미지 규칙은 C-03에서 정한다.

`itemId`는 대상의 안정적인 식별자이고 노출 ID가 아니다. 노출·클릭의 귀속 단위는 `(deliveryId, itemId)`이다. `ownerUserId`는 서버가 원천에서 결정한다. 클라이언트가 전달한 소유자 정보로 성과를 귀속하지 않는다.

### 매 요청 선택과 반복 억제

1. 안정적으로 배정한 arm의 head를 읽고 generationId·servingPolicyVersion·revision을 요청 동안 고정한다. 상태·유효 기한·모델 관계·top-M 형식·정책 호환성을 확인한다.
2. viewer의 top-M 관심을 읽고 필요하면 더 작은 top-N으로 다시 정규화한다. N > storedM 정책은 허용하지 않는다. 같은 이미지 모델의 클러스터별 현재 피드를 제한 조회한다.
3. 후보 ID로 소유자·공개·삭제·양방향 차단·관심 없음·현재 revision·사진을 일괄 조회한다. 요청 내 대상 중복과 정책상 반복을 제외한다.
4. **피드:** 관심 비율로 페이지 슬롯을 배분하고 작성자 상한·동률·부족분 규칙을 적용한다.
5. **프로필:** 최종 피드 페이지가 아닌 후보 풀에서 작성자를 중복 제거한 뒤 사람 수 기준으로 배분한다. 다수 피드를 올린 사람에게 피드 수 합산 점수를 주지 않는다. 대표 작품은 해당 관심 후보 중 현재 유효한 피드를 사용한다.
6. 예산 안에서 보충하고 부족하면 짧은 결과 또는 같은 자격 조건의 fallback을 반환한다. 후보 없음은 200과 빈 items다. 실제 반환 대상·순서·출처·대표 피드를 delivery에 기록한다.

초기 비교 예산은 클러스터 50개·각 100행·보충/fallback 포함 누적 반환 후보 5,000행이다. 실제 스캔량·쿼리 수·전송량·deadline은 출시 전에 측정·확정한다. N+1이나 전체 사용자 조인은 하지 않는다. SQL LIMIT이 실제 읽기량 상한을 보장하지 않는다.

새 요청은 head·현재 후보를 다시 읽으므로 generation과 순서가 바뀔 수 있다. 같은 요청의 재시도도 같은 순위를 보장하지 않는다. 클라이언트는 재시도 응답을 중복 append하지 않고 요청 단위로 교체한다. 아직 표시하지 않은 폐기 응답을 impression으로 보고하지 않는다. 요청 내 중복 제거는 필수이며 페이지 간 반복 억제의 기간·최대 제외 수·상태 저장 방식은 C-05에서 확정한다.

### 현재 자격 조건과 fallback

두 surface 모두 본인·비정상 계정·양방향 사용자 차단·해당 추천 제외를 검사한다. 피드는 삭제·처리 상태·성인 콘텐츠 접근·미디어 지원·개별 피드 차단을 추가 검사한다. 프로필 공개 여부가 피드 공개까지 제한하는지는 별도 업무 규칙 확인이 필요하다. 추측으로 두 권한을 동일시하지 않는다.

추천 generation이 없거나, 대상 viewer의 유효한 선호 분포가 없거나, 허용 freshness를 넘으면 기존 목록 정책 기반 fallback을 사용한다. fallback만 제공한 delivery의 실제 사용 generationId는 null이다. 선택 시도한 head·generation과 실패 사유는 별도 맥락으로 보존한다. fallback도 같은 자격 조건·중복 제거·계측을 적용하고 항목별 `source`와 `fallbackPolicyVersion`, `fallbackReason`을 내부 기록에 남긴다. reason은 `no_generation`, `viewer_missing`, `stale_input`, `stale_generation`, `candidate_shortage`, `candidate_budget_exhausted`, `unsupported_policy`, `distribution_unavailable`을 구분한다. generation이 다른 분포를 섞거나 누락된 분포를 0벡터로 대체하지 않는다. 허용된 인덱스와 조회 예산 안에서만 후보를 가져온다. 기존 목록의 정확한 정렬·필터 규칙 확인은 C-05의 출시 조건이다.

신선도는 다음 계약을 사용한다.

- snapshot manifest에 원천별 `completeThrough`를 기록한다. 이는 해당 원천의 변경을 어디까지 읽고 feature·후보 입력에 반영했는지 나타내는 처리 watermark다. snapshot 파일 생성 시각이나 마지막 이벤트 발생 시각으로 대체하지 않는다. 이벤트가 없어도 정상 수집을 완료했다면 watermark를 진행할 수 있다.
- bundle은 필수 원천과 원천별 최대 지연을 선언한다. MVP 기본 입력 지연 한도는 24시간이다. `inputFreshUntil = min(각 필수 원천의 completeThrough + 허용 지연)`이며 `serveUntil = min(inputFreshUntil, publishedAt + 24시간)`이다. 필수 watermark 누락·미래 값·발행 시점 만료는 발행을 거절한다. 필수 원천을 임의로 빼서 통과시키지 않으며 정책 변경은 새 bundle로 기록한다.
- 각 요청 시작과 응답 생성 시 serveUntil을 확인한다. 만료된 관심은 사용하지 않고 유효 데이터 또는 fallback을 선택한다. 요청 중 다른 generation의 분포를 섞지 않는다. 재발행·다른 head 연결로 입력 시각과 최초 publishedAt을 갱신하지 않는다.
- 오래된 입력과 오래된 발행을 구분해 관측하고, 지연 원천·watermark·fallback 사유를 남긴다. 현재 권한 검사는 이 시간 계약과 별도로 매 페이지 수행한다.

### 신규 사용자와 첫 행동

유효 관심이 없는 viewer는 viewer_missing fallback을 사용한다. 첫 요청·가입·수락한 행동을 listId 없이 요청/업무 로그로 기록해 다음 관심 배치 대상에 포함한다. 요청 시 모델 추론이나 사용자별 균등 K행 저장은 하지 않는다. 첫 요청 또는 서버가 수락한 첫 행동부터 다음 발행까지 최대 6시간은 기존 출시 검증 목표이며 측정된 보장이 아니다. fallback·무행동 사용자도 실험 분모에 포함한다.

### 롤백과 실험 추적

rollback은 다음 요청의 head 데이터·정책 선택을 되돌린다. 이전 generation의 publishedAt·watermark·serveUntil은 유지한다. 지원 정책·형식·모델·신선도가 유효하지 않으면 fallback한다. 현재 피드 매핑을 과거 상태로 복구하거나 이미 표시된 카드 순위를 철회하는 기능은 아니다. 정책 코드 회귀에는 백엔드 배포 rollback이 별도로 필요하다.

응답 생성 전에 `(experimentId, viewerId)` 안정적 배정을 영속화하고 assignmentVersion·arm·assignedAt을 보존한다. 배정 이후 실패·무행동·fallback도 분모에 남긴다. 물리 테이블은 기존 실험·로그 시스템 확인 후 결정하며 recAssignment 등의 이름은 논리 역할이다. head의 experimentKey는 참여 실험 ID, 비실험은 default/control이다.

**listId에 의존하지 않고** request/delivery 기록에서 다음 맥락을 복원해야 한다.

- requestId·deliveryId·viewer·surface·선택 시각, 실제 반환 typed target·rank·대표 피드·source.
- 실험 ID·assignmentVersion·arm, 선택한 head revision, 실제 사용 generation·두 모델 ID·servingPolicyVersion.
- top-M 형식·후보 예산·반복 억제 등 선택 맥락, fallbackPolicyVersion·reason. 혼합 응답은 항목별 source를 구분한다.
- 실제 노출·열기·업무 행동과 연결할 서버 검증 토큰 및 만료. 배정·요청 실패 기록도 보존한다.

배정·delivery 필수 기록 실패나 MySQL·자격 검사 실패는 기본 503이며, 계측 없는 degraded 모드는 이번 계약에 포함하지 않는다. 물리 배치 서버 장애만으로는 503을 내지 않는다.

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

제안값: tracking token 유효 7일, 오프라인 수신 지연 최대 48시간, 미래 시각 오차 최대 5분. `receivedAt`은 서버가 기록한다. 검증은 `receivedAt - 48h <= occurredAt <= receivedAt + 5m`, `occurredAt >= delivery.createdAt - 5m`와 token 만료를 함께 적용한다. 향후 페이지 토큰의 만료와 이벤트 tracking token 만료는 별개다. 토큰은 서명 또는 서버 저장 참조로 위조를 막고 delivery 기록은 최소 토큰 수명과 처리 지연을 감당하도록 보존한다.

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

성공은 200. 30일 제외를 제안한다. 같은 `(viewerId, clientEventId)`의 같은 요청 재시도는 최초 결과를 반환하고 만료를 연장하지 않는다. 다른 payload면 409다. 제외 범위는 토큰이 결정하며 클라이언트가 다른 target을 임의 지정하지 않는다. 다음 추천 요청부터 다시 검사한다. 이미 표시된 카드는 앱이 성공 응답을 받고 제거한다.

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
    "code": "RECOMMENDATION_UNAVAILABLE",
    "message": "추천을 일시적으로 조회할 수 없습니다.",
    "requestId": "req_example"
  }
}
```

| HTTP | code | 처리 |
| --- | --- | --- |
| 400 | `INVALID_ARGUMENT` | 요청 수정. 페이지 토큰 오류는 C-05 확정 후 추가 |
| 401 | `UNAUTHENTICATED` | 기존 인증 갱신·로그인 처리 |
| 403 | `FORBIDDEN` | 다른 viewer의 token 사용 등 권한 불일치 |
| 409 | `EVENT_ID_CONFLICT` | 제외 명령 ID 재사용 오류. 자동으로 새 ID를 만들어 재전송하지 않음 |
| 410 | `TOKEN_EXPIRED` | 만료된 조작은 현재 카드에서 다시 수행 |
| 413 | `PAYLOAD_TOO_LARGE` | 이벤트 배치 축소 |
| 429 | `RATE_LIMITED` | `Retry-After` 이후 재시도 |
| 503 | `RECOMMENDATION_UNAVAILABLE` | backoff. 차단 검사를 생략하지 않음 |

이벤트 배치 내부의 개별 권한·토큰 오류는 전체 HTTP 403/410 대신 해당 항목의 rejected로 반환한다. 인증 자체 실패는 전체 401이다. 기존 공통 오류 envelope가 있으면 C-02에서 그 형식에 맞춘다.

## 8. 내부 배치 → 백엔드 계약

물리 계약은 [저장 스키마](storage-schema.md)가 기준이다. SQL 신규 테이블은 recommendAiGeneration·recommendAiHead뿐이다. h·고정 목록 테이블은 생성하지 않는다.

| 데이터 | 계약 |
| --- | --- |
| 관심 generation | 모델 쌍·K·형식·storedM·입력·검증·신선도, surface/선택 정책과 독립 |
| userFeedCluster | generation·user·cluster별 top-M 재정규화 ratio·clusterRank, 구 feedClusterId=NULL |
| feedCluster | feedAiModelId·feedId별 현재 clusterId·feedCreatedAt·assetRevision, 관심 generation과 독립 |
| head | surface·실험군별 generationId + servingPolicyVersion + revision CAS |
| 검증 artifact | full p·retainedMass·예정 사용자 ready/missing·행 수·hash·watermark |
| 별도 실험/계측 저장소 | 배정·request/delivery·typed target·실제 impression·행동·제외. 기존 저장소 재사용 여부 미확인 |

발행은 완성된 관심 데이터를 검증한 뒤에만 허용한다. 사용자당 행 수 <= storedM, 좌표 < K, ratio 양수·합계 오차 <= 1e-6, 연속 rank·중복 없음·모델 관계 일치를 확인한다. 부분 누락을 missing으로 숨기지 않는다. 요청 경로는 artifact를 읽지 않는다. published 관심은 불변이지만 현재 매핑은 이미지 revision에 따라 갱신된다.

공유 generation의 최초 published 전환과 head CAS를 트랜잭션으로 처리한다. 다른 head에 연결해도 유효 기한은 초기화하지 않는다. 모든 head·진행 중 요청·rollback 보존이 끝나기 전 generation을 정리하지 않는다. 매핑 writer는 구 이미지 작업의 늦은 완료를 거절하고 reader도 현재 revision을 검사한다. 구 reader/writer 전환은 새 데이터 적재보다 먼저다.

## 9. 구현 순서와 계약 검증

1. 기존 라우트·DTO·자격·이미지 revision·reader/writer를 확보하고 C-05의 페이지 간 반복 억제를 정한다.
2. 기존 배정·요청·노출·행동 저장소 재사용을 판단하고 listId 없는 계측을 먼저 연결한다.
3. top-M 형식 검증·writer·공유 generation 발행·현재 매핑의 조건부 갱신을 구현한다.
4. 피드 selector·작성자 기반 프로필 selector를 연결하고 사진·현재 자격·fallback·실제 계측을 검증한다.

최종 피드 20개에 작성자가 10명뿐이어도 프로필은 더 넓은 후보 풀에서 20명을 찾을 수 있는지 확인한다. 다른 모델의 같은 clusterId 혼합, 부분 적재, 만료·동시 head 전환, stale image 작업, 동일 작성자 중복, 페이지 반복·후보 부족을 검증한다. A/B는 배정 후 실패·무행동·fallback, 실제 노출/열기 재전송·역순·재열기·귀속을 포함한다. 실제 DB 실행 계획·부하·품질은 후속 통합 검증이며 이번 문서 수정으로 완료하지 않았다.

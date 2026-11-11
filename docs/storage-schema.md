# 추천 저장 스키마

기준일: **2026-11-11 · 단순화 구조 채택, SQL·설계 반영 단계**. 운영 DB 적용, writer·백엔드·대시보드 전환은 하지 않았다. [004 SQL](../sql/004_setup_recommendation_ai_writer.sql)은 변경 기록이며 자동 마이그레이션이 아니다. [검토 이력](recommendation-storage-simplification-proposal-2026-11-11.md)의 제안을 아래 계약으로 구체화한다.

## 테이블의 역할과 관계

핵심 추천 저장소는 **기존 4개 + 신규 2개**다. A/B 배정·요청·실제 노출·행동 저장소는 별도이며 기존 시스템 재사용 여부를 확인해야 한다. `userProfileCluster`, `userRecommendList`는 생성하지 않는다. 이미 존재하는 테이블을 삭제하는 SQL도 없다.

```mermaid
flowchart TD
    FM["기존 feedAiModel<br/>이미지 분류 모델·클러스터 좌표계"]
    UM["기존 보완 userFeedAiModel<br/>관심 모델 → 이미지 모델 연결"]
    G["신규 recommendAiGeneration<br/>완료된 top-M 관심 데이터 버전"]
    H["신규 recommendAiHead<br/>영역·실험군 → 데이터 + 선택 정책"]
    P["기존 보완 userFeedCluster<br/>generation·사용자별 관심 비중"]
    F["기존 보완 feedCluster<br/>모델별 현재 피드 분류"]
    FM -->|호환 모델| UM
    FM -->|같은 좌표계| G
    UM -->|모델 하나로 여러 배치| G
    G -->|여러 사용자·클러스터 행| P
    G -->|여러 영역·실험군이 공유| H
    FM -->|모델·피드별 1행| F
    P -.->|같은 모델의 clusterId로 후보 검색| F
    classDef added fill:#dcfce7,stroke:#15803d
    class G,H added
```

화살표는 **논리 관계이며 FOREIGN KEY를 만들지 않는다**. `userFeedCluster`의 클러스터 좌표는 개별 `feedCluster` 행의 PK를 참조하지 않는다.

| 테이블 | 기능 | 핵심 변경 |
| --- | --- | --- |
| feedAiModel | 인코더·전처리·중심점·K·clusterId 의미가 고정된 이미지 모델 등록 | 기존 구조 유지 |
| userFeedAiModel | 사용자 관심을 계산하는 모델 등록 | 호환 feedAiModelId 추가 |
| feedCluster | 신규·변경 피드를 모델별로 분류하고 현재 후보 공급 | feedCreatedAt·assetRevision 추가, 모델/피드 유일 키 |
| userFeedCluster | 사용자 관심의 상위 M개 비중 | generationId·clusterId 추가, ratio·clusterRank 재사용 |
| recommendAiGeneration | 완료된 관심 데이터의 출처·형식·검증·유효 기한 | 신규. surface·선택 정책과 독립 |
| recommendAiHead | 현재 요청에 사용할 데이터와 선택 정책 지정 | 신규. surface·실험군별 generationId + servingPolicyVersion |

## 기존 스키마에 관한 근거

2026-11-10 MySQL 8.4.9에서 기존 네 테이블의 SHOW CREATE TABLE·인덱스 메타데이터만 확인했다. 11월 11일에는 DB에 접속하지 않았다. 기존 PK·모델 ID는 signed INT, 엔진은 InnoDB, FK는 없었다. `userFeedCluster`에는 이미 `clusterRank INT`, `ratio DECIMAL(6,5)`가 있다. `feedCluster`의 `(feedAiModelId, feedId, clusterId)`, `(feedAiModelId, clusterId, feedId)`는 일반 인덱스이므로 모델별 피드 유일성을 보장하지 않는다.

업무 행·중복 여부·실행 계획·성능은 확인하지 않았다. 신규 테이블이 제한된 계정의 메타데이터에 보이지 않았다는 사실만으로 부재를 단정하지 않는다. 기존 `feedRecommend`는 이름만 확인했고 SHOW CREATE 권한이 없어 내부 구조·재사용 가능 여부를 판단하지 않았다.

## 모델별 현재 피드 매핑

`feedCluster`의 기존 PK와 컬럼·인덱스를 유지한다. 새 유일 키는 `(feedAiModelId, feedId)`, 후보 조회 인덱스는 `(feedAiModelId, clusterId, feedCreatedAt DESC, feedId DESC)`다. **기존 중복 및 reader/writer 호환 확인 후에만 적용한다.** SQL은 중복을 삭제하거나 임의로 대표 행을 고르지 않으며 중복이 있으면 UNIQUE 추가가 실패한다.

`feedCreatedAt`은 원천 게시 시각이며 매핑 삽입 시각인 기존 `createdAt`과 다르다. `assetRevision`은 실제 분류한 이미지 버전이다. 구 행은 두 필드를 모두 NULL로 보존하고 새 reader는 둘 다 준비되고 `0 <= clusterId < K`인 행만 사용한다. 새 writer는 둘을 함께 기록한다. 작성자·사진 URL·공개 상태는 제한된 feed ID를 원천에서 일괄 조회한다. ownerUserId 복사·작성자 인덱스는 이번에 추가하지 않는다.

분류는 관심 배치와 독립적이다. `feedCluster.generationId`는 추가하지 않는다. 같은 모델의 매핑은 새 피드·이미지 수정에 따라 갱신되므로 같은 관심 generation에서도 후보가 달라질 수 있다. 모델 의미가 바뀌면 새 feedAiModelId를 사용한다.

늦게 완료된 구 이미지 작업이 최신 결과를 덮지 못하도록 원천 revision 검사와 매핑 쓰기를 동시성 제어로 연결해야 한다. 단순 SELECT 후 무조건 UPDATE는 충분하지 않다. 원천 변경 경로와 공유하는 잠금 또는 revision 조건부 갱신·작업 token을 확정하고, 조회 시에도 현재 revision과 일치하지 않는 매핑을 제외한다. 실제 원천 revision 규칙·writer 구현은 후속 작업이다.

## 사용자 top-M 관심 데이터

`userFeedCluster`의 기존 PK·userId·userFeedAiModelId·ratio·clusterRank를 유지한다. 새 행은 generationId·clusterId를 기록하고 구 `feedClusterId`는 NULL로 둔다. 유일 키는 `(generationId, userId, clusterId)`와 `(generationId, userId, clusterRank)`다. 구 generationId=NULL 행은 새 reader와 섞지 않는다.

형식 `top-m-renormalized-v1`의 계약:

- 전체 p는 불변 artifact에 보존한다. 양수 좌표를 원래 비중 내림차순, 동률 clusterId 오름차순으로 정렬하고 최대 storedM개를 선택한다.
- 선택 전 질량 `retainedMass = sum(p[c])`와 전체 p의 위치·hash, 사용자별 ready/missing·예상 행 수는 검증 artifact에 남긴다.
- DB `ratio = p[c] / retainedMass`이며 DECIMAL(18,15)로 저장한다. 좌표 중복 없음, 0 < ratio <= 1, 합계 오차 <= 1e-6, rank는 1부터 연속이다. 좌표는 0 이상 K 미만, 사용자당 행 수는 storedM 이하이다. 직렬화 후에도 이 조건을 검증한다.
- storedM은 최대 보존 좌표 수이며 초기 후보값은 50이다. 양수 좌표가 적으면 더 적은 행을 저장한다. 정보가 없으면 missing으로 기록하며 사용자마다 균등 K행을 만들지 않는다.
- top50 데이터로 top20 정책을 실행하면 상위 20개를 다시 정규화한다. 정책의 요구 M이 storedM보다 크면 해당 head 발행을 거절한다. 잘린 좌표를 원래 확률 0으로 해석하지 않는다.

구 `feedClusterId`를 그대로 복사해 clusterId로 채우거나 구 ratio를 재정규화하는 데이터 변환은 포함하지 않는다. 새 데이터는 검증된 입력·모델로 생성한다. 현재 오프라인 `local-preference-v1` 검증기는 전체 p용이며 새 DB 형식 검증을 구현한 상태가 아니다.

## Generation과 Head

`recommendAiGeneration`은 generationId, 두 모델 ID, bundleId, clusterVersion·clusterK, featureSnapshotId, **storedM·preferenceFormatVersion**, inputManifest, validationManifestUri/Hash·validationResult, 상태·시각을 저장한다. surface·servingPolicyVersion은 넣지 않는다. 상세 전체 p·retained mass·예정 사용자·watermark·행 수·hash는 manifest가 가리키는 artifact에 보존하고 요청 경로에서 artifact를 읽지 않는다.

`userFeedAiModel.feedAiModelId == generation.feedAiModelId`, 관심 행의 모델 ID 일치, 좌표·행 수·합계·missing 상태를 검증한 뒤 ready가 된다. 데이터는 발행 후 불변이다. SQL CHECK는 개별 행의 일부 조건만 검사하며 참조·집계·상태 전이·불변성을 보장하지 않는다.

`recommendAiHead`의 PK는 `(surface, experimentKey, experimentArm)`, 값은 **generationId·servingPolicyVersion·revision·updatedAt**이다. 비실험은 default/control이다. 동일 관심 G11을 피드 A/top20, 피드 B/top50, 프로필/작성자 선택이 공유할 수 있다. 서로 다른 관심 모델이면 다른 generation을 가리켜도 된다.

발행은 대상 generation 검증·잠금 후 `WHERE revision = expectedRevision` CAS로 generation과 정책을 함께 바꾸고 revision을 증가시킨다. 최초 published 전환과 head 갱신은 같은 트랜잭션이다. 이미 published인 generation을 다른 head에 연결해도 publishedAt·serveUntil은 갱신하지 않는다. 서로 다른 head는 독립적으로 전환할 수 있다. 모든 head와 실행 중 요청·rollback 보존을 확인하기 전 generation을 retired로 바꾸거나 정리하지 않는다.

신선도는 기존 초기값을 유지한다. 필수 원천별 `completeThrough + 허용 지연(기본 24시간)`의 최솟값이 inputFreshUntil이며 `serveUntil = min(inputFreshUntil, 최초 publishedAt + 24시간)`이다. SQL에도 24시간 상한을 유지한다. 이는 측정된 보장이 아니라 현재 설계값이며, 변경 시 SQL·writer·reader 계약을 함께 수정한다. 만료된 generation은 fallback하며 rollback으로 시계를 초기화하지 않는다.

## 백엔드 조회·프로필·실험

요청마다 안정적 실험 배정 → head와 generation을 한 번 읽기 → 모델·형식·정책·신선도 확인 → top-M 조회 → 같은 이미지 모델의 클러스터별 후보 제한 조회 → 현재 자격·revision 확인 → 선택·카드 조회 순서다. head를 요청 중 다시 읽어 버전을 섞지 않는다.

피드는 관심 비율에 따른 슬롯 배분과 작성자 상한을 적용한다. **프로필은 최종 피드 페이지를 중복 제거하는 것이 아니라, 제한된 후보 풀에서 작성자를 중복 제거한 뒤 사람 수 기준으로 선택한다.** 같은 사람이 여러 클러스터에 있더라도 한 번만 선택한다. 작성자의 게시 수를 사람 점수로 합산하지 않으며 관심 후보 중 유효한 작품을 대표 피드로 쓴다. 다작·최근 게시 편향과 후보 부족은 평가한다.

`userRecommendList` 없이 매 요청 선택하므로 페이지 순서·과거 후보 재현을 보장하지 않는다. 요청 내 중복은 제거하고 페이지 간 반복 억제 방식·기간·제외 개수 상한은 백엔드 계약 확정 항목으로 남긴다. 목록 제거는 실험 로그 제거가 아니다. 배정·request/delivery·실제 노출·행동에는 listId 없이도 generation, head revision, 정책, arm, fallback, typed target·순위·대표 피드를 연결해야 한다. 물리 저장 위치는 기존 로그 확인 후 결정하며 이번 SQL에는 추가하지 않는다.

## 적용 순서와 현재 한계

1. 실제 적용 이력·중복·기존 consumer·isActive·feedClusterId 사용처를 확인한다.
2. 구 모델별 DELETE/replace와 generation을 모르는 reader를 전환·격리한다. 새 모델 ID만 쓰는 것으로 모든 구 reader의 혼합을 막는다고 가정하지 않는다.
3. 중복 처리·revision 계약을 확정한 뒤 스키마를 적용하고, 새 형식 writer·발행 검증·백엔드를 연결한다. 기존 행을 추측해 보정하지 않는다.
4. A/B 기록, 반복 억제, 자격 검사, 동시 갱신·rollback 및 실제 조회 비용을 검증한 뒤 전환한다.

현재 변경은 SQL·문서뿐이다. 004는 기존 네 테이블의 미확장 스키마를 전제로 한 기록이다. 이전 변경안이 이미 적용됐다면 별도 diff·전환 SQL이 필요하며, 이번 파일에는 DROP이나 자동 역변환이 없다.

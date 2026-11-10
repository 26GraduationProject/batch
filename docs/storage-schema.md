# 추천 저장 스키마와 기존 테이블 재사용

기준일: 2026-11-10. 사용자가 제공한 DDL과 실제 DB의 SHOW CREATE TABLE 4개를 현재 스키마의 근거로 사용한다. 이 문서는 기존 테이블과 **앞으로 적용할 컬럼·인덱스·신규 테이블**을 구분한다. 운영 DB에서는 메타데이터만 조회했으며 업무 행 조회·DDL 실행은 하지 않았다. 타입·migration 순서는 기존 ORM과 읽기·쓰기 경로를 확인한 뒤 REC-001·012에서 확정한다.

구조는 `배치 → DB의 p·h·피드 매핑 → 기존 백엔드 후보 선택·정렬 → userRecommendList → 카드 응답`이다. 별도 추천 서버나 사용자별 최종 ID 목록의 사전 적재는 없다.

## 2026-11-10 실제 스키마 확인으로 정정

`codex-readonly`로 inpose의 SHOW CREATE TABLE과 컬럼 메타데이터를 확인했다. 서버는 MySQL 8.4.9, 기존 ID는 signed INT다. **userFeedCluster에는 이미 clusterRank INT와 ratio DECIMAL(6,5)가 있다.** 11월 7일의 컬럼 부재 판단은 이 확인 결과로 정정한다. 논리 weight/rank를 새 물리 컬럼으로 중복 추가하지 않고 ratio/clusterRank를 재사용한다. 새 generation 경로에 필요한 generationId·clusterId를 추가하고 ratio 정밀도를 확대하는 별도 변경안을 작성했다. [생성·권한·변경 SQL](../sql/README.md)을 따른다. 실제 데이터 조회·DDL·GRANT 실행은 하지 않았다.

## 2026-11-10 재조회와 이름·FK 정리

SSH 경유 `codex-readonly` (`aiReader`)로 실제 MySQL 8.4.9의 네 추천 테이블 SHOW CREATE TABLE을 다시 확인했다. 네 테이블 모두 InnoDB, signed INT AUTO_INCREMENT PK, FK 없음이며 기존 컬럼·인덱스는 아래 설명과 일치한다. 신규 이름·이전 제안 이름은 이 계정에 보이는 테이블 목록에 없었다. 계정의 메타데이터 가시성은 권한에 따라 제한될 수 있다.

기존 `feedRecommend` 이름도 확인했지만 해당 테이블의 SHOW CREATE 권한은 거절되어 내부 스키마는 확인하지 않았다. 업무 행 조회·DDL·GRANT는 실행하지 않았다. 기존 명명 규칙에 맞춘 신규 이름은 `recommendAiGeneration`, `recommendAiHead`, `userRecommendList`, `userProfileCluster`다. 이전 이름과의 대응은 [SQL 안내](../sql/README.md#생성보완-범위)에 정리했다.

사용자 요청에 따라 신규·확장 SQL에는 FOREIGN KEY를 두지 않는다. PK·UNIQUE·CHECK 및 모델·generation 조회 인덱스는 유지한다. 존재하지 않는 모델·generation 참조와 surface 불일치는 DB가 막지 않으므로 향후 writer/backend가 검증해야 한다. 기존 FK를 운영 DB에서 삭제한 것은 아니다.

## 재사용과 추가 범위

| 구분 | 테이블 | 결정 |
| --- | --- | --- |
| 기존·재사용 | feedAiModel | 이미지 인코더·클러스터 모델 등록. 기존 PK·title·content 유지 |
| 기존·보완 | feedCluster | 피드→클러스터 매핑. generation별 불변 적재와 후보 조회에 필요한 필드·인덱스 추가 |
| 기존·보완 | userFeedAiModel | 사용자 선호 모델 등록. 기준 클러스터 모델인 feedAiModelId 연결 추가 |
| 기존·보완 | userFeedCluster | 사용자 선호 p 저장. clusterId·generationId 추가, 기존 ratio·clusterRank 재사용 |
| 신규·추천 데이터 | userProfileCluster | 사용자 포트폴리오 h 저장. p와 별도 의미이며 같은 클러스터 공간 사용 |
| 신규·발행 | recommendAiGeneration | 함께 사용할 모델·p·h·피드 매핑과 정책·입력 시각을 묶는 발행 단위 |
| 신규·활성 버전 | recommendAiHead | surface·실험별 활성 generation 포인터 |
| 신규·조회 결과 | userRecommendList | 실제 첫 조회에서 백엔드가 선택한 ID·순서를 페이지 수명 동안 고정 |

앞서 제안한 `recFeedCluster`·`recUserPreference`·`recUserPortfolio`는 각각 `feedCluster`·`userFeedCluster`·`userProfileCluster`로 대체하며 중복 생성하지 않는다. recItem도 만들지 않는다. 별도 recUserDistribution 테이블은 초기 범위에서 제외하고 분포 상태는 아래 발행 manifest에서 검증한다.

위 신규 4개는 추천 데이터·발행·페이지 유지의 핵심 범위다. 실제 노출 피드백·실험·배치 복구를 위한 recEvent·recDelivery·recAssignment·recTask 등은 [기존 보조 모델 계획](mvp-design.md#추가-데이터-모델)에 남긴다. 이들을 이미 생성했거나 핵심 신규 4개만으로 전체 계측이 완성된 것으로 표시하지 않는다.

## 현재 DDL에서 확인한 사실 (2026-11-10)

- feedAiModel과 userFeedAiModel은 각각 ID·isActive·createdAt·title·content만 있다. 두 모델을 연결하는 컬럼은 없다. isActive는 enum 플래그이며 surface별 원자적 발행이나 활성 행 유일성을 보장하는 제약이 아니다.
- feedCluster는 feedId·clusterId·feedAiModelId를 저장한다. `(feedAiModelId, feedId, clusterId)`와 `(feedAiModelId, clusterId, feedId)`는 일반 인덱스이며 UNIQUE가 아니다. feedClusterId는 매핑 행의 PK다.
- userFeedCluster에는 userId·userFeedAiModelId·feedClusterId·clusterRank·ratio가 있고 `(userId, userFeedAiModelId, clusterRank)` 인덱스도 있다. ratio는 DECIMAL(6,5)다. generationId·clusterId는 없으며 FK 선언도 없다. feedClusterId의 실제 참조 의미는 reader/writer 확인 전 단정하지 않는다.
- feedCluster.createdAt은 매핑 행의 기본 삽입 시각이다. 피드 게시 시각과 동일하다고 가정해 최신 피드 정렬에 사용하지 않는다.

## 기존 테이블 보완 계획

### feedAiModel과 userFeedAiModel

feedAiModel의 기존 등록 역할을 유지하고, feedAiModelId와 실제 encoder·centroids hash·clusterVersion·K의 고정 관계를 bundle manifest로 기록한다. 같은 ID의 클러스터 의미를 덮어쓰지 않는다. 중심점·K가 바뀌면 새 feedAiModelId를 등록한다. title·content 문자열을 파싱해 버전 계약을 대신하지 않는다.

userFeedAiModel에는 `feedAiModelId`를 추가해 선호 모델이 사용하는 클러스터 공간을 연결한다. 기존 PK는 유지한다. 두 모델 ID의 숫자가 같다고 자동 연결하지 않으며 실제 학습·클러스터 artifact를 기준으로 관계를 채운다. 입력 feature schema·학습 모델 hash는 bundle로 추적한다. recommendAiGeneration에는 두 모델 ID를 함께 기록하고 `userFeedAiModel.feedAiModelId == recommendAiGeneration.feedAiModelId` 및 bundle 일치를 검사한다.

모델 등록 ID는 계산 방법의 버전이고 generationId는 같은 모델로도 반복 생성하는 데이터 snapshot이다. 두 개념을 하나로 합치지 않는다. 새 추천 경로의 활성 선택은 recommendAiHead로만 결정하며 기존 isActive 플래그를 별도 진실의 원천으로 읽지 않는다. 기존 서비스가 isActive를 사용한다면 REC-001·013에서 전환 호환성을 확인한다.

### feedCluster

기존 feedClusterId PK, feedId·clusterId·feedAiModelId·createdAt을 유지한다. 다음 필드는 새 경로를 위한 추가안이며 아직 DDL에 없다.

| 추가 필드 | 용도 |
| --- | --- |
| generationId | 같은 snapshot의 피드 매핑 선택. 새 writer의 행은 필수 |
| ownerUserId | 작성자 제한·프로필 대표 피드 후보 조회용 원천 복사값 |
| feedCreatedAt | 피드의 실제 게시 시각 복사값. 기존 createdAt과 구분 |
| assetRevision | 분류에 사용한 이미지 revision. 현재 revision이 다르면 후보에서 제외 |

새 경로의 UNIQUE는 `(generationId, feedId)`다. 동일 generation·feed의 중복 분류는 허용하지 않는다. 조회 인덱스 후보는 `(generationId, clusterId, feedCreatedAt DESC, feedId DESC)`와 `(generationId, ownerUserId, clusterId, feedCreatedAt DESC, feedId DESC)`다. 실제 쿼리·인덱스는 REC-013·017에서 검증한다. owner·게시 시각·revision의 원천 컬럼과 변경 의미도 기존 코드로 확인한다.

### userFeedCluster

기존 PK·userId·userFeedAiModelId·createdAt·clusterRank·ratio를 유지하고 `generationId`, `clusterId`를 추가한다. 논리 weight는 기존 ratio, 논리 rank는 기존 clusterRank에 대응한다. ratio를 DECIMAL(18,15)로 넓혀 작은 비중의 반올림 오차를 줄인다. 새 행은 generationId·clusterId·양수 ratio·양수 clusterRank가 필수이며 분포 합은 1(오차 1e-6 이내)이다. UNIQUE `(generationId, userId, clusterId)`와 `(generationId, userId, clusterRank)`를 둔다. 기존 generationId=NULL 행의 값·PK는 보존한다.

새 p는 `(generationId → feedAiModelId, clusterId)`로 **클러스터 자체**를 가리킨다. feedClusterId를 clusterId로 이름만 바꾸거나 값을 그대로 복사하지 않는다. 특정 피드 매핑 행을 가리키는 구조로 선호 분포를 저장하지 않는다.

기존 feedClusterId는 호환 기간 동안 유지하되 nullable로 바꾸고 새 p writer는 null을 기록하는 방향을 택한다. 기존 값의 의미·참조를 확인한 뒤에만 구 경로 폐기·컬럼 제거를 검토한다. 기존 ratio가 있더라도 클러스터·모델 의미를 검증하지 않고 새 generation으로 자동 변환하지 않는다. PK 삽입 순서나 균등값으로 비중을 추정하지 않으며 새 분포는 확인된 모델·입력으로 재계산한다. 균등 prior가 필요하면 별도 버전 정책으로 명시한다.

## 신규 핵심 테이블

### userProfileCluster

논리 PK는 `(generationId, userId, clusterId)`이고 `weight`, `rank`를 저장한다. UNIQUE `(generationId, userId, rank)`, 역조회 인덱스 `(generationId, clusterId, weight DESC, userId)`를 둔다. p와 같은 generation·클러스터 공간을 사용하지만 값은 실제 작업물 집계로 만든다. portfolioVersion은 초기에는 generationId로 표현하며 별도 포트폴리오 모델 등록 테이블은 만들지 않는다. 포트폴리오가 없으면 행을 생성하지 않고 발행 manifest에 missing 사유를 남긴다.

### recommendAiGeneration

주요 필드는 generationId PK, surface, feedAiModelId, userFeedAiModelId, bundleId, clusterVersion·clusterK, featureSnapshotId, servingPolicyVersion, inputManifest, validationManifestUri·validationManifestHash, 상태·검증 결과, publishedAt·inputFreshUntil·serveUntil이다.

같은 generation의 userFeedCluster는 지정한 userFeedAiModelId를, feedCluster는 지정한 feedAiModelId를 사용해야 한다. userProfileCluster는 generation의 클러스터 버전을 상속한다. feed generation은 p와 피드 매핑, profile generation은 viewer·candidate의 p/h와 대표 피드 매핑을 요구한다. 모델 ID·분포·매핑·정책을 함께 검증한 뒤 ready→published 전환한다.

ready/missing·source·confidence·sourceCount·예상 rowCount는 사용자·분포 종류별 검증 manifest에 저장한다. manifest는 배치 artifact로 불변 저장하고 URI·hash로 연결하며 발행 전에 실제 DB 행과 대조한다. ready의 일부 행 누락·미처리 사용자를 missing으로 숨겨 발행하지 않는다. missing은 명시적 사유와 0행을 요구한다. **백엔드는 artifact를 읽지 않는다.** 검증 완료된 generation의 분포 행이 없으면 해당 방향을 결측으로 처리하고, 존재하는 분포의 생략 좌표만 0으로 본다. 부분 분포의 합계 오류는 fallback·오류 관측 대상으로 둔다. 발행 후 행은 수정하지 않는다.

### recommendAiHead와 userRecommendList

recommendAiHead는 `(surface, experimentKey, experimentArm)` PK와 generationId·revision을 갖고 CAS로 전환한다. 비실험은 default/control 경로다. 여러 isActive 플래그를 순서대로 바꾸는 방식으로 발행하지 않는다.

userRecommendList는 listId PK, viewerId, surface, generationId, servingPolicyVersion, selectionContext, 배정 정보, typed target·순위·source·scoreMode·fallback 정책/사유, filterFingerprint, createdAt·expiresAt을 저장한다. 첫 요청에서만 후보 선택·정렬하며 다음 페이지는 이 순서를 따른다. generation 사용 목록의 만료는 `min(createdAt + 30분, generation.serveUntil)`이다.

## 전환과 검증 순서

1. **REC-001:** 제공된 DDL을 기준으로 기존 reader/writer·ORM, feedClusterId의 실제 의미, model isActive 사용처를 대조한다. 프로덕션 데이터 조회가 필요하면 기존 범위 승인 규칙을 따른다.
2. **REC-004·012:** 기존 PK 보존·추가 컬럼·모델 관계·generation 제약·인덱스를 담은 migration을 작성한다. 전환기 legacy 행은 generationId가 null일 수 있지만 새 writer에는 필수다. 새 경로는 head가 지정한 generation만 조회하며 legacy 행과 혼합하지 않는다.
3. **REC-005~007·012:** 원천과 확인된 artifact로 새 p/h·피드 매핑 artifact를 준비하고 분리된 fixture·검증 환경에서 writer를 확인한다. 공유 DB에는 다음 호환 전환을 완료하기 전 새 generation 행을 넣지 않는다. 구 데이터나 숫자 ID를 임의 변환하지 않는다.
4. **REC-013:** 기존 reader를 generation 필터와 새 p 계약으로 전환하고 fixture·shadow로 검증한다. 공유 테이블의 구 reader가 modelId만으로 모든 행을 읽으면 여러 generation이 중복 반환되므로, 그 reader를 전환하거나 새 행을 배제하는 호환 필터를 준비하기 전에는 같은 테이블에 새 snapshot 행을 적재하지 않는다. 구 writer의 delete/replace도 새 행에 적용되지 않게 격리하거나 비활성화한다.
5. **REC-012·017·018:** 호환 전환이 완료된 뒤 공유 DB의 미발행 generation에 적재하고 검증 후 head를 전환한다. 새 경로 전환·head rollback·백엔드 code rollback·기존 consumer 호환을 검증한다. 열린 목록·진행 중 요청·rollback 보존 범위가 끝나기 전 generation을 삭제하지 않는다. 구 컬럼·행 삭제는 사용처가 없음을 확인한 별도 정리 작업이다.

현재 참조 snapshot의 `pipeline/user_cluster_affinity.py`는 userFeedCluster에 `(userId, feedAiModelId, clusterId)`를 INSERT하지만, 제공된 DDL은 `(userId, userFeedAiModelId, feedClusterId)`다. 참조 viewer의 SELECT도 같은 구 스키마를 가정한다. `upload_clusters.py --replace`와 batch_assign의 기존 갱신 경로도 generation을 모른다. 이 코드들은 현재 스키마·불변 발행 계약에 그대로 사용할 수 없으며 REC-005·012의 adapter를 새 계약에 맞춰 작성한다. 문서 작성 과정에서 이 코드나 DB는 변경하지 않았다.

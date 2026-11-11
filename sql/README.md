# 추천 테이블 SQL

[004_setup_recommendation_ai_writer.sql](004_setup_recommendation_ai_writer.sql)은 **2026-11-11 채택 구조의 변경 기록·전달용 SQL**이다. 자동 실행·재실행용 migration이 아니다. 기존 001~003은 통합되어 삭제됐다. 이번 작업에서는 DB 접속·DDL·GRANT·데이터 적재를 하지 않았다.

## 생성·보완 범위

핵심 구조는 기존 4개 + 신규 2개이며 상세 관계도와 계약은 [저장 설계](../docs/storage-schema.md)에 있다.

| 구분 | 테이블 | 역할·변경 |
| --- | --- | --- |
| 기존 유지 | feedAiModel | 이미지 모델 등록 |
| 기존 보완 | userFeedAiModel | 호환 feedAiModelId 연결 |
| 기존 보완 | feedCluster | 모델별 현재 분류, feedCreatedAt·assetRevision, UNIQUE(model, feed), 후보 인덱스 |
| 기존 보완 | userFeedCluster | generationId·clusterId, ratio DECIMAL(18,15)·기존 clusterRank, 새 행의 feedClusterId=NULL |
| 신규 | recommendAiGeneration | surface와 독립된 top-M 관심 데이터·모델·형식·검증·유효 기한 |
| 신규 | recommendAiHead | surface·실험군별 generationId + servingPolicyVersion + CAS revision |

`userProfileCluster`와 `userRecommendList`는 생성 대상에서 제외했다. feedCluster에는 generationId·ownerUserId를 추가하지 않는다. FOREIGN KEY도 없다. 모델·generation 참조, 분포 합계·행 수·좌표, 불변 발행·CAS·revision 갱신은 writer/backend에서 검증해야 한다. A/B 배정·노출·행동 저장소는 별도 후속 계약이며 “신규 2개”에 포함되지 않는다.

## 적용 전제

대상은 MySQL 8.4.x, InnoDB이며 기존 네 테이블과 `'aiWriter'@'%'` 계정을 전제로 한다. 2026-11-10 확인한 기존 ID는 signed INT, userFeedCluster에는 ratio·clusterRank가 있었다. 신규 테이블이 제한된 메타데이터에 보이지 않았다는 이유로 부재를 단정하지 않는다. 이번에는 DB 상태를 다시 확인하지 않았다.

- 이 파일은 이전 4-table 변경안이 적용되지 않은 스키마용 기록이다. 이미 적용된 테이블·컬럼이 있다면 별도 전환안이 필요하다.
- feedCluster의 `(feedAiModelId, feedId)` 중복과 소비 코드 영향을 확인한 뒤 UNIQUE를 적용한다. 중복이 있으면 해당 ALTER는 실패하며 자동 삭제·정리는 없다.
- 기존 PK·컬럼·인덱스는 보존한다. 구 관심 행은 generationId=NULL, 구 매핑은 새 시각·revision=NULL로 남는다. 새 reader는 이들을 새 데이터와 혼합하지 않는다.
- 구 업로더의 모델별 DELETE/replace와 generation 없는 조회를 전환·격리해야 한다. 기존 권한을 줄이지 않았다는 사실은 구 업로더 호환을 뜻하지 않는다.
- storedM·형식 검증과 지원 정책은 애플리케이션 계약이다. 초기 24시간 신선도 상한은 SQL에도 유지한다. 모든 저장 시각은 UTC로 통일한다.

SQL에는 사전 검사 프로시저, 잠금 시간 제한, 계정 생성, 데이터 backfill, DROP이 없다. DDL·GRANT 전체를 하나의 트랜잭션으로 되돌릴 수 있다고 가정하지 않는다. 재실행·중간 실패의 자동 복구도 지원하지 않는다. 실제 적용 담당자가 대상 상태와 순서를 검토할 기록이며 이번 요청은 실행 승인이 아니다.

## aiWriter 권한

모든 대상은 `'aiWriter'@'%'`다. 기존 권한 회수는 포함하지 않는다.

| 테이블 | 부여할 권한 |
| --- | --- |
| feedAiModel / feedCluster | SELECT, INSERT, UPDATE, DELETE |
| userFeedAiModel | SELECT, INSERT |
| userFeedCluster | SELECT, INSERT, DELETE |
| recommendAiGeneration | SELECT, INSERT, 생명주기·검증 컬럼 UPDATE |
| recommendAiHead | SELECT, INSERT, generationId·servingPolicyVersion·revision·updatedAt UPDATE |

원천 user/feed/log/message 읽기, 계측 테이블, 전역 권한, CREATE/ALTER/DROP/GRANT OPTION은 추가하지 않는다. 새 관심 모델의 feedAiModelId는 INSERT 때 명시한다. 기존 모델 관계를 추측해 UPDATE하거나 isActive를 변경하지 않는다. DELETE 권한이 남아 있으므로 발행 후 불변성은 권한만으로 보장되지 않는다.

## 간단한 확인

```bash
python3 tests/mysql/verify_setup.py
```

현재 검사는 파일만 읽어 생성/보완/권한 대상, 모델별 매핑과 관심 generation의 분리, 폐기한 테이블·FK·데이터 변경 구문 부재를 확인한다. MySQL·Docker·SSH에 접속하지 않는다. SQL parser나 실제 실행 검증이 아니므로 문법·제약 동작·성능·운영 호환을 보증하지 않는다. CI의 기존 호출도 이 정적 검사로 연결된다.

2026-11-10 이전 구조의 격리 MySQL 38개 검사·오프라인 103개 통과 기록은 **현재 구조의 실행 검증 결과가 아니다**. 이전 컨테이너 검사와 합성 기존 스키마는 현재 실행 경로에서 사용하지 않는다.

# 추천 테이블 SQL

[004_setup_recommendation_ai_writer.sql](004_setup_recommendation_ai_writer.sql) 하나로 신규 테이블 생성, 기존 테이블 보완, `'aiWriter'@'%'` 권한 부여를 수행한다. 기존에 분리했던 001~003은 이 파일로 통합했다.

현재 오프라인 CLI·대시보드는 DB 없이 실행한다. 이 SQL은 이후 DB 저장·백엔드 연동을 위한 준비이며 **운영 DB에는 실행하지 않았다**. 2026-11-10 `codex-readonly`로 확인한 대상은 `inpose`, MySQL 8.4.9다. 확인 당시 기존 네 테이블은 존재하고 신규 네 테이블은 없었다. 메타데이터만 조회했으며 실제 업무 행은 읽지 않았다.

## 생성·보완 범위

기존 `feedAiModel`, `feedRecommend`, `userFeedCluster`처럼 lowerCamelCase와 전체 역할 이름을 사용한다. 피드·프로필 공통 배치 테이블은 `recommendAi`, 사용자별 테이블은 `user`로 시작한다. 이미 존재하는 `feedRecommend`와 구분하며 기존 테이블은 이름을 바꾸지 않는다.

| 이전 제안 이름 | 현재 이름 |
| --- | --- |
| recGeneration | recommendAiGeneration |
| recHead | recommendAiHead |
| recList | userRecommendList |
| userPortfolioCluster | userProfileCluster |

| 신규 테이블 | 역할 | aiWriter에 부여하는 권한 |
| --- | --- | --- |
| recommendAiGeneration | 모델·입력·분포를 묶는 배치 버전과 검증·발행 상태 | SELECT, INSERT, 생명주기 컬럼 UPDATE |
| userProfileCluster | 사용자 작업물 분포 h | SELECT, INSERT |
| recommendAiHead | surface·실험별 현재 발행 버전 포인터 | SELECT, INSERT, generationId·revision·updatedAt UPDATE |
| userRecommendList | 백엔드가 첫 요청에서 만든 추천 순서·페이지 유지 | 부여하지 않음 |

| 기존 테이블 | 추가 또는 변경할 컬럼 | 이유 |
| --- | --- | --- |
| feedCluster | generationId, ownerUserId, feedCreatedAt, assetRevision | 배치 버전별 매핑, 작성자 제한, 실제 게시 시각 정렬, 이미지 교체 검사 |
| userFeedCluster | generationId, clusterId 추가; ratio 정밀도 확대; feedClusterId nullable 전환 | 기존 ratio·clusterRank를 선호 비중·순위로 재사용 |
| userFeedAiModel | feedAiModelId | 선호 모델이 사용하는 이미지 클러스터 모델 연결 |

기존 PK·행·인덱스는 유지한다. 기존 `userFeedCluster`에는 이미 `clusterRank INT`와 `ratio DECIMAL(6,5)`가 있으므로 중복 컬럼을 만들지 않는다. ratio를 DECIMAL(18,15)로 넓히되 기존 값을 재계산하지 않는다. 기존 행의 generationId는 NULL이며 모델 관계나 clusterId를 추정해 채우지 않는다. 신규 업무·모델 ID는 기존 signed INT에 맞춘다.

**FOREIGN KEY는 생성하지 않는다.** 기존 네 추천 테이블에도 FK가 없음을 SHOW CREATE TABLE로 재확인했다. PK·UNIQUE·CHECK·조회 인덱스는 유지하며, 기존 FK가 자동 생성하던 모델 ID 인덱스 두 개는 명시적 KEY로 보존한다. 참조 모델·generation의 존재, surface 일치, 삭제 시 참조 정리는 향후 writer/backend의 책임이다. 이 SQL에는 그 애플리케이션 검증 구현이 없다.

## 권한과 기존 업로더

통합본은 기존 Python 업로더도 사용할 수 있도록 이전 분리본보다 넓은 권한을 명시한다.

| 기존 테이블 | aiWriter에 부여하는 권한 |
| --- | --- |
| feedAiModel | SELECT, INSERT, UPDATE, DELETE |
| feedCluster | SELECT, INSERT, UPDATE, DELETE |
| userFeedAiModel | SELECT, INSERT |
| userFeedCluster | SELECT, INSERT, DELETE |

서버의 `upload_clusters.py`, `batch_assign.py`, `recommender/upload_user_clusters.py`에서 모델 등록, 모델별 삭제·재삽입, 실패 군집 재시도 UPDATE를 확인했다. 이 사용자 선호 업로더는 `feedClusterId`에 매핑 PK가 아닌 클러스터 번호를 넣는다. 통합 SQL은 기존 의미를 유지하며 새 generation 행에서만 별도 `clusterId`와 `feedClusterId=NULL`을 사용한다. 기존 업로더의 소수 5자리 반올림은 컬럼 확대만으로 달라지지 않는다.

계정을 만들거나 비밀번호를 설정하지 않는다. 원천 user/feed/log/message 읽기 권한, userRecommendList 권한, 스키마 변경·전역 권한·GRANT OPTION도 aiWriter에 추가하지 않는다. 기존 권한은 회수하지 않으므로 마지막 `SHOW GRANTS`로 유효 권한을 확인한다. [MySQL GRANT 문서](https://dev.mysql.com/doc/refman/8.4/en/grant.html).

**기존 업로더는 generation 필터 없이 모델별 DELETE·UPDATE·조회를 수행한다.** 새 generation 데이터를 적재하기 전에 기존 writer/reader를 격리하거나 generation 조건을 추가해야 한다. 이 SQL과 GRANT만으로 발행 후 불변성이나 서비스 호환이 보장되지 않는다. 실제 서비스 백엔드 ORM·쿼리 호환은 미확인이다.

## 실행 방법

대상은 MySQL 8.4.x, InnoDB다. DBA가 `inpose`에서 실행하며 기존 `'aiWriter'@'%'` 계정이 필요하다. DBA에게 DDL, 부여할 각 권한 및 GRANT OPTION, CREATE ROUTINE·ALTER ROUTINE·EXECUTE와 `mysql.user`의 User/Host 조회 권한이 있어야 한다.

mysql CLI의 관리자 login-path를 지정하고 저장소 루트에서 **파일 전체를 한 번** 실행한다. 아래 `YOUR_ADMIN_LOGIN_PATH`는 실제 관리자 login-path로 바꾼다. `codex-readonly`나 `aiWriter`로 실행하지 않는다.

```bash
mysql --login-path=YOUR_ADMIN_LOGIN_PATH --show-warnings < sql/004_setup_recommendation_ai_writer.sql
```

다른 SQL 클라이언트를 쓸 때도 DELIMITER 지원과 오류 시 중단 설정을 확인한다. `--force`나 구문별 오류 무시는 사용하지 않는다. 저장 프로시저 안에서 메타데이터 사전 검사 후 DDL·GRANT를 순서대로 실행하므로 사전 검사 실패 시 업무 테이블을 변경하지 않는다.

이전 제안 이름의 테이블 또는 신규 테이블·확장 컬럼이 이미 있거나 기존 타입·필수 인덱스가 다르면 중단한다. **멱등 스크립트가 아니므로**, 일부 구문이 적용된 뒤 실패했다면 현재 스키마를 확인하고 미적용 구문을 별도로 검토한다. [MySQL DDL·GRANT는 암묵적 COMMIT을 수반한다](https://dev.mysql.com/doc/refman/8.4/en/implicit-commit.html). 전체 파일을 하나의 트랜잭션으로 되돌릴 수 없다.

실행 중 메타데이터 잠금 대기는 10초로 제한하고 성공·실패 시 세션 설정을 복원한다. 이 값은 ALTER 전체 실행 시간의 상한이 아니다. 테이블 재구성·잠금 시간은 운영 규모에서 측정하지 않았으므로 기존 배치가 없는 점검 시간에 적용한다. 새 writer/backend 연결은 `SET time_zone = '+00:00'`을 적용하고 UTC 시각을 저장한다.

## 검증

이름 변경·FK 제거 전 버전은 2026-11-10 격리된 MySQL 8.4.9와 8.4.13에서 각각 34개 실행 검사가 통과했다. 이름 변경·FK 제거를 반영한 현재 수정본은 MySQL 8.4.9에서 **38개 실행 검사에 통과**했다. 기존 Python 오프라인 테스트도 103개 통과했다. 운영 DB 적용이나 실제 서비스 호환 검증을 뜻하지 않는다.

별도 Docker 컨테이너에서 합성 기존 스키마·행을 만들고 통합 파일을 실제 실행하는 검사를 제공한다. 운영 접속 설정을 읽지 않고 호스트 포트·볼륨을 연결하지 않으며 종료 시 테스트 컨테이너와 볼륨을 삭제한다. 비밀번호 없는 테스트 계정은 외부 네트워크가 차단된 컨테이너 안에서만 사용한다.

```bash
python3 tests/mysql/verify_setup.py
# 별도 Docker context를 사용할 경우:
python3 tests/mysql/verify_setup.py --docker-context CONTEXT
```

검사 범위는 신규 네 테이블 생성, 기존 PK·중복 행·ratio·미할당 군집 보존, 기존 업로더 형태의 DML, 신규 테이블 이름, FK 0개·참조 검증 미적용, 모델 조회 인덱스 보존, 새 generation CHECK·UNIQUE, 허용/거절 권한, 재실행·이전 이름 존재·계정 부재·스키마 불일치 시 사전 중단이다. CI에서도 같은 검사를 실행한다. 운영 데이터 분포·동시 배치·DDL 부하는 재현하지 않는다.

분포 합계 1, clusterId < K, 모델 관계, head CAS, 발행 후 불변성, 현재 자격·이미지 검사, userRecommendList 만료와 generation의 serveUntil 관계는 writer·백엔드에서 함께 검사해야 한다. JSON 내부 typed target·rank·중복·정책 규칙도 애플리케이션 검증 대상이다. [MySQL CHECK 제약 문서](https://dev.mysql.com/doc/refman/8.4/en/create-table-check-constraints.html). 피드백·실험·작업 큐 보조 테이블은 이 파일의 범위에 포함하지 않았다.

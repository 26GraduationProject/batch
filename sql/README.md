# 추천 테이블 SQL

2026-11-10 사용자 확인: feedAiModel·feedCluster·userFeedAiModel·userFeedCluster는 이미 존재하고 신규 테이블은 아직 없다.

- `001_create_recommendation_core.sql`: 신규 핵심 테이블 **4개** 생성. 기존 테이블의 변경·삭제나 데이터 적재는 없다.
- `002_grant_ai_writer.sql`: 기존 `aiWriter` 계정에 배치용 최소 권한 부여. DB명은 메타데이터로 확인한 `inpose`다. `YOUR_HOST`를 기존 계정의 Host로 치환한다. 사용자 생성·비밀번호 설정은 하지 않는다.

현재 오프라인 CLI·대시보드는 DB 없이 실행한다. 이 SQL은 이후 DB 저장·백엔드 연동을 위한 검토용 산출물이며 **어떤 DB에도 실행하지 않았다**. SQL 문법을 실제 MySQL 서버에서 실행 검증하지 않았다. 엔진은 InnoDB, 대상은 MySQL 8.0.16 이상이다. 실제 서버 버전은 메타데이터 조회에서 MySQL 8.4.9로 확인했다. [MySQL CHECK 제약 문서](https://dev.mysql.com/doc/refman/8.0/en/create-table-check-constraints.html)에 따른 행 단위 제약을 사용한다. MariaDB용으로 검증하지 않았다.

## 신규 테이블

| 테이블 | 역할 | aiWriter 권한 |
| --- | --- | --- |
| recGeneration | 모델·입력·분포를 묶는 배치 버전과 검증·발행 상태 | SELECT, INSERT, 생명주기 컬럼 UPDATE |
| userPortfolioCluster | 사용자 작업물 분포 h | SELECT, INSERT |
| recHead | surface·실험별 현재 발행 버전 포인터 | SELECT, INSERT, 포인터·revision·updatedAt UPDATE |
| recList | 백엔드가 첫 요청에서 만든 추천 순서·페이지 유지 | 부여하지 않음 |

기존 feedCluster·userFeedCluster에는 SELECT·INSERT만, 모델 등록 테이블 두 개에는 SELECT만 부여한다. 삭제 정리는 별도 운영 작업이다. 기존에 부여된 더 넓은 권한을 이 GRANT가 회수하지는 않으므로 `SHOW GRANTS`로 유효 권한을 확인한다. [MySQL GRANT 문서](https://dev.mysql.com/doc/refman/8.0/en/grant.html).

원천 user/feed/log/message 테이블 권한은 이 파일에 없다. 기존 읽기 권한을 확인하고, 필요한 원천·컬럼을 검토한 뒤 별도로 부여한다. 스키마 생성은 DBA, 이후 데이터 적재는 aiWriter가 담당한다. GRANT만으로 published generation에 대한 삽입을 막을 수 없으므로 writer의 상태 검증이 필요하다.

## 기존 테이블에 필요한 변경은 별도

| 기존 테이블 | 추가 또는 변경할 컬럼 | 이유 |
| --- | --- | --- |
| feedCluster | generationId, ownerUserId, feedCreatedAt, assetRevision | 배치 버전별 매핑, 작성자 제한, 실제 게시 시각 정렬, 이미지 교체 검사 |
| userFeedCluster | generationId, clusterId 추가; 기존 ratio 정밀도 확대·clusterRank 재사용; feedClusterId nullable 전환 | 논리 weight=ratio, rank=clusterRank로 중복 컬럼 없이 선호 저장 |
| userFeedAiModel | feedAiModelId | 선호 모델이 사용하는 이미지 클러스터 모델 연결 |

2026-11-10 `codex-readonly`로 SHOW CREATE TABLE과 information_schema만 조회했다. 실제 행은 조회하지 않았다. 기존 `userFeedCluster`에는 이미 `clusterRank INT`와 `ratio DECIMAL(6,5)`가 있었다. 이전 문서의 “순위·비중 컬럼 없음”은 현재 스키마와 달라 정정한다.

`003_extend_existing_recommendation_tables.sql`은 이 확인 결과에 맞춘 **별도 변경안**이다. 기존 PK·clusterRank·ratio를 보존하고 ratio를 DECIMAL(18,15)로 넓힌다. 최대 K=1000의 작은 비중을 소수 5자리로 반올림하면 분포 합 오차 1e-6을 넘을 수 있어 정밀도를 보완한다. 기존 값은 단순 정밀도 확대 외에 재계산하지 않는다. 기존 행의 generationId는 NULL, 새 행의 논리 weight/rank는 ratio/clusterRank다. feedClusterId를 clusterId로 복사하거나 기존 모델 관계를 숫자로 추정하지 않는다.

순서는 대상 DB 선택 → 001 신규 테이블 → 기존 reader/writer 호환 검토 → 003 컬럼·인덱스 보완 → 002 권한 부여다. `ALTER TABLE`의 잠금·실행 시간은 측정하지 않았으며 파일 작성만으로 적용·호환 검증이 완료된 것은 아니다. 현재 오프라인 기능은 이 SQL 없이 실행된다.

기존 모델·사용자·피드 ID는 signed INT로 확인했고 신규 SQL도 이에 맞췄다. 모델 등록 테이블과 신규 generation 사이 및 신규 테이블 간 FK를 포함한다. 원천 user/feed의 삭제 정책은 미확인이므로 업무 테이블에 대한 FK는 추가하지 않았다.

분포 합계 1, clusterId < K, 모델 관계, head CAS, 발행 후 불변성, 현재 자격·이미지 검사, recList 만료와 generation의 serveUntil 관계는 writer·백엔드에서 함께 검사해야 한다. JSON 내부 typed target·rank·중복·정책 규칙도 애플리케이션 검증 대상이다. 피드백·실험·작업 큐 보조 테이블은 이 파일의 범위에 포함하지 않았다.

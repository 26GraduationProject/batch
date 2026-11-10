-- Inpose 추천 저장소 준비 + 기존 업로더 권한 (MySQL 8.4, 2026-11-10)
-- 이 파일 하나를 inpose DB 관리자 계정으로 전체 실행한다.
-- 기존 분리 SQL을 대체하는 단일 진입점이다. 이미 적용한 ALTER는 재실행하지 않는다.
-- aiWriter@%는 이미 존재해야 한다. 계정 생성/비밀번호 설정은 포함하지 않는다.
-- 관리자에게 DDL/REFERENCES, 아래 부여할 권한과 GRANT OPTION, CREATE ROUTINE/ALTER ROUTINE/EXECUTE,
-- mysql.user의 User/Host 조회 권한이 필요하다. codex-readonly/aiWriter로 실행하지 않는다.
-- mysql CLI 또는 DELIMITER를 지원하는 SQL 클라이언트에서 실행한다. --force는 사용하지 않는다.
--
-- 적용 범위:
--   신규 recGeneration, userPortfolioCluster, recHead, recList 생성.
--   기존 테이블에 nullable 컬럼/인덱스 추가; ratio DECIMAL(6,5) -> DECIMAL(18,15),
--   feedClusterId nullable 전환. 기존 PK, clusterRank, ratio 값과 인덱스는 보존한다.
--   기존 행을 복사/삭제/재계산하지 않는다. 기존 행의 generationId는 NULL이다.
--   이미 부여된 권한은 회수하지 않는다. 새 GRANT 대상 Host는 모두 %다.
--
-- 호환 검토 근거: 실제 서버 /home/inpose/grade_project의 다음 파일을 읽었다.
--   pipeline/upload_clusters.py: 모델 등록, 모델별 DELETE 후 feedCluster INSERT.
--   pipeline/batch_assign.py: 모델별 존재 검사, INSERT 및 clusterId=-999 재시도 UPDATE.
--   pipeline/recommender/upload_user_clusters.py: userFeedAiModel INSERT,
--     모델별 userFeedCluster DELETE 후 (userId,userFeedAiModelId,feedClusterId,clusterRank,ratio) INSERT.
--   이 업로더의 userFeedCluster.feedClusterId는 feedCluster PK가 아니라 클러스터 번호다.
--   그 의미를 유지한다. 새 generation 행은 별도 clusterId를 쓰며 feedClusterId=NULL이다.
--   기존 업로더는 소수 5자리로 반올림한다. 컬럼 확대만으로 기존 값의 정밀도가 복구되지는 않는다.
--   새 writer/backend는 UTC 시각을 저장하고 연결마다 SET time_zone = '+00:00'을 적용한다.
--
-- 운영 경계:
--   이 파일은 저장소 준비다. 새 generation 적재/발행이나 기존 서비스 전환은 하지 않는다.
--   현재 모델 단위 DELETE/UPDATE/조회에는 generation 필터가 없다.
--   따라서 기존 코드와 새 generation 행을 동시에 운영하는 것은 호환되지 않는다.
--   기존 writer/reader를 격리하거나 generation 조건으로 수정한 뒤 새 배치를 가동해야 한다.
--   aiWriter의 기존 DELETE 권한을 유지하므로 발행 데이터 불변성이 권한만으로 보장되지 않는다.
--   experiments/viewer/app.py의 /api/user/db 및 pipeline/user_cluster_affinity.py는
--   userFeedCluster.feedAiModelId를 참조하는 오래된 경로다. 이 파일로 고쳐지지 않는다.
--   실제 서비스 백엔드 ORM/조회 코드는 확보하지 못했으므로 호환을 확정하지 않는다.
--
-- 실행 전 확인은 스키마/계정 메타데이터만 읽는다. 기대 상태와 다르면 CALL에서 중단한다.
-- 신규 테이블/컬럼이 이미 있으면 중단한다. 멱등 마이그레이션이 아니며 부분 실행 뒤에는
-- 현재 스키마를 확인해야 한다. MySQL DDL/GRANT는 전체 트랜잭션으로 롤백되지 않는다.
-- ALTER는 테이블 재구성과 잠금을 수반할 수 있다. 운영 적용은 배치가 없는 점검 시간에 한다.
-- 격리된 MySQL의 합성 스키마/데이터로 실행 검증한다: tests/mysql/verify_setup.py.
-- 운영 DB에는 실행하지 않았다. 테스트 결과/실행 안내는 sql/README.md를 참고한다.
-- https://dev.mysql.com/doc/refman/8.4/en/create-table-check-constraints.html
-- https://dev.mysql.com/doc/refman/8.4/en/grant.html

USE `inpose`;

-- 이 스크립트 전용 임시 프로시저만 정리한다. 업무 테이블을 DROP하지 않는다.
DROP PROCEDURE IF EXISTS `_setup_recommendation_20261110`;
DELIMITER $$
CREATE PROCEDURE `_setup_recommendation_20261110`()
SQL SECURITY INVOKER
BEGIN
    DECLARE previous_lock_wait BIGINT UNSIGNED DEFAULT 31536000;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET SESSION lock_wait_timeout = previous_lock_wait;
        RESIGNAL;
    END;

    SET previous_lock_wait = @@SESSION.lock_wait_timeout;
    SET SESSION lock_wait_timeout = 10;

    IF VERSION() NOT LIKE '8.4.%' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Expected MySQL 8.4.x; review this migration for your server version';
    END IF;
    IF @@SESSION.foreign_key_checks <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Enable foreign_key_checks before running this migration';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM mysql.user WHERE User = 'aiWriter' AND Host = '%') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Existing aiWriter@% account is required; this script does not create accounts';
    END IF;
    IF (SELECT COUNT(*) FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = 'inpose' AND TABLE_TYPE = 'BASE TABLE' AND ENGINE = 'InnoDB'
          AND TABLE_NAME IN ('feedAiModel', 'feedCluster', 'userFeedAiModel', 'userFeedCluster')) <> 4 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Expected four existing InnoDB recommendation tables in inpose';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = 'inpose'
          AND TABLE_NAME IN ('recGeneration', 'userPortfolioCluster', 'recHead', 'recList')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'New tables already exist; stop and inspect partial or completed migration';
    END IF;
    IF (SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'inpose' AND COLUMN_TYPE = 'int' AND IS_NULLABLE = 'NO'
          AND (TABLE_NAME, COLUMN_NAME) IN (
            ('feedAiModel', 'feedAiModelId'),
            ('feedCluster', 'feedClusterId'), ('feedCluster', 'feedId'),
            ('feedCluster', 'clusterId'), ('feedCluster', 'feedAiModelId'),
            ('userFeedAiModel', 'userFeedAiModelId'),
            ('userFeedCluster', 'userFeedClusterId'), ('userFeedCluster', 'userId'),
            ('userFeedCluster', 'userFeedAiModelId'), ('userFeedCluster', 'feedClusterId'),
            ('userFeedCluster', 'clusterRank'))) <> 11 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Legacy ID/rank columns differ from expected signed INT NOT NULL definitions';
    END IF;
    IF (SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'inpose' AND COLUMN_KEY = 'PRI' AND EXTRA LIKE '%auto_increment%'
          AND (TABLE_NAME, COLUMN_NAME) IN (
            ('feedAiModel', 'feedAiModelId'), ('feedCluster', 'feedClusterId'),
            ('userFeedAiModel', 'userFeedAiModelId'), ('userFeedCluster', 'userFeedClusterId'))) <> 4 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Expected existing AUTO_INCREMENT primary keys';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'inpose' AND TABLE_NAME = 'userFeedCluster' AND COLUMN_NAME = 'ratio'
          AND COLUMN_TYPE = 'decimal(6,5)' AND IS_NULLABLE = 'NO') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Expected existing userFeedCluster.ratio DECIMAL(6,5) NOT NULL';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = 'inpose' AND TABLE_NAME = 'userFeedCluster'
          AND INDEX_NAME = 'userFeedCluster_user_model_rank_IDX'
        GROUP BY INDEX_NAME
        HAVING GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) = 'userId,userFeedAiModelId,clusterRank') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Expected existing userFeedCluster_user_model_rank_IDX index';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'inpose' AND (TABLE_NAME, COLUMN_NAME) IN (
            ('userFeedAiModel', 'feedAiModelId'),
            ('feedCluster', 'generationId'), ('feedCluster', 'ownerUserId'),
            ('feedCluster', 'feedCreatedAt'), ('feedCluster', 'assetRevision'),
            ('userFeedCluster', 'generationId'), ('userFeedCluster', 'clusterId'))) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Extension columns already exist; stop and inspect partial or completed migration';
    END IF;

    -- 1. 신규 핵심 테이블. 기존 모델 ID는 signed INT로 참조한다.
    CREATE TABLE `recGeneration` (
        `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `surface` ENUM('feed_discovery', 'profile_discovery') NOT NULL,
        `feedAiModelId` INT NOT NULL,
        `userFeedAiModelId` INT NOT NULL,
        `bundleId` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `clusterVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `clusterK` INT UNSIGNED NOT NULL,
        `featureSnapshotId` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `servingPolicyVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `inputManifest` JSON NOT NULL COMMENT 'Sources, completeThrough, expected users and artifact hashes',
        `validationManifestUri` VARCHAR(2048) NULL,
        `validationManifestHash` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
        `validationResult` JSON NULL,
        `status` ENUM('building', 'ready', 'published', 'failed', 'retired') NOT NULL DEFAULT 'building',
        `createdAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
        `publishedAt` DATETIME(6) NULL,
        `inputFreshUntil` DATETIME(6) NULL,
        `serveUntil` DATETIME(6) NULL,
        PRIMARY KEY (`generationId`),
        UNIQUE KEY `uq_recGeneration_surface` (`generationId`, `surface`),
        KEY `ix_recGeneration_state` (`surface`, `status`, `createdAt`),
        KEY `ix_recGeneration_retention` (`serveUntil`),
        CONSTRAINT `fk_recGeneration_feedModel` FOREIGN KEY (`feedAiModelId`) REFERENCES `feedAiModel` (`feedAiModelId`),
        CONSTRAINT `fk_recGeneration_userModel` FOREIGN KEY (`userFeedAiModelId`) REFERENCES `userFeedAiModel` (`userFeedAiModelId`),
        CONSTRAINT `ck_recGeneration_k` CHECK (`clusterK` > 0),
        CONSTRAINT `ck_recGeneration_input` CHECK (JSON_TYPE(`inputManifest`) = 'OBJECT'),
        CONSTRAINT `ck_recGeneration_manifest` CHECK (
            `status` IN ('building', 'failed') OR
            (`validationManifestUri` IS NOT NULL AND `validationManifestHash` IS NOT NULL
             AND `inputFreshUntil` IS NOT NULL)
        ),
        CONSTRAINT `ck_recGeneration_times` CHECK (
            (`status` IN ('building', 'ready', 'failed') AND `publishedAt` IS NULL AND `serveUntil` IS NULL)
            OR
            (`status` IN ('published', 'retired') AND `publishedAt` IS NOT NULL
             AND `inputFreshUntil` IS NOT NULL AND `serveUntil` IS NOT NULL
             AND `createdAt` <= `publishedAt` AND `publishedAt` < `serveUntil`
             AND `serveUntil` <= `inputFreshUntil`
             AND `serveUntil` <= DATE_ADD(`publishedAt`, INTERVAL 24 HOUR))
        )
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    CREATE TABLE `userPortfolioCluster` (
        `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `userId` INT NOT NULL,
        `clusterId` INT UNSIGNED NOT NULL COMMENT 'Cluster coordinate, not feedClusterId',
        `weight` DOUBLE NOT NULL COMMENT 'Full nonzero portfolio distribution h',
        `rank` INT UNSIGNED NOT NULL,
        `createdAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
        PRIMARY KEY (`generationId`, `userId`, `clusterId`),
        UNIQUE KEY `uq_userPortfolioCluster_rank` (`generationId`, `userId`, `rank`),
        KEY `ix_userPortfolioCluster_candidates` (`generationId`, `clusterId`, `weight` DESC, `userId`),
        CONSTRAINT `fk_userPortfolioCluster_generation` FOREIGN KEY (`generationId`)
            REFERENCES `recGeneration` (`generationId`),
        CONSTRAINT `ck_userPortfolioCluster_weight` CHECK (`weight` > 0 AND `weight` <= 1),
        CONSTRAINT `ck_userPortfolioCluster_rank` CHECK (`rank` > 0),
        CONSTRAINT `ck_userPortfolioCluster_user` CHECK (`userId` > 0)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    CREATE TABLE `recHead` (
        `surface` ENUM('feed_discovery', 'profile_discovery') NOT NULL,
        `experimentKey` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'default',
        `experimentArm` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'control',
        `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `revision` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Application CAS token',
        `updatedAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
        PRIMARY KEY (`surface`, `experimentKey`, `experimentArm`),
        KEY `ix_recHead_generation_surface` (`generationId`, `surface`),
        CONSTRAINT `fk_recHead_generation_surface` FOREIGN KEY (`generationId`, `surface`)
            REFERENCES `recGeneration` (`generationId`, `surface`),
        CONSTRAINT `ck_recHead_revision` CHECK (`revision` > 0),
        CONSTRAINT `ck_recHead_experiment` CHECK (
            CHAR_LENGTH(`experimentKey`) > 0 AND CHAR_LENGTH(`experimentArm`) > 0
            AND (`experimentKey` <> 'default' OR `experimentArm` = 'control')
        )
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    CREATE TABLE `recList` (
        `listId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `viewerId` INT NOT NULL,
        `surface` ENUM('feed_discovery', 'profile_discovery') NOT NULL,
        `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL COMMENT 'NULL for fallback-only lists',
        `servingPolicyVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `selectionContext` JSON NOT NULL COMMENT 'Candidate budgets, filters and selection reasons',
        `items` JSON NOT NULL COMMENT 'Ordered [{targetType,targetId,rank,source,scoreMode,representativeFeedId,...}]',
        `experimentId` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
        `assignmentVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
        `experimentArm` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
        `fallbackPolicyVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
        `fallbackReason` VARCHAR(128) NULL,
        `filterFingerprint` CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        `createdAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
        `expiresAt` DATETIME(6) NOT NULL,
        PRIMARY KEY (`listId`),
        KEY `ix_recList_viewer` (`viewerId`, `surface`, `createdAt` DESC),
        KEY `ix_recList_expiry` (`expiresAt`),
        KEY `ix_recList_generation_surface` (`generationId`, `surface`),
        CONSTRAINT `fk_recList_generation_surface` FOREIGN KEY (`generationId`, `surface`)
            REFERENCES `recGeneration` (`generationId`, `surface`),
        CONSTRAINT `ck_recList_viewer` CHECK (`viewerId` > 0),
        CONSTRAINT `ck_recList_context` CHECK (JSON_TYPE(`selectionContext`) = 'OBJECT'),
        CONSTRAINT `ck_recList_items` CHECK (JSON_TYPE(`items`) = 'ARRAY' AND JSON_LENGTH(`items`) <= 500),
        CONSTRAINT `ck_recList_expiry` CHECK (
            `createdAt` < `expiresAt` AND `expiresAt` <= DATE_ADD(`createdAt`, INTERVAL 30 MINUTE)
        ),
        CONSTRAINT `ck_recList_assignment` CHECK (
            (`experimentId` IS NULL AND `assignmentVersion` IS NULL AND `experimentArm` IS NULL)
            OR (`experimentId` IS NOT NULL AND `assignmentVersion` IS NOT NULL AND `experimentArm` IS NOT NULL)
        ),
        CONSTRAINT `ck_recList_fallback` CHECK (
            `generationId` IS NOT NULL OR (`fallbackPolicyVersion` IS NOT NULL AND `fallbackReason` IS NOT NULL)
        )
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

    -- 2. 기존 순위/비중 컬럼을 재사용한다. generationId=NULL인 기존 행은 제약에서 제외한다.
    ALTER TABLE `userFeedAiModel`
        ADD COLUMN `feedAiModelId` INT NULL COMMENT 'Verified cluster-model relationship; legacy rows remain NULL',
        ADD KEY `ix_userFeedAiModel_feedModel` (`feedAiModelId`),
        ADD CONSTRAINT `fk_userFeedAiModel_feedModel` FOREIGN KEY (`feedAiModelId`)
            REFERENCES `feedAiModel` (`feedAiModelId`);

    ALTER TABLE `feedCluster`
        ADD COLUMN `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
        ADD COLUMN `ownerUserId` INT NULL,
        ADD COLUMN `feedCreatedAt` DATETIME(6) NULL COMMENT 'Source feed posting time, not mapping insertion time',
        ADD COLUMN `assetRevision` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
        ADD UNIQUE KEY `uq_feedCluster_generation_feed` (`generationId`, `feedId`),
        ADD KEY `ix_feedCluster_candidates` (`generationId`, `clusterId`, `feedCreatedAt` DESC, `feedId` DESC),
        ADD KEY `ix_feedCluster_owner` (`generationId`, `ownerUserId`, `clusterId`, `feedCreatedAt` DESC, `feedId` DESC),
        ADD CONSTRAINT `fk_feedCluster_generation` FOREIGN KEY (`generationId`)
            REFERENCES `recGeneration` (`generationId`),
        ADD CONSTRAINT `ck_feedCluster_generation_fields` CHECK (
            `generationId` IS NULL OR
            (`ownerUserId` IS NOT NULL AND `ownerUserId` > 0 AND `feedCreatedAt` IS NOT NULL
             AND `assetRevision` IS NOT NULL AND CHAR_LENGTH(`assetRevision`) > 0 AND `clusterId` >= 0)
        );

    ALTER TABLE `userFeedCluster`
        ADD COLUMN `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
        ADD COLUMN `clusterId` INT NULL COMMENT 'Cluster coordinate, not feedCluster mapping PK',
        MODIFY COLUMN `feedClusterId` INT NULL,
        MODIFY COLUMN `ratio` DECIMAL(18,15) NOT NULL DEFAULT 0 COMMENT 'Full preference p weight; logical weight',
        ADD UNIQUE KEY `uq_userFeedCluster_generation_cluster` (`generationId`, `userId`, `clusterId`),
        ADD UNIQUE KEY `uq_userFeedCluster_generation_rank` (`generationId`, `userId`, `clusterRank`),
        ADD CONSTRAINT `fk_userFeedCluster_generation` FOREIGN KEY (`generationId`)
            REFERENCES `recGeneration` (`generationId`),
        ADD CONSTRAINT `ck_userFeedCluster_generation_fields` CHECK (
            `generationId` IS NULL OR
            (`clusterId` IS NOT NULL AND `clusterId` >= 0 AND `ratio` > 0 AND `ratio` <= 1
             AND `clusterRank` > 0 AND `feedClusterId` IS NULL)
        );

    -- 3. 기존 Python 업로더 동작에 필요한 권한. 이미 적용한 GRANT와 중복되어도 유효하다.
    -- feed 업로더와 기존 모델 관리용 CRUD를 명시적으로 부여한다. 기존 권한 회수는 없다.
    GRANT SELECT, INSERT, UPDATE, DELETE ON `inpose`.`feedAiModel` TO 'aiWriter'@'%';
    GRANT SELECT, INSERT, UPDATE, DELETE ON `inpose`.`feedCluster` TO 'aiWriter'@'%';
    GRANT SELECT, INSERT ON `inpose`.`userFeedAiModel` TO 'aiWriter'@'%';
    GRANT SELECT, INSERT, DELETE ON `inpose`.`userFeedCluster` TO 'aiWriter'@'%';

    -- 신규 배치 저장 권한. recList는 기존 백엔드의 역할이므로 aiWriter에 부여하지 않는다.
    GRANT SELECT, INSERT ON `inpose`.`userPortfolioCluster` TO 'aiWriter'@'%';
    GRANT SELECT, INSERT,
        UPDATE (`status`, `validationManifestUri`, `validationManifestHash`,
                `validationResult`, `publishedAt`, `inputFreshUntil`, `serveUntil`)
        ON `inpose`.`recGeneration` TO 'aiWriter'@'%';
    GRANT SELECT, INSERT, UPDATE (`generationId`, `revision`, `updatedAt`)
        ON `inpose`.`recHead` TO 'aiWriter'@'%';

    -- 원천 user/feed/log/message 등의 읽기 권한은 기존 계정을 사용하거나 별도 검토한다.
    -- 새 모델 연결(feedAiModelId)은 새 userFeedAiModel INSERT 시 명시할 수 있다.
    -- 기존 모델 행의 연결을 추측해서 UPDATE하거나 isActive를 변경하지 않는다.
    -- aiWriter에 CREATE/ALTER/DROP/GRANT OPTION을 부여하지 않는다.
    SET SESSION lock_wait_timeout = previous_lock_wait;
    SELECT 'Schema and grants prepared; generation cutover NOT performed' AS result;
END$$
DELIMITER ;

CALL `_setup_recommendation_20261110`();
DROP PROCEDURE `_setup_recommendation_20261110`;

-- 적용 결과는 메타데이터와 권한으로만 확인한다. 업무 행을 조회하지 않는다.
SHOW GRANTS FOR 'aiWriter'@'%';
SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = 'inpose'
  AND ((TABLE_NAME = 'userFeedAiModel' AND COLUMN_NAME = 'feedAiModelId')
    OR (TABLE_NAME = 'feedCluster' AND COLUMN_NAME IN ('generationId','ownerUserId','feedCreatedAt','assetRevision'))
    OR (TABLE_NAME = 'userFeedCluster' AND COLUMN_NAME IN ('generationId','clusterId','feedClusterId','clusterRank','ratio')))
ORDER BY TABLE_NAME, ORDINAL_POSITION;

-- 새 writer/backend 구현 시 추가로 검증할 조건:
-- 모델 관계, clusterId < K, 전체 p/h의 합 1 +/- 1e-6, 검증 manifest, 만료,
-- 발행 후 불변성, recHead revision CAS, recList.expiresAt <= generation.serveUntil,
-- 현재 자격/차단/이미지 revision/대표 피드 소유권. 이 SQL만으로 구현되지 않는다.

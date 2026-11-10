-- Inpose 추천 테이블·권한 변경 기록 (MySQL 8.4, 2026-11-10)
-- 기록·전달용 SQL. 자동 실행/재실행용 마이그레이션 스크립트가 아니다.
-- 기존 네 테이블과 aiWriter@% 계정을 전제로 하며 계정 생성은 포함하지 않는다.
-- 외래 키 없음. 기존 행은 보존하며 새 generation 데이터 적재는 포함하지 않는다.

USE `inpose`;

-- 1. 신규 핵심 테이블. 기존 모델 ID는 signed INT로 참조한다.
CREATE TABLE `recommendAiGeneration` (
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
    UNIQUE KEY `uq_recommendAiGeneration_surface` (`generationId`, `surface`),
    KEY `ix_recommendAiGeneration_state` (`surface`, `status`, `createdAt`),
    KEY `ix_recommendAiGeneration_retention` (`serveUntil`),
    KEY `ix_recommendAiGeneration_feedModel` (`feedAiModelId`),
    KEY `ix_recommendAiGeneration_userModel` (`userFeedAiModelId`),
    CONSTRAINT `ck_recommendAiGeneration_k` CHECK (`clusterK` > 0),
    CONSTRAINT `ck_recommendAiGeneration_input` CHECK (JSON_TYPE(`inputManifest`) = 'OBJECT'),
    CONSTRAINT `ck_recommendAiGeneration_manifest` CHECK (
        `status` IN ('building', 'failed') OR
        (`validationManifestUri` IS NOT NULL AND `validationManifestHash` IS NOT NULL
         AND `inputFreshUntil` IS NOT NULL)
    ),
    CONSTRAINT `ck_recommendAiGeneration_times` CHECK (
        (`status` IN ('building', 'ready', 'failed') AND `publishedAt` IS NULL AND `serveUntil` IS NULL)
        OR
        (`status` IN ('published', 'retired') AND `publishedAt` IS NOT NULL
         AND `inputFreshUntil` IS NOT NULL AND `serveUntil` IS NOT NULL
         AND `createdAt` <= `publishedAt` AND `publishedAt` < `serveUntil`
         AND `serveUntil` <= `inputFreshUntil`
         AND `serveUntil` <= DATE_ADD(`publishedAt`, INTERVAL 24 HOUR))
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `userProfileCluster` (
    `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `userId` INT NOT NULL,
    `clusterId` INT UNSIGNED NOT NULL COMMENT 'Cluster coordinate, not feedClusterId',
    `weight` DOUBLE NOT NULL COMMENT 'Full nonzero portfolio distribution h',
    `rank` INT UNSIGNED NOT NULL,
    `createdAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`generationId`, `userId`, `clusterId`),
    UNIQUE KEY `uq_userProfileCluster_rank` (`generationId`, `userId`, `rank`),
    KEY `ix_userProfileCluster_candidates` (`generationId`, `clusterId`, `weight` DESC, `userId`),
    CONSTRAINT `ck_userProfileCluster_weight` CHECK (`weight` > 0 AND `weight` <= 1),
    CONSTRAINT `ck_userProfileCluster_rank` CHECK (`rank` > 0),
    CONSTRAINT `ck_userProfileCluster_user` CHECK (`userId` > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `recommendAiHead` (
    `surface` ENUM('feed_discovery', 'profile_discovery') NOT NULL,
    `experimentKey` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'default',
    `experimentArm` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'control',
    `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `revision` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Application CAS token',
    `updatedAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`surface`, `experimentKey`, `experimentArm`),
    KEY `ix_recommendAiHead_generation_surface` (`generationId`, `surface`),
    CONSTRAINT `ck_recommendAiHead_revision` CHECK (`revision` > 0),
    CONSTRAINT `ck_recommendAiHead_experiment` CHECK (
        CHAR_LENGTH(`experimentKey`) > 0 AND CHAR_LENGTH(`experimentArm`) > 0
        AND (`experimentKey` <> 'default' OR `experimentArm` = 'control')
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `userRecommendList` (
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
    KEY `ix_userRecommendList_viewer` (`viewerId`, `surface`, `createdAt` DESC),
    KEY `ix_userRecommendList_expiry` (`expiresAt`),
    KEY `ix_userRecommendList_generation_surface` (`generationId`, `surface`),
    CONSTRAINT `ck_userRecommendList_viewer` CHECK (`viewerId` > 0),
    CONSTRAINT `ck_userRecommendList_context` CHECK (JSON_TYPE(`selectionContext`) = 'OBJECT'),
    CONSTRAINT `ck_userRecommendList_items` CHECK (JSON_TYPE(`items`) = 'ARRAY' AND JSON_LENGTH(`items`) <= 500),
    CONSTRAINT `ck_userRecommendList_expiry` CHECK (
        `createdAt` < `expiresAt` AND `expiresAt` <= DATE_ADD(`createdAt`, INTERVAL 30 MINUTE)
    ),
    CONSTRAINT `ck_userRecommendList_assignment` CHECK (
        (`experimentId` IS NULL AND `assignmentVersion` IS NULL AND `experimentArm` IS NULL)
        OR (`experimentId` IS NOT NULL AND `assignmentVersion` IS NOT NULL AND `experimentArm` IS NOT NULL)
    ),
    CONSTRAINT `ck_userRecommendList_fallback` CHECK (
        `generationId` IS NOT NULL OR (`fallbackPolicyVersion` IS NOT NULL AND `fallbackReason` IS NOT NULL)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 2. 기존 순위/비중 컬럼을 재사용한다. generationId=NULL인 기존 행은 제약에서 제외한다.
ALTER TABLE `userFeedAiModel`
    ADD COLUMN `feedAiModelId` INT NULL COMMENT 'Verified cluster-model relationship; legacy rows remain NULL',
    ADD KEY `ix_userFeedAiModel_feedModel` (`feedAiModelId`);

ALTER TABLE `feedCluster`
    ADD COLUMN `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN `ownerUserId` INT NULL,
    ADD COLUMN `feedCreatedAt` DATETIME(6) NULL COMMENT 'Source feed posting time, not mapping insertion time',
    ADD COLUMN `assetRevision` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD UNIQUE KEY `uq_feedCluster_generation_feed` (`generationId`, `feedId`),
    ADD KEY `ix_feedCluster_candidates` (`generationId`, `clusterId`, `feedCreatedAt` DESC, `feedId` DESC),
    ADD KEY `ix_feedCluster_owner` (`generationId`, `ownerUserId`, `clusterId`, `feedCreatedAt` DESC, `feedId` DESC),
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

-- 신규 배치 저장 권한. userRecommendList는 기존 백엔드의 역할이므로 aiWriter에 부여하지 않는다.
GRANT SELECT, INSERT ON `inpose`.`userProfileCluster` TO 'aiWriter'@'%';
GRANT SELECT, INSERT,
    UPDATE (`status`, `validationManifestUri`, `validationManifestHash`,
            `validationResult`, `publishedAt`, `inputFreshUntil`, `serveUntil`)
    ON `inpose`.`recommendAiGeneration` TO 'aiWriter'@'%';
GRANT SELECT, INSERT, UPDATE (`generationId`, `revision`, `updatedAt`)
    ON `inpose`.`recommendAiHead` TO 'aiWriter'@'%';

-- 원천 user/feed/log/message 등의 읽기 권한은 기존 계정을 사용하거나 별도 검토한다.
-- 새 모델 연결(feedAiModelId)은 새 userFeedAiModel INSERT 시 명시할 수 있다.
-- 기존 모델 행의 연결을 추측해서 UPDATE하거나 isActive를 변경하지 않는다.
-- aiWriter에 CREATE/ALTER/DROP/GRANT OPTION을 부여하지 않는다.

-- Inpose recommendation: NEW tables only. MySQL 8.0.16+, InnoDB.
-- Reviewed proposal, not executed against any database.
-- Select the inpose schema before executing. No DROP, ALTER or data writes.
-- Existing feedAiModel / feedCluster / userFeedAiModel / userFeedCluster are NOT created here.
-- Timestamps are UTC, supplied by the application (use SET time_zone = '+00:00').
-- 2026-11-10 metadata verified: inpose, MySQL 8.4.9, existing business/model IDs are signed INT.
-- Model FKs are included; live user/feed ownership and eligibility remain application checks.
-- No IF NOT EXISTS: an existing incompatible table must fail visibly.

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

-- Writer/application requirements (not enforced by these per-row CHECK constraints):
-- * Verify model relationships, matching clusterVersion/K and clusterId < K.
-- * Every ready user's complete p/h sums to 1 within 1e-6; missing = 0 rows + manifest reason.
-- * Rows are immutable after publication; only validated, unexpired generations may enter recHead.
-- * Transactional CAS of head revision; no stale-job overwrite. No CAS implementation in this SQL.
-- * recList.expiresAt <= referenced generation.serveUntil; validate typed targets and unique ranks.
-- * Recheck live eligibility/block/revision on read, including representative feed ownership.
-- * Retain generations/lists while delivery, cursors, investigations or rollback depend on them.

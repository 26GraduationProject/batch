-- PROPOSAL ONLY; NOT EXECUTED. Based on 2026-11-10 read-only SHOW CREATE TABLE.
-- Database: inpose, MySQL 8.4.9. Run after 001 in the selected inpose schema.
-- Existing readers/writers must first be checked for compatibility with multiple generations.
-- DDL may acquire locks / rebuild indexes and is not transactional rollback.
-- No UPDATE/backfill of old data and no guessed model-ID mapping.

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

-- All existing rows keep generationId=NULL and their existing PK/ratio/clusterRank.
-- New writer uses ratio AS logical weight, clusterRank AS logical rank, feedClusterId=NULL.
-- Do not fill clusterId with feedClusterId or infer missing weights/model relationships.
-- Writer must verify generation model IDs, clusterId<K, sum(ratio)=1±1e-6, and complete manifests.
-- A modelId-only legacy reader may mix old/new rows; isolate it before inserting new generations.

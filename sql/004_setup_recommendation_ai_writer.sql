-- Inpose 추천 테이블·권한 변경 기록 (MySQL 8.4, 2026-11-11)
-- 기록·전달용 SQL. 자동 실행/재실행용 마이그레이션 스크립트가 아니다.
-- 기존 네 테이블과 aiWriter@% 계정을 전제로 하며 계정 생성은 포함하지 않는다.
-- 외래 키 없음. 신규 핵심 테이블은 generation/head 두 개이며 데이터 적재·삭제는 포함하지 않는다.
-- 적용 전 필수: 기존 consumer/writer 전환 및 feedCluster의 (feedAiModelId, feedId) 중복 확인.
-- 아래 UNIQUE는 기존 중복이 있으면 실패한다. 자동 정리·기존 행 변환은 수행하지 않는다.
-- 이전 4-table 변경안이 적용된 DB를 전환하는 SQL이 아니다. 실제 상태에 맞춘 별도 전환 필요.

USE `inpose`;

-- 1. 신규 핵심 테이블. 기존 모델 ID는 signed INT로 참조한다.
CREATE TABLE `recommendAiGeneration` (
    `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `feedAiModelId` INT NOT NULL,
    `userFeedAiModelId` INT NOT NULL,
    `bundleId` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `clusterVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `clusterK` INT UNSIGNED NOT NULL,
    `featureSnapshotId` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `storedM` INT UNSIGNED NOT NULL COMMENT 'Maximum stored preference coordinates per user',
    `preferenceFormatVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
        COMMENT 'top-m-renormalized-v1; full p and retained mass live in artifacts',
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
    KEY `ix_recommendAiGeneration_state` (`status`, `createdAt`),
    KEY `ix_recommendAiGeneration_retention` (`serveUntil`),
    KEY `ix_recommendAiGeneration_feedModel` (`feedAiModelId`),
    KEY `ix_recommendAiGeneration_userModel` (`userFeedAiModelId`),
    CONSTRAINT `ck_recommendAiGeneration_k` CHECK (`clusterK` > 0),
    CONSTRAINT `ck_recommendAiGeneration_format` CHECK (
        `storedM` > 0 AND `storedM` <= `clusterK` AND CHAR_LENGTH(`preferenceFormatVersion`) > 0
    ),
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

CREATE TABLE `recommendAiHead` (
    `surface` ENUM('feed_discovery', 'profile_discovery') NOT NULL,
    `experimentKey` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'default',
    `experimentArm` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'control',
    `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `servingPolicyVersion` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    `revision` BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Application CAS token',
    `updatedAt` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (`surface`, `experimentKey`, `experimentArm`),
    KEY `ix_recommendAiHead_generation` (`generationId`),
    CONSTRAINT `ck_recommendAiHead_revision` CHECK (`revision` > 0),
    CONSTRAINT `ck_recommendAiHead_policy` CHECK (CHAR_LENGTH(`servingPolicyVersion`) > 0),
    CONSTRAINT `ck_recommendAiHead_experiment` CHECK (
        CHAR_LENGTH(`experimentKey`) > 0 AND CHAR_LENGTH(`experimentArm`) > 0
        AND (`experimentKey` <> 'default' OR `experimentArm` = 'control')
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 2. 기존 순위/비중 컬럼을 재사용한다. generationId=NULL인 기존 행은 제약에서 제외한다.
ALTER TABLE `userFeedAiModel`
    ADD COLUMN `feedAiModelId` INT NULL COMMENT 'Verified cluster-model relationship; legacy rows remain NULL',
    ADD KEY `ix_userFeedAiModel_feedModel` (`feedAiModelId`);

-- 모델별 현재 매핑. 관심 generation 갱신 때 피드 행을 복제하지 않는다.
-- 구 행은 새 두 필드가 NULL로 남고 새 reader는 준비되지 않은 행을 제외한다.
ALTER TABLE `feedCluster`
    ADD COLUMN `feedCreatedAt` DATETIME(6) NULL COMMENT 'Source feed posting time, not mapping insertion time',
    ADD COLUMN `assetRevision` VARCHAR(128) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD UNIQUE KEY `uq_feedCluster_model_feed` (`feedAiModelId`, `feedId`),
    ADD KEY `ix_feedCluster_candidates` (`feedAiModelId`, `clusterId`, `feedCreatedAt` DESC, `feedId` DESC),
    ADD CONSTRAINT `ck_feedCluster_mapping_fields` CHECK (
        (`feedCreatedAt` IS NULL AND `assetRevision` IS NULL) OR
        (`feedCreatedAt` IS NOT NULL AND `assetRevision` IS NOT NULL
         AND CHAR_LENGTH(`assetRevision`) > 0 AND `clusterId` >= 0)
    );

ALTER TABLE `userFeedCluster`
    ADD COLUMN `generationId` VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN `clusterId` INT NULL COMMENT 'Cluster coordinate, not feedCluster mapping PK',
    MODIFY COLUMN `feedClusterId` INT NULL,
    MODIFY COLUMN `ratio` DECIMAL(18,15) NOT NULL DEFAULT 0 COMMENT 'Top-M renormalized preference weight; full p retained in artifact',
    ADD UNIQUE KEY `uq_userFeedCluster_generation_cluster` (`generationId`, `userId`, `clusterId`),
    ADD UNIQUE KEY `uq_userFeedCluster_generation_rank` (`generationId`, `userId`, `clusterRank`),
    ADD CONSTRAINT `ck_userFeedCluster_generation_fields` CHECK (
        `generationId` IS NULL OR
        (`clusterId` IS NOT NULL AND `clusterId` >= 0 AND `ratio` > 0 AND `ratio` <= 1
         AND `clusterRank` > 0 AND `feedClusterId` IS NULL)
    );

-- 3. 기존 계정 권한 기록. 권한 부여가 구 업로더의 새 구조 호환성을 보장하지 않는다.
-- feed 업로더와 기존 모델 관리용 CRUD를 명시적으로 부여한다. 기존 권한 회수는 없다.
GRANT SELECT, INSERT, UPDATE, DELETE ON `inpose`.`feedAiModel` TO 'aiWriter'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON `inpose`.`feedCluster` TO 'aiWriter'@'%';
GRANT SELECT, INSERT ON `inpose`.`userFeedAiModel` TO 'aiWriter'@'%';
GRANT SELECT, INSERT, DELETE ON `inpose`.`userFeedCluster` TO 'aiWriter'@'%';

-- 신규 관심 데이터 발행 권한. 목록·포트폴리오·계측 테이블은 이번 SQL에서 생성하지 않는다.
GRANT SELECT, INSERT,
    UPDATE (`status`, `validationManifestUri`, `validationManifestHash`,
            `validationResult`, `publishedAt`, `inputFreshUntil`, `serveUntil`)
    ON `inpose`.`recommendAiGeneration` TO 'aiWriter'@'%';
GRANT SELECT, INSERT, UPDATE (`generationId`, `servingPolicyVersion`, `revision`, `updatedAt`)
    ON `inpose`.`recommendAiHead` TO 'aiWriter'@'%';

-- 원천 user/feed/log/message 등의 읽기 권한은 기존 계정을 사용하거나 별도 검토한다.
-- 새 모델 연결(feedAiModelId)은 새 userFeedAiModel INSERT 시 명시할 수 있다.
-- 기존 모델 행의 연결을 추측해서 UPDATE하거나 isActive를 변경하지 않는다.
-- aiWriter에 CREATE/ALTER/DROP/GRANT OPTION을 부여하지 않는다.
-- 구 모델별 DELETE/replace 경로는 전환·격리 전 새 데이터에 사용하지 않는다.
-- 분포 불변성, 모델 참조·좌표 범위·합계, head CAS 및 이미지 revision 경쟁은 writer/backend 책임이다.

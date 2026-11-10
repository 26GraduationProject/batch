-- aiWriter: recommendation batch role, MySQL 8.x. NOT executed.
-- Database inpose was verified via metadata. Replace YOUR_HOST before running as a DBA.
-- YOUR_HOST must match the existing account exactly; do not invent a '%' account.
-- DBA lookup (read-only): SELECT User, Host FROM mysql.user WHERE User = 'aiWriter';
-- This script creates no user and sets no password.
-- Run after 001_create_recommendation_core.sql, and after validating the existing tables.

-- Existing model identities are owned/registered separately; batch only reads them.
GRANT SELECT ON `inpose`.`feedAiModel`
    TO 'aiWriter'@'YOUR_HOST';
GRANT SELECT ON `inpose`.`userFeedAiModel`
    TO 'aiWriter'@'YOUR_HOST';

-- Append immutable mappings/distributions to an unpublished generation.
-- No UPDATE/DELETE/REPLACE permission on published data.
GRANT SELECT, INSERT ON `inpose`.`feedCluster`
    TO 'aiWriter'@'YOUR_HOST';
GRANT SELECT, INSERT ON `inpose`.`userFeedCluster`
    TO 'aiWriter'@'YOUR_HOST';
GRANT SELECT, INSERT ON `inpose`.`userPortfolioCluster`
    TO 'aiWriter'@'YOUR_HOST';

-- Create generations and change only lifecycle/validation columns.
GRANT SELECT, INSERT,
    UPDATE (`status`, `validationManifestUri`, `validationManifestHash`,
            `validationResult`, `publishedAt`, `inputFreshUntil`, `serveUntil`)
    ON `inpose`.`recGeneration`
    TO 'aiWriter'@'YOUR_HOST';

-- Publish with application-level revision CAS inside a transaction.
GRANT SELECT, INSERT, UPDATE (`generationId`, `revision`, `updatedAt`)
    ON `inpose`.`recHead`
    TO 'aiWriter'@'YOUR_HOST';

-- Intentionally omitted:
-- * recList: first-request selection/page persistence belongs to the existing backend.
-- * Source tables (user/feed/log/message etc.): grant only reviewed columns/ranges separately.
-- * DELETE: retention cleanup is a separate operator/job, not the append-only batch writer.
-- * CREATE/ALTER/DROP, GRANT OPTION, global privileges: no schema/admin privileges for the batch.
-- * Existing grants are not revoked. Audit effective permissions if aiWriter already exists.
-- A GRANT cannot enforce "only building generations" or immutable published rows by itself;
-- the writer must check generation state transactionally before inserting.
SHOW GRANTS FOR 'aiWriter'@'YOUR_HOST';

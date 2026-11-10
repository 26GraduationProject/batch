-- Synthetic legacy schema/data for the isolated MySQL integration check only.
-- No production rows, credentials, or remote connections are used.
CREATE DATABASE `inpose` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'aiWriter'@'%';
USE `inpose`;
CREATE TABLE `feedAiModel` (
    `feedAiModelId` INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    `isActive` ENUM('true','false') NOT NULL DEFAULT 'false',
    `createdAt` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `title` VARCHAR(255) NOT NULL,
    `content` VARCHAR(3000) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE `userFeedAiModel` (
    `userFeedAiModelId` INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    `isActive` ENUM('true','false') NOT NULL DEFAULT 'false',
    `createdAt` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `title` VARCHAR(255) NOT NULL,
    `content` VARCHAR(3000) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE `feedCluster` (
    `feedClusterId` INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    `feedId` INT NOT NULL,
    `clusterId` INT NOT NULL,
    `feedAiModelId` INT NOT NULL,
    `createdAt` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY `feedCluster_model_feed_cluster_IDX` (`feedAiModelId`,`feedId`,`clusterId`),
    KEY `feedCluster_model_cluster_feed_IDX` (`feedAiModelId`,`clusterId`,`feedId`)
) ENGINE=InnoDB;
CREATE TABLE `userFeedCluster` (
    `userFeedClusterId` INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    `userId` INT NOT NULL,
    `userFeedAiModelId` INT NOT NULL,
    `feedClusterId` INT NOT NULL,
    `clusterRank` INT NOT NULL DEFAULT 0,
    `ratio` DECIMAL(6,5) NOT NULL DEFAULT 0,
    `createdAt` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY `userFeedCluster_user_model_rank_IDX` (`userId`,`userFeedAiModelId`,`clusterRank`)
) ENGINE=InnoDB;
INSERT INTO `feedAiModel` (`title`,`content`) VALUES ('fixture','fixture');
INSERT INTO `userFeedAiModel` (`title`,`content`) VALUES ('fixture','fixture');
-- Old paths permit duplicate coordinates, unassigned feeds, and zero rank/ratio.
INSERT INTO `feedCluster` (`feedId`,`clusterId`,`feedAiModelId`) VALUES (101,-999,1),(101,-999,1);
INSERT INTO `userFeedCluster` (`userId`,`userFeedAiModelId`,`feedClusterId`,`clusterRank`,`ratio`)
VALUES (11,1,7,1,0.33333),(11,1,7,1,0.33333),(12,1,0,0,0);

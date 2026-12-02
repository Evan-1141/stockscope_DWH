-- =====================================================================
-- StockScope Database Initialization DDL
-- Database: stockscope (MySQL via Laragon)
-- Character Set: utf8mb4 COLLATE utf8mb4_unicode_ci
-- Safe to execute repeatedly (idempotent)
-- =====================================================================

CREATE DATABASE IF NOT EXISTS `stockscope`
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE `stockscope`;

-- 1. Capture Sessions: High-level orchestration sessions
CREATE TABLE IF NOT EXISTS `capture_sessions` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `started_at` DATETIME NOT NULL,
    `finished_at` DATETIME NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'running',
    `error_message` TEXT NULL,
    INDEX `ix_capture_sessions_status` (`status`),
    INDEX `ix_capture_sessions_started_at` (`started_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Capture Jobs: Individual capture task for an emiten & data type
CREATE TABLE IF NOT EXISTS `capture_jobs` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `session_id` INT NOT NULL,
    `emiten` VARCHAR(10) NOT NULL,
    `data_type` VARCHAR(20) NOT NULL,
    `captured_at` DATETIME NOT NULL,
    `ocr_processed_at` DATETIME NULL,
    `stored_at` DATETIME NULL,
    `status` VARCHAR(20) NOT NULL DEFAULT 'pending',
    `error_message` TEXT NULL,
    `raw_screenshot_path` VARCHAR(500) NULL,
    `source_method` VARCHAR(20) NULL,
    `source_trade_date` DATE NULL,
    `transaction_mode` VARCHAR(20) NULL,
    `content_hash` VARCHAR(64) NULL,
    INDEX `ix_capture_jobs_emiten` (`emiten`),
    INDEX `ix_capture_jobs_captured_at` (`captured_at`),
    INDEX `ix_capture_jobs_status` (`status`),
    CONSTRAINT `fk_capture_jobs_session`
        FOREIGN KEY (`session_id`) REFERENCES `capture_sessions` (`id`)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Orderbook Snapshots: Bid/Offer queue depth levels
CREATE TABLE IF NOT EXISTS `orderbook_snapshots` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `job_id` INT NOT NULL,
    `emiten` VARCHAR(10) NOT NULL,
    `capture_timestamp` DATETIME NOT NULL,
    `level` INT NOT NULL,
    `bid_price` BIGINT NULL,
    `bid_lot` BIGINT NULL,
    `offer_price` BIGINT NULL,
    `offer_lot` BIGINT NULL,
    `validation_status` VARCHAR(20) NOT NULL DEFAULT 'valid',
    INDEX `ix_orderbook_emiten_ts` (`emiten`, `capture_timestamp`),
    INDEX `ix_orderbook_job` (`job_id`),
    CONSTRAINT `fk_orderbook_job`
        FOREIGN KEY (`job_id`) REFERENCES `capture_jobs` (`id`)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Broker Summary Snapshots: Buyer/Seller transactions
CREATE TABLE IF NOT EXISTS `broker_summary_snapshots` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `job_id` INT NOT NULL,
    `emiten` VARCHAR(10) NOT NULL,
    `capture_timestamp` DATETIME NOT NULL,
    `broker_code` VARCHAR(10) NULL,
    `side` VARCHAR(10) NULL,
    `broker_order` INT NULL,
    `lot` BIGINT NULL,
    `val` DOUBLE NULL,
    `avg_price` DOUBLE NULL,
    `validation_status` VARCHAR(20) NOT NULL DEFAULT 'valid',
    INDEX `ix_broker_emiten_ts` (`emiten`, `capture_timestamp`),
    INDEX `ix_broker_code` (`broker_code`),
    INDEX `ix_broker_job` (`job_id`),
    CONSTRAINT `fk_broker_job`
        FOREIGN KEY (`job_id`) REFERENCES `capture_jobs` (`id`)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. OCR Audit Logs: Raw text, bounding boxes & confidence tracking
CREATE TABLE IF NOT EXISTS `ocr_audit_logs` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `job_id` INT NOT NULL,
    `field_name` VARCHAR(50) NOT NULL,
    `raw_text` TEXT NULL,
    `normalized_value` VARCHAR(200) NULL,
    `confidence_score` FLOAT NULL,
    `validation_status` VARCHAR(20) NOT NULL DEFAULT 'valid',
    `processed_at` DATETIME NOT NULL,
    INDEX `ix_ocr_audit_job` (`job_id`),
    CONSTRAINT `fk_ocr_audit_job`
        FOREIGN KEY (`job_id`) REFERENCES `capture_jobs` (`id`)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

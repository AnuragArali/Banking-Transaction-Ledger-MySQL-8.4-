-- ============================================================================
-- SQL LEDGER STUDIO - Banking & Transaction Ledger (MySQL 8.4)
-- 01_schema.sql : Database, Normalized Tables (3NF), Keys, and Constraints
-- ============================================================================

CREATE DATABASE IF NOT EXISTS ledger_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE ledger_db;

-- Drop dependent objects cleanly if re-initializing
DROP VIEW IF EXISTS v_transaction_ledger;
DROP VIEW IF EXISTS v_branch_summary;
DROP VIEW IF EXISTS v_account_portfolio;

DROP TABLE IF EXISTS fraud_alerts;
DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS transactions;
DROP TABLE IF EXISTS accounts;
DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS branches;

-- 1. Branches Master Table
CREATE TABLE branches (
    branch_id    INT AUTO_INCREMENT PRIMARY KEY,
    branch_code  VARCHAR(12)  NOT NULL UNIQUE,
    branch_name  VARCHAR(100) NOT NULL,
    city         VARCHAR(60)  NOT NULL,
    ifsc_code    VARCHAR(15)  NOT NULL UNIQUE,
    created_at   TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 2. Customers Master Table
CREATE TABLE customers (
    customer_id  INT AUTO_INCREMENT PRIMARY KEY,
    full_name    VARCHAR(100) NOT NULL,
    email        VARCHAR(120) NOT NULL UNIQUE,
    phone        VARCHAR(20)  NOT NULL UNIQUE,
    city         VARCHAR(60)  NOT NULL,
    kyc_status   ENUM('VERIFIED', 'PENDING', 'REJECTED') NOT NULL DEFAULT 'PENDING',
    risk_tier    ENUM('LOW', 'MEDIUM', 'HIGH') NOT NULL DEFAULT 'LOW',
    created_at   TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 3. Accounts Table (1 Customer -> N Accounts, 1 Branch -> N Accounts)
CREATE TABLE accounts (
    account_id    INT AUTO_INCREMENT PRIMARY KEY,
    account_no    VARCHAR(24)    NOT NULL UNIQUE,
    customer_id   INT            NOT NULL,
    branch_id     INT            NOT NULL,
    account_type  ENUM('SAVINGS', 'CHECKING', 'FIXED_DEPOSIT') NOT NULL DEFAULT 'SAVINGS',
    balance       DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    min_balance   DECIMAL(12, 2) NOT NULL DEFAULT 1000.00,
    interest_rate DECIMAL(5, 2)  NOT NULL DEFAULT 4.00,
    acct_status   ENUM('ACTIVE', 'FROZEN', 'CLOSED') NOT NULL DEFAULT 'ACTIVE',
    last_tx_at    TIMESTAMP      NULL DEFAULT NULL,
    opened_at     TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_acct_customer FOREIGN KEY (customer_id)
        REFERENCES customers(customer_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_acct_branch FOREIGN KEY (branch_id)
        REFERENCES branches(branch_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT chk_acct_balance_nonneg CHECK (balance >= 0.00),
    CONSTRAINT chk_acct_min_balance CHECK (min_balance >= 0.00),
    CONSTRAINT chk_acct_interest_rate CHECK (interest_rate >= 0.00 AND interest_rate <= 25.00),
    INDEX idx_acct_customer (customer_id),
    INDEX idx_acct_branch (branch_id),
    INDEX idx_acct_status (acct_status)
) ENGINE=InnoDB;

-- 4. Transactions Ledger Table (Append-only financial events)
CREATE TABLE transactions (
    tx_id                   BIGINT AUTO_INCREMENT PRIMARY KEY,
    tx_ref                  VARCHAR(40)    NOT NULL,
    account_id              INT            NOT NULL,
    counterparty_account_id INT            NULL DEFAULT NULL,
    tx_type                 ENUM('DEPOSIT', 'WITHDRAWAL', 'TRANSFER_IN', 'TRANSFER_OUT', 'INTEREST', 'FEE') NOT NULL,
    amount                  DECIMAL(14, 2) NOT NULL,
    balance_after           DECIMAL(14, 2) NULL DEFAULT NULL,
    description             VARCHAR(255)   NOT NULL DEFAULT '',
    created_at              TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_tx_account FOREIGN KEY (account_id)
        REFERENCES accounts(account_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_tx_counterparty FOREIGN KEY (counterparty_account_id)
        REFERENCES accounts(account_id) ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT chk_tx_amount_positive CHECK (amount > 0.00),
    INDEX idx_tx_account_date (account_id, created_at),
    INDEX idx_tx_ref (tx_ref),
    INDEX idx_tx_type (tx_type)
) ENGINE=InnoDB;

-- 5. Audit Log Table (Written automatically by Triggers)
CREATE TABLE audit_log (
    audit_id       BIGINT AUTO_INCREMENT PRIMARY KEY,
    table_name     VARCHAR(50)  NOT NULL,
    record_id      BIGINT       NOT NULL,
    action_type    ENUM('INSERT', 'UPDATE', 'DELETE') NOT NULL,
    trigger_name   VARCHAR(80)  NOT NULL,
    event_summary  VARCHAR(255) NOT NULL,
    old_value      VARCHAR(255) NULL DEFAULT NULL,
    new_value      VARCHAR(255) NULL DEFAULT NULL,
    created_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_audit_trigger (trigger_name, created_at),
    INDEX idx_audit_table (table_name, record_id)
) ENGINE=InnoDB;

-- 6. Fraud / High-Value Alerts Table (Written automatically by Triggers)
CREATE TABLE fraud_alerts (
    alert_id      BIGINT AUTO_INCREMENT PRIMARY KEY,
    tx_id         BIGINT         NOT NULL,
    account_id    INT            NOT NULL,
    alert_type    VARCHAR(60)    NOT NULL,
    severity      ENUM('MEDIUM', 'HIGH', 'CRITICAL') NOT NULL DEFAULT 'HIGH',
    amount        DECIMAL(14, 2) NOT NULL,
    alert_status  ENUM('OPEN', 'REVIEWED', 'DISMISSED') NOT NULL DEFAULT 'OPEN',
    trigger_name  VARCHAR(80)    NOT NULL DEFAULT 'trg_after_tx_sync_and_audit',
    created_at    TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_alert_tx FOREIGN KEY (tx_id)
        REFERENCES transactions(tx_id) ON DELETE CASCADE,
    CONSTRAINT fk_alert_acct FOREIGN KEY (account_id)
        REFERENCES accounts(account_id) ON DELETE CASCADE,
    INDEX idx_alert_status (alert_status, created_at)
) ENGINE=InnoDB;

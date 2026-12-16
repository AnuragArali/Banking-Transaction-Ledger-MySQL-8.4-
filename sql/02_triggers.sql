-- ============================================================================
-- SQL LEDGER STUDIO - Banking & Transaction Ledger (MySQL 8.4)
-- 02_triggers.sql : 5 Production Triggers (BEFORE/AFTER INSERT, UPDATE, DELETE)
-- ============================================================================

USE ledger_db;

DROP TRIGGER IF EXISTS trg_before_tx_validate;
DROP TRIGGER IF EXISTS trg_after_tx_sync_and_audit;
DROP TRIGGER IF EXISTS trg_before_account_update_guard;
DROP TRIGGER IF EXISTS trg_after_account_status_audit;
DROP TRIGGER IF EXISTS trg_before_customer_delete_guard;

DELIMITER //

-- ----------------------------------------------------------------------------
-- TRIGGER 1: trg_before_tx_validate
-- Timing/Event : BEFORE INSERT ON transactions
-- Where Used   : Fires on every deposit, withdrawal, transfer leg, interest,
--                or direct SQL INSERT into transactions.
-- Purpose      : Enforces positive amounts, active account status, sufficient
--                balance above min_balance, and stamps NEW.balance_after.
-- ----------------------------------------------------------------------------
CREATE TRIGGER trg_before_tx_validate
BEFORE INSERT ON transactions
FOR EACH ROW
BEGIN
    DECLARE v_balance     DECIMAL(14, 2);
    DECLARE v_min_balance DECIMAL(12, 2);
    DECLARE v_status      VARCHAR(20);
    DECLARE v_next_bal    DECIMAL(14, 2);
    DECLARE v_err_msg     VARCHAR(128);

    IF NEW.amount <= 0.00 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Trigger trg_before_tx_validate: transaction amount must be greater than 0.';
    END IF;

    SELECT balance, min_balance, acct_status
      INTO v_balance, v_min_balance, v_status
      FROM accounts
     WHERE account_id = NEW.account_id;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Trigger trg_before_tx_validate: target account does not exist.';
    END IF;

    IF v_status <> 'ACTIVE' THEN
        SET v_err_msg = LEFT(CONCAT('Trigger trg_before_tx_validate: blocked because account is ', v_status, '.'), 128);
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = v_err_msg;
    END IF;

    IF NEW.tx_type IN ('DEPOSIT', 'TRANSFER_IN', 'INTEREST') THEN
        SET v_next_bal = v_balance + NEW.amount;
    ELSE
        SET v_next_bal = v_balance - NEW.amount;
        IF v_next_bal < v_min_balance THEN
            SET v_err_msg = LEFT(
                CONCAT(
                    'Trigger trg_before_tx_validate: insufficient funds (balance ',
                    v_balance, ', min_balance ', v_min_balance, ', debit ', NEW.amount, ').'
                ),
                128
            );
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = v_err_msg;
        END IF;
    END IF;

    SET NEW.balance_after = v_next_bal;
END //

-- ----------------------------------------------------------------------------
-- TRIGGER 2: trg_after_tx_sync_and_audit
-- Timing/Event : AFTER INSERT ON transactions
-- Where Used   : Fires immediately after any valid row is written to transactions.
-- Purpose      : Automatically syncs accounts.balance & last_tx_at, records an
--                immutable audit_log entry, and flags transactions >= 50,000
--                into fraud_alerts.
-- ----------------------------------------------------------------------------
CREATE TRIGGER trg_after_tx_sync_and_audit
AFTER INSERT ON transactions
FOR EACH ROW
BEGIN
    DECLARE v_old_bal DECIMAL(14, 2);
    DECLARE v_sev     VARCHAR(10);

    IF NEW.tx_type IN ('DEPOSIT', 'TRANSFER_IN', 'INTEREST') THEN
        SET v_old_bal = NEW.balance_after - NEW.amount;
    ELSE
        SET v_old_bal = NEW.balance_after + NEW.amount;
    END IF;

    UPDATE accounts
       SET balance    = NEW.balance_after,
           last_tx_at = NOW()
     WHERE account_id = NEW.account_id;

    INSERT INTO audit_log (
        table_name, record_id, action_type, trigger_name,
        event_summary, old_value, new_value
    ) VALUES (
        'transactions',
        NEW.tx_id,
        'INSERT',
        'trg_after_tx_sync_and_audit',
        LEFT(CONCAT(NEW.tx_type, ' of ', NEW.amount, ' on account_id=', NEW.account_id, ' (ref ', NEW.tx_ref, ')'), 255),
        CONCAT('balance=', v_old_bal),
        CONCAT('balance=', NEW.balance_after)
    );

    IF NEW.amount >= 50000.00 THEN
        SET v_sev = IF(NEW.amount >= 100000.00, 'CRITICAL', 'HIGH');
        INSERT INTO fraud_alerts (
            tx_id, account_id, alert_type, severity, amount, trigger_name
        ) VALUES (
            NEW.tx_id,
            NEW.account_id,
            'HIGH_VALUE_TXN',
            v_sev,
            NEW.amount,
            'trg_after_tx_sync_and_audit'
        );
    END IF;
END //

-- ----------------------------------------------------------------------------
-- TRIGGER 3: trg_before_account_update_guard
-- Timing/Event : BEFORE UPDATE ON accounts
-- Where Used   : Fires whenever accounts is updated (status change, freeze,
--                closure, or direct balance update).
-- Purpose      : Prevents closing an account with non-zero balance and prevents
--                reducing an ACTIVE account balance below min_balance.
-- ----------------------------------------------------------------------------
CREATE TRIGGER trg_before_account_update_guard
BEFORE UPDATE ON accounts
FOR EACH ROW
BEGIN
    DECLARE v_err_msg VARCHAR(128);

    IF NEW.acct_status = 'CLOSED' AND NEW.balance <> 0.00 THEN
        SET v_err_msg = LEFT(
            CONCAT('Trigger trg_before_account_update_guard: cannot close account ', OLD.account_no, ' with balance ', NEW.balance, '.'),
            128
        );
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = v_err_msg;
    END IF;

    IF NEW.acct_status = 'ACTIVE' AND NEW.balance < NEW.min_balance AND NEW.balance < OLD.balance THEN
        SET v_err_msg = LEFT(
            CONCAT('Trigger trg_before_account_update_guard: balance ', NEW.balance, ' violates min_balance ', NEW.min_balance, '.'),
            128
        );
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = v_err_msg;
    END IF;
END //

-- ----------------------------------------------------------------------------
-- TRIGGER 4: trg_after_account_status_audit
-- Timing/Event : AFTER UPDATE ON accounts
-- Where Used   : Fires after account status, minimum balance, or interest rate
--                is modified (e.g., Freeze / Unfreeze / Close account).
-- Purpose      : Records status and policy changes in audit_log without
--                duplicating normal transaction balance audits.
-- ----------------------------------------------------------------------------
CREATE TRIGGER trg_after_account_status_audit
AFTER UPDATE ON accounts
FOR EACH ROW
BEGIN
    IF OLD.acct_status <> NEW.acct_status
       OR OLD.min_balance <> NEW.min_balance
       OR OLD.interest_rate <> NEW.interest_rate THEN
        INSERT INTO audit_log (
            table_name, record_id, action_type, trigger_name,
            event_summary, old_value, new_value
        ) VALUES (
            'accounts',
            NEW.account_id,
            'UPDATE',
            'trg_after_account_status_audit',
            LEFT(CONCAT('Account ', NEW.account_no, ' settings/status updated'), 255),
            CONCAT('status=', OLD.acct_status, ', min=', OLD.min_balance, ', rate=', OLD.interest_rate),
            CONCAT('status=', NEW.acct_status, ', min=', NEW.min_balance, ', rate=', NEW.interest_rate)
        );
    END IF;
END //

-- ----------------------------------------------------------------------------
-- TRIGGER 5: trg_before_customer_delete_guard
-- Timing/Event : BEFORE DELETE ON customers
-- Where Used   : Fires whenever a DELETE FROM customers statement executes.
-- Purpose      : Guards customer records by blocking deletion if the customer
--                still owns any bank accounts (gives a descriptive error).
-- ----------------------------------------------------------------------------
CREATE TRIGGER trg_before_customer_delete_guard
BEFORE DELETE ON customers
FOR EACH ROW
BEGIN
    DECLARE v_acct_count INT DEFAULT 0;
    DECLARE v_err_msg    VARCHAR(128);

    SELECT COUNT(*)
      INTO v_acct_count
      FROM accounts
     WHERE customer_id = OLD.customer_id;

    IF v_acct_count > 0 THEN
        SET v_err_msg = LEFT(
            CONCAT('Trigger trg_before_customer_delete_guard: customer ', OLD.full_name, ' still has ', v_acct_count, ' account(s).'),
            128
        );
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = v_err_msg;
    END IF;
END //

DELIMITER ;

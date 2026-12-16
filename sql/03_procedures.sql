-- ============================================================================
-- SQL LEDGER STUDIO - Banking & Transaction Ledger (MySQL 8.4)
-- 03_procedures.sql : 5 Stored Procedures (Transactions, Cursors, Handlers)
-- ============================================================================

USE ledger_db;

DROP PROCEDURE IF EXISTS sp_open_account;
DROP PROCEDURE IF EXISTS sp_deposit_or_withdraw;
DROP PROCEDURE IF EXISTS sp_transfer_funds;
DROP PROCEDURE IF EXISTS sp_apply_monthly_interest;
DROP PROCEDURE IF EXISTS sp_get_account_statement;

DELIMITER //

-- ----------------------------------------------------------------------------
-- PROCEDURE 1: sp_open_account
-- Where Used : "Open Account" action & initial seed setup.
-- Triggers   : Inserting the opening DEPOSIT row invokes trg_before_tx_validate
--              and trg_after_tx_sync_and_audit to set balance & audit_log.
-- ----------------------------------------------------------------------------
CREATE PROCEDURE sp_open_account(
    IN  p_customer_id     INT,
    IN  p_branch_id       INT,
    IN  p_account_type    VARCHAR(20),
    IN  p_initial_deposit DECIMAL(14, 2),
    OUT p_new_account_id  INT,
    OUT p_account_no      VARCHAR(24),
    OUT p_status_msg      VARCHAR(160)
)
BEGIN
    DECLARE v_cust_count   INT DEFAULT 0;
    DECLARE v_branch_count INT DEFAULT 0;
    DECLARE v_min_bal      DECIMAL(12, 2);
    DECLARE v_rate         DECIMAL(5, 2);
    DECLARE v_err_msg      VARCHAR(128);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF p_account_type NOT IN ('SAVINGS', 'CHECKING', 'FIXED_DEPOSIT') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_open_account: invalid account_type (use SAVINGS, CHECKING, or FIXED_DEPOSIT).';
    END IF;

    SELECT COUNT(*) INTO v_cust_count FROM customers WHERE customer_id = p_customer_id;
    IF v_cust_count = 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_open_account: customer_id does not exist.';
    END IF;

    SELECT COUNT(*) INTO v_branch_count FROM branches WHERE branch_id = p_branch_id;
    IF v_branch_count = 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_open_account: branch_id does not exist.';
    END IF;

    IF p_account_type = 'SAVINGS' THEN
        SET v_min_bal = 1000.00;
        SET v_rate    = 4.00;
    ELSEIF p_account_type = 'CHECKING' THEN
        SET v_min_bal = 500.00;
        SET v_rate    = 1.50;
    ELSE
        SET v_min_bal = 5000.00;
        SET v_rate    = 7.25;
    END IF;

    IF p_initial_deposit < v_min_bal THEN
        SET v_err_msg = LEFT(
            CONCAT('Procedure sp_open_account: ', p_account_type, ' requires opening deposit >= ', v_min_bal, '.'),
            128
        );
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = v_err_msg;
    END IF;

    START TRANSACTION;

    INSERT INTO accounts (
        account_no, customer_id, branch_id, account_type,
        balance, min_balance, interest_rate, acct_status
    ) VALUES (
        CONCAT('TMP-', UUID_SHORT()), p_customer_id, p_branch_id, p_account_type,
        0.00, v_min_bal, v_rate, 'ACTIVE'
    );

    SET p_new_account_id = LAST_INSERT_ID();
    SET p_account_no     = CONCAT('ACC-', 1000 + p_new_account_id);

    UPDATE accounts
       SET account_no = p_account_no
     WHERE account_id = p_new_account_id;

    INSERT INTO transactions (
        tx_ref, account_id, tx_type, amount, description
    ) VALUES (
        CONCAT('OPEN-', p_account_no),
        p_new_account_id,
        'DEPOSIT',
        p_initial_deposit,
        CONCAT('Opening deposit for ', p_account_type, ' via sp_open_account')
    );

    COMMIT;

    SET p_status_msg = CONCAT('Opened ', p_account_no, ' with balance ', p_initial_deposit);
END //

-- ----------------------------------------------------------------------------
-- PROCEDURE 2: sp_deposit_or_withdraw
-- Where Used : "Deposit / Withdraw" workflow in the Banking Workbench.
-- Triggers   : Locks account row, inserts into transactions, letting
--              trg_before_tx_validate + trg_after_tx_sync_and_audit handle
--              validation, balance sync, audit logging, and fraud alerts.
-- ----------------------------------------------------------------------------
CREATE PROCEDURE sp_deposit_or_withdraw(
    IN  p_account_id  INT,
    IN  p_tx_type     VARCHAR(20),
    IN  p_amount      DECIMAL(14, 2),
    IN  p_description VARCHAR(255),
    OUT p_tx_id       BIGINT,
    OUT p_new_balance DECIMAL(14, 2)
)
BEGIN
    DECLARE v_locked_id INT DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF p_tx_type NOT IN ('DEPOSIT', 'WITHDRAWAL') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_deposit_or_withdraw: tx_type must be DEPOSIT or WITHDRAWAL.';
    END IF;

    IF p_amount IS NULL OR p_amount <= 0.00 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_deposit_or_withdraw: amount must be positive.';
    END IF;

    START TRANSACTION;

    SELECT account_id
      INTO v_locked_id
      FROM accounts
     WHERE account_id = p_account_id
       FOR UPDATE;

    IF v_locked_id IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_deposit_or_withdraw: account_id not found.';
    END IF;

    INSERT INTO transactions (
        tx_ref, account_id, tx_type, amount, description
    ) VALUES (
        CONCAT(LEFT(p_tx_type, 3), '-', UPPER(LEFT(REPLACE(UUID(), '-', ''), 10))),
        p_account_id,
        p_tx_type,
        p_amount,
        COALESCE(NULLIF(p_description, ''), CONCAT(p_tx_type, ' via sp_deposit_or_withdraw'))
    );

    SET p_tx_id = LAST_INSERT_ID();

    SELECT balance
      INTO p_new_balance
      FROM accounts
     WHERE account_id = p_account_id;

    COMMIT;
END //

-- ----------------------------------------------------------------------------
-- PROCEDURE 3: sp_transfer_funds
-- Where Used : "Atomic Fund Transfer" workflow (and ACID Rollback Demo).
-- Triggers   : Locks both accounts in deterministic ID order, then inserts
--              TRANSFER_OUT and TRANSFER_IN rows. If either leg fails any
--              trigger (e.g. FROZEN destination or min_balance violation),
--              EXIT HANDLER executes ROLLBACK so both legs remain atomic.
-- ----------------------------------------------------------------------------
CREATE PROCEDURE sp_transfer_funds(
    IN  p_from_account_id INT,
    IN  p_to_account_id   INT,
    IN  p_amount          DECIMAL(14, 2),
    IN  p_note            VARCHAR(255),
    OUT p_tx_ref          VARCHAR(40),
    OUT p_status_msg      VARCHAR(160)
)
BEGIN
    DECLARE v_first_id   INT;
    DECLARE v_second_id  INT;
    DECLARE v_found_cnt  INT DEFAULT 0;
    DECLARE v_lock_sink  INT;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    IF p_from_account_id = p_to_account_id THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_transfer_funds: source and destination accounts must differ.';
    END IF;

    IF p_amount IS NULL OR p_amount <= 0.00 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_transfer_funds: transfer amount must be greater than 0.';
    END IF;

    SET v_first_id  = LEAST(p_from_account_id, p_to_account_id);
    SET v_second_id = GREATEST(p_from_account_id, p_to_account_id);

    START TRANSACTION;

    -- Lock in ascending account_id order to prevent deadlocks
    SELECT account_id INTO v_lock_sink FROM accounts WHERE account_id = v_first_id FOR UPDATE;
    SELECT account_id INTO v_lock_sink FROM accounts WHERE account_id = v_second_id FOR UPDATE;

    SELECT COUNT(*)
      INTO v_found_cnt
      FROM accounts
     WHERE account_id IN (p_from_account_id, p_to_account_id);

    IF v_found_cnt <> 2 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Procedure sp_transfer_funds: one or both accounts do not exist.';
    END IF;

    SET p_tx_ref = CONCAT('XFER-', UPPER(LEFT(REPLACE(UUID(), '-', ''), 12)));

    INSERT INTO transactions (
        tx_ref, account_id, counterparty_account_id, tx_type, amount, description
    ) VALUES (
        p_tx_ref,
        p_from_account_id,
        p_to_account_id,
        'TRANSFER_OUT',
        p_amount,
        COALESCE(NULLIF(p_note, ''), CONCAT('Transfer to account #', p_to_account_id))
    );

    INSERT INTO transactions (
        tx_ref, account_id, counterparty_account_id, tx_type, amount, description
    ) VALUES (
        p_tx_ref,
        p_to_account_id,
        p_from_account_id,
        'TRANSFER_IN',
        p_amount,
        COALESCE(NULLIF(p_note, ''), CONCAT('Transfer from account #', p_from_account_id))
    );

    COMMIT;

    SET p_status_msg = CONCAT('Transfer ', p_tx_ref, ' committed atomically for amount ', p_amount);
END //

-- ----------------------------------------------------------------------------
-- PROCEDURE 4: sp_apply_monthly_interest
-- Where Used : "Batch Monthly Interest Run" (Cursor + Loop Showcase).
-- Triggers   : Inserts INTEREST credit rows for eligible active SAVINGS and
--              FIXED_DEPOSIT accounts, firing trg_before_tx_validate and
--              trg_after_tx_sync_and_audit for every credited account.
-- ----------------------------------------------------------------------------
CREATE PROCEDURE sp_apply_monthly_interest(
    IN  p_bonus_rate        DECIMAL(5, 2),
    OUT p_accounts_credited INT,
    OUT p_total_interest    DECIMAL(14, 2)
)
BEGIN
    DECLARE v_done       INT DEFAULT 0;
    DECLARE v_acct_id    INT;
    DECLARE v_balance    DECIMAL(14, 2);
    DECLARE v_rate       DECIMAL(5, 2);
    DECLARE v_eff_rate   DECIMAL(5, 2);
    DECLARE v_interest   DECIMAL(14, 2);
    DECLARE v_batch_ref  VARCHAR(40);

    DECLARE cur_interest CURSOR FOR
        SELECT account_id, balance, interest_rate
          FROM accounts
         WHERE acct_status = 'ACTIVE'
           AND account_type IN ('SAVINGS', 'FIXED_DEPOSIT')
           AND balance > 0.00;

    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET p_accounts_credited = 0;
    SET p_total_interest    = 0.00;
    SET v_batch_ref         = CONCAT('INT-', DATE_FORMAT(NOW(), '%Y%m%d%H%i%s'));

    START TRANSACTION;

    OPEN cur_interest;

    interest_loop: LOOP
        FETCH cur_interest INTO v_acct_id, v_balance, v_rate;
        IF v_done = 1 THEN
            LEAVE interest_loop;
        END IF;

        SET v_eff_rate = v_rate + IF(v_balance >= 50000.00, COALESCE(p_bonus_rate, 0.00), 0.00);
        SET v_interest = ROUND(v_balance * (v_eff_rate / 1200.00), 2);

        IF v_interest > 0.00 THEN
            INSERT INTO transactions (
                tx_ref, account_id, tx_type, amount, description
            ) VALUES (
                v_batch_ref,
                v_acct_id,
                'INTEREST',
                v_interest,
                CONCAT('Monthly interest @ ', v_eff_rate, '% p.a. via sp_apply_monthly_interest')
            );

            SET p_accounts_credited = p_accounts_credited + 1;
            SET p_total_interest    = p_total_interest + v_interest;
        END IF;
    END LOOP;

    CLOSE cur_interest;

    COMMIT;
END //

-- ----------------------------------------------------------------------------
-- PROCEDURE 5: sp_get_account_statement
-- Where Used : "Account Statement & Analytics" view (JOIN + Window Function).
-- Returns    : Result Set 1 = Account + Customer + Branch profile.
--              Result Set 2 = Recent ledger entries with running net balance.
-- ----------------------------------------------------------------------------
CREATE PROCEDURE sp_get_account_statement(
    IN p_account_id INT,
    IN p_limit      INT
)
BEGIN
    DECLARE v_lim INT DEFAULT 25;
    SET v_lim = IF(p_limit IS NULL OR p_limit <= 0, 25, LEAST(p_limit, 200));

    SELECT
        a.account_id,
        a.account_no,
        c.full_name     AS customer_name,
        c.kyc_status,
        b.branch_name,
        b.branch_code,
        a.account_type,
        a.acct_status,
        a.balance,
        a.min_balance,
        (a.balance - a.min_balance) AS withdrawable_balance,
        a.interest_rate,
        a.opened_at
    FROM accounts a
    INNER JOIN customers c ON c.customer_id = a.customer_id
    INNER JOIN branches  b ON b.branch_id   = a.branch_id
    WHERE a.account_id = p_account_id;

    SELECT
        t.tx_id,
        t.tx_ref,
        t.tx_type,
        t.amount,
        t.balance_after,
        cp.account_no   AS counterparty_account_no,
        t.description,
        t.created_at,
        SUM(
            CASE
                WHEN t.tx_type IN ('DEPOSIT', 'TRANSFER_IN', 'INTEREST') THEN t.amount
                ELSE -t.amount
            END
        ) OVER (ORDER BY t.created_at ASC, t.tx_id ASC) AS running_net_flow
    FROM transactions t
    LEFT JOIN accounts cp ON cp.account_id = t.counterparty_account_id
    WHERE t.account_id = p_account_id
    ORDER BY t.created_at DESC, t.tx_id DESC
    LIMIT v_lim;
END //

DELIMITER ;

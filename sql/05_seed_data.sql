-- ============================================================================
-- SQL LEDGER STUDIO - Banking & Transaction Ledger (MySQL 8.4)
-- 05_seed_data.sql : Sample Branches, Customers, Accounts & Triggered Txns
-- ============================================================================

USE ledger_db;

INSERT INTO branches (branch_code, branch_name, city, ifsc_code) VALUES
    ('BR-MUM', 'Mumbai Fort Main',       'Mumbai',    'LEDGR000101'),
    ('BR-BLR', 'Bengaluru Koramangala',  'Bengaluru', 'LEDGR000202'),
    ('BR-DEL', 'New Delhi Connaught',    'New Delhi', 'LEDGR000303'),
    ('BR-HYD', 'Hyderabad HITEC City',   'Hyderabad', 'LEDGR000404');

INSERT INTO customers (full_name, email, phone, city, kyc_status, risk_tier) VALUES
    ('Aarav Sharma', 'aarav.sharma@example.com', '+91-9820100101', 'Mumbai',    'VERIFIED', 'LOW'),
    ('Priya Nair',   'priya.nair@example.com',   '+91-9845100202', 'Bengaluru', 'VERIFIED', 'LOW'),
    ('Rohan Mehta',  'rohan.mehta@example.com',  '+91-9811100303', 'New Delhi', 'VERIFIED', 'MEDIUM'),
    ('Sneha Iyer',   'sneha.iyer@example.com',   '+91-9849100404', 'Hyderabad', 'VERIFIED', 'LOW'),
    ('Kabir Verma',  'kabir.verma@example.com',  '+91-9820100505', 'Mumbai',    'VERIFIED', 'HIGH'),
    ('Vikram Rao',   'vikram.rao@example.com',   '+91-9880100606', 'Bengaluru', 'PENDING',  'MEDIUM');

-- Open 7 accounts using Stored Procedure sp_open_account (fires INSERT triggers)
CALL sp_open_account(1, 1, 'SAVINGS',        45000.00, @a1, @n1, @m1);
CALL sp_open_account(1, 1, 'FIXED_DEPOSIT', 120000.00, @a2, @n2, @m2);
CALL sp_open_account(2, 2, 'SAVINGS',        32000.00, @a3, @n3, @m3);
CALL sp_open_account(3, 3, 'SAVINGS',         1600.00, @a4, @n4, @m4);
CALL sp_open_account(4, 4, 'CHECKING',       18000.00, @a5, @n5, @m5);
CALL sp_open_account(5, 1, 'CHECKING',       85000.00, @a6, @n6, @m6);
CALL sp_open_account(2, 2, 'CHECKING',       14500.00, @a7, @n7, @m7);

-- Execute realistic Deposits, Withdrawals, and Atomic Transfers via Procedures
CALL sp_deposit_or_withdraw(1, 'DEPOSIT',    15000.00, 'Monthly salary credit',  @tx1, @bal1);
CALL sp_deposit_or_withdraw(3, 'WITHDRAWAL',  4500.00, 'ATM cash withdrawal',    @tx2, @bal2);
CALL sp_transfer_funds(1, 3, 8500.00,  'Rent split transfer',        @ref1, @msg1);
CALL sp_transfer_funds(6, 7, 12000.00, 'Vendor invoice settlement',  @ref2, @msg2);

-- Freeze ACC-1005 (Sneha Iyer) -> fires trg_after_account_status_audit and
-- prepares a ready-made FROZEN account for Trigger & Rollback demonstrations.
UPDATE accounts
   SET acct_status = 'FROZEN'
 WHERE account_id = 5;

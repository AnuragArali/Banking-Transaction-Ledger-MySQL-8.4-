-- ============================================================================
-- SQL LEDGER STUDIO - Banking & Transaction Ledger (MySQL 8.4)
-- 04_views_and_basics.sql : SQL Views & Curated Basics of SQL Reference Queries
-- ============================================================================

USE ledger_db;

-- ----------------------------------------------------------------------------
-- VIEW 1: v_account_portfolio
-- Combines INNER JOINs across accounts, customers, and branches with computed
-- withdrawable balance and CASE-based account tier classification.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_account_portfolio AS
SELECT
    a.account_id,
    a.account_no,
    c.customer_id,
    c.full_name        AS customer_name,
    c.city             AS customer_city,
    c.kyc_status,
    b.branch_code,
    b.branch_name,
    a.account_type,
    a.acct_status,
    a.balance,
    a.min_balance,
    GREATEST(a.balance - a.min_balance, 0.00) AS withdrawable_amount,
    a.interest_rate,
    CASE
        WHEN a.balance >= 100000.00 THEN 'PLATINUM'
        WHEN a.balance >= 25000.00  THEN 'GOLD'
        ELSE 'STANDARD'
    END AS balance_tier,
    a.last_tx_at,
    a.opened_at
FROM accounts a
INNER JOIN customers c ON c.customer_id = a.customer_id
INNER JOIN branches  b ON b.branch_id   = a.branch_id;

-- ----------------------------------------------------------------------------
-- VIEW 2: v_branch_summary
-- Uses LEFT JOIN + GROUP BY + Aggregate Functions (COUNT, SUM, AVG, MAX)
-- to roll up deposits per branch, including branches with zero accounts.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_branch_summary AS
SELECT
    b.branch_id,
    b.branch_code,
    b.branch_name,
    b.city,
    COUNT(a.account_id)                 AS total_accounts,
    SUM(IF(a.acct_status = 'ACTIVE', 1, 0)) AS active_accounts,
    COALESCE(SUM(a.balance), 0.00)      AS total_deposits,
    ROUND(COALESCE(AVG(a.balance), 0.00), 2) AS avg_balance,
    COALESCE(MAX(a.balance), 0.00)      AS largest_balance
FROM branches b
LEFT JOIN accounts a ON a.branch_id = b.branch_id
GROUP BY b.branch_id, b.branch_code, b.branch_name, b.city;

-- ----------------------------------------------------------------------------
-- VIEW 3: v_transaction_ledger
-- Joins transactions with account, customer, and optional counterparty account.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_transaction_ledger AS
SELECT
    t.tx_id,
    t.tx_ref,
    a.account_id,
    a.account_no,
    c.full_name      AS customer_name,
    t.tx_type,
    t.amount,
    t.balance_after,
    cp.account_no    AS counterparty_account_no,
    t.description,
    t.created_at
FROM transactions t
INNER JOIN accounts  a  ON a.account_id  = t.account_id
INNER JOIN customers c  ON c.customer_id = a.customer_id
LEFT  JOIN accounts  cp ON cp.account_id = t.counterparty_account_id;

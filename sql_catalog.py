"""Curated SQL educational catalog, trigger specs, and stored procedure metadata."""

from __future__ import annotations

from pathlib import Path
import re

SQL_DIR = Path(__file__).resolve().parent / "sql"

BASICS_SQL_QUERIES = [
    {
        "id": "basic_select_filter",
        "category": "Basics: SELECT, WHERE & ORDER BY",
        "title": "Active High-Balance Accounts",
        "concepts": ["SELECT", "WHERE", "AND", "ORDER BY", "LIMIT"],
        "description": "Demonstrates basic column projection, conditional filtering with WHERE/AND, and descending sorting.",
        "sql": (
            "SELECT account_no, account_type, balance, min_balance, acct_status\n"
            "FROM accounts\n"
            "WHERE acct_status = 'ACTIVE'\n"
            "  AND balance >= 25000.00\n"
            "ORDER BY balance DESC\n"
            "LIMIT 10;"
        ),
    },
    {
        "id": "basic_pattern_between",
        "category": "Basics: SELECT, WHERE & ORDER BY",
        "title": "Pattern Matching (LIKE) & Range Filtering (BETWEEN)",
        "concepts": ["LIKE", "BETWEEN", "IN"],
        "description": "Filters transactions by amount range using BETWEEN, transaction types using IN, and text search with LIKE.",
        "sql": (
            "SELECT tx_id, tx_ref, tx_type, amount, balance_after, description, created_at\n"
            "FROM transactions\n"
            "WHERE amount BETWEEN 4000.00 AND 50000.00\n"
            "  AND tx_type IN ('DEPOSIT', 'TRANSFER_IN', 'TRANSFER_OUT')\n"
            "  AND description LIKE '%transfer%'\n"
            "ORDER BY created_at DESC;"
        ),
    },
    {
        "id": "join_inner_portfolio",
        "category": "JOINs: Multi-Table Queries",
        "title": "3-Table INNER JOIN (Accounts + Customers + Branches)",
        "concepts": ["INNER JOIN", "Table Aliases", "Calculated Columns", "CASE"],
        "description": "Combines normalized 3NF tables to build a full customer portfolio with computed withdrawable balance.",
        "sql": (
            "SELECT a.account_no,\n"
            "       c.full_name AS customer,\n"
            "       c.city,\n"
            "       b.branch_name,\n"
            "       a.account_type,\n"
            "       a.balance,\n"
            "       (a.balance - a.min_balance) AS withdrawable_balance,\n"
            "       CASE\n"
            "           WHEN a.balance >= 100000 THEN 'PLATINUM'\n"
            "           WHEN a.balance >= 25000  THEN 'GOLD'\n"
            "           ELSE 'STANDARD'\n"
            "       END AS tier\n"
            "FROM accounts a\n"
            "INNER JOIN customers c ON c.customer_id = a.customer_id\n"
            "INNER JOIN branches  b ON b.branch_id   = a.branch_id\n"
            "ORDER BY a.balance DESC;"
        ),
    },
    {
        "id": "join_left_unbanked",
        "category": "JOINs: Multi-Table Queries",
        "title": "LEFT JOIN: Customers Without Any Accounts",
        "concepts": ["LEFT JOIN", "IS NULL", "Relational Integrity"],
        "description": "Finds customers who have not opened an account yet (Vikram Rao appears here initially and can also be safely deleted without triggering the delete guard).",
        "sql": (
            "SELECT c.customer_id,\n"
            "       c.full_name,\n"
            "       c.email,\n"
            "       c.kyc_status,\n"
            "       COUNT(a.account_id) AS account_count\n"
            "FROM customers c\n"
            "LEFT JOIN accounts a ON a.customer_id = c.customer_id\n"
            "GROUP BY c.customer_id, c.full_name, c.email, c.kyc_status\n"
            "HAVING COUNT(a.account_id) = 0;"
        ),
    },
    {
        "id": "agg_group_having",
        "category": "Aggregations: GROUP BY & HAVING",
        "title": "Branch Deposit Rollup with GROUP BY & HAVING",
        "concepts": ["COUNT", "SUM", "AVG", "MAX", "GROUP BY", "HAVING", "COALESCE"],
        "description": "Aggregates deposits across every branch and filters branches exceeding Rs. 30,000 total deposits using HAVING.",
        "sql": (
            "SELECT b.branch_code,\n"
            "       b.branch_name,\n"
            "       COUNT(a.account_id) AS total_accounts,\n"
            "       COALESCE(SUM(a.balance), 0.00) AS total_deposits,\n"
            "       ROUND(COALESCE(AVG(a.balance), 0.00), 2) AS avg_balance,\n"
            "       COALESCE(MAX(a.balance), 0.00) AS max_balance\n"
            "FROM branches b\n"
            "LEFT JOIN accounts a ON a.branch_id = b.branch_id\n"
            "GROUP BY b.branch_id, b.branch_code, b.branch_name\n"
            "HAVING total_deposits >= 30000.00\n"
            "ORDER BY total_deposits DESC;"
        ),
    },
    {
        "id": "subquery_above_avg",
        "category": "Subqueries, CTEs & Window Functions",
        "title": "Subquery: Accounts Above Bank-Wide Average Balance",
        "concepts": ["Scalar Subquery", "AVG()", "Comparison"],
        "description": "Uses a nested scalar subquery to find every account holding more than the average account balance.",
        "sql": (
            "SELECT a.account_no,\n"
            "       c.full_name,\n"
            "       a.account_type,\n"
            "       a.balance,\n"
            "       ROUND((SELECT AVG(balance) FROM accounts), 2) AS bank_avg_balance\n"
            "FROM accounts a\n"
            "INNER JOIN customers c ON c.customer_id = a.customer_id\n"
            "WHERE a.balance > (SELECT AVG(balance) FROM accounts)\n"
            "ORDER BY a.balance DESC;"
        ),
    },
    {
        "id": "cte_window_rank",
        "category": "Subqueries, CTEs & Window Functions",
        "title": "CTE & Window Function: Customer Wealth Ranking",
        "concepts": ["WITH (CTE)", "DENSE_RANK() OVER", "SUM()"],
        "description": "Computes total holdings per customer inside a Common Table Expression and ranks them with DENSE_RANK().",
        "sql": (
            "WITH customer_totals AS (\n"
            "    SELECT c.customer_id,\n"
            "           c.full_name,\n"
            "           c.city,\n"
            "           COUNT(a.account_id) AS num_accounts,\n"
            "           COALESCE(SUM(a.balance), 0.00) AS total_balance\n"
            "    FROM customers c\n"
            "    LEFT JOIN accounts a ON a.customer_id = c.customer_id\n"
            "    GROUP BY c.customer_id, c.full_name, c.city\n"
            ")\n"
            "SELECT DENSE_RANK() OVER (ORDER BY total_balance DESC) AS wealth_rank,\n"
            "       full_name,\n"
            "       city,\n"
            "       num_accounts,\n"
            "       total_balance\n"
            "FROM customer_totals;"
        ),
    },
    {
        "id": "views_and_metadata",
        "category": "Views & MySQL Metadata",
        "title": "Inspect Active SQL Views & Database Triggers",
        "concepts": ["CREATE VIEW", "SHOW TRIGGERS", "SHOW PROCEDURE STATUS"],
        "description": "Queries the pre-built SQL view v_branch_summary directly just like a virtual table.",
        "sql": "SELECT * FROM v_branch_summary ORDER BY total_deposits DESC;",
    },
    {
        "id": "meta_show_triggers",
        "category": "Views & MySQL Metadata",
        "title": "MySQL Catalog: SHOW TRIGGERS",
        "concepts": ["SHOW TRIGGERS", "MySQL Metadata"],
        "description": "Queries MySQL's live data dictionary to prove all 5 triggers are registered on ledger_db tables.",
        "sql": "SHOW TRIGGERS FROM ledger_db;",
    },
    {
        "id": "meta_show_procedures",
        "category": "Views & MySQL Metadata",
        "title": "MySQL Catalog: SHOW PROCEDURE STATUS",
        "concepts": ["SHOW PROCEDURE STATUS", "MySQL Metadata"],
        "description": "Queries MySQL's routine catalog to inspect all 5 stored procedures in ledger_db.",
        "sql": "SHOW PROCEDURE STATUS WHERE Db = 'ledger_db';",
    },
]


TRIGGER_SPECS = [
    {
        "name": "trg_before_tx_validate",
        "timing": "BEFORE",
        "event": "INSERT",
        "table": "transactions",
        "where_used": [
            "Deposit / Withdrawal form (via sp_deposit_or_withdraw)",
            "Atomic Fund Transfer (via sp_transfer_funds for both legs)",
            "Open Account opening deposit (via sp_open_account)",
            "Batch Monthly Interest (via sp_apply_monthly_interest)",
            "Direct INSERT INTO transactions in the SQL Console",
        ],
        "purpose": (
            "Guards ledger integrity before any row hits disk: blocks non-positive amounts, "
            "blocks FROZEN or CLOSED accounts, enforces minimum balance on debits using "
            "SIGNAL SQLSTATE '45000', and computes NEW.balance_after."
        ),
        "test_pass_sql": (
            "INSERT INTO transactions (tx_ref, account_id, tx_type, amount, description)\n"
            "VALUES ('SQL-TEST-OK', 1, 'DEPOSIT', 500.00, 'Direct SQL INSERT triggering BEFORE/AFTER INSERT');"
        ),
        "test_fail_sql": (
            "-- Fails: Account #5 (ACC-1005) is FROZEN -> trg_before_tx_validate raises SQLSTATE 45000\n"
            "INSERT INTO transactions (tx_ref, account_id, tx_type, amount, description)\n"
            "VALUES ('SQL-TEST-BLOCK', 5, 'DEPOSIT', 500.00, 'Attempt on FROZEN account');"
        ),
    },
    {
        "name": "trg_after_tx_sync_and_audit",
        "timing": "AFTER",
        "event": "INSERT",
        "table": "transactions",
        "where_used": [
            "Every successful transaction insert (Deposit, Withdrawal, Transfer, Interest, Direct INSERT)",
            "Populates the Live Audit Log & Fraud Alerts tables automatically without application SQL",
        ],
        "purpose": (
            "Synchronizes accounts.balance and accounts.last_tx_at immediately after transaction commit, "
            "records an immutable audit_log row, and inserts a fraud_alerts row whenever amount >= 50,000."
        ),
        "test_pass_sql": (
            "-- Triggers HIGH_VALUE_TXN fraud alert + balance sync + audit_log row\n"
            "INSERT INTO transactions (tx_ref, account_id, tx_type, amount, description)\n"
            "VALUES ('SQL-HV-ALERT', 1, 'DEPOSIT', 55000.00, 'High-value deposit trigger test');"
        ),
        "test_fail_sql": (
            "-- Fails: Account #4 (ACC-1004) has low balance vs min_balance 1000\n"
            "INSERT INTO transactions (tx_ref, account_id, tx_type, amount, description)\n"
            "VALUES ('SQL-MINBAL-ERR', 4, 'WITHDRAWAL', 99999.00, 'Overdraw blocked by BEFORE INSERT trigger');"
        ),
    },
    {
        "name": "trg_before_account_update_guard",
        "timing": "BEFORE",
        "event": "UPDATE",
        "table": "accounts",
        "where_used": [
            "Account Status Controls (Freeze / Unfreeze / Close account)",
            "Any direct UPDATE accounts query in the SQL Console",
        ],
        "purpose": (
            "Prevents closing an account (acct_status = 'CLOSED') while balance <> 0.00, and prevents "
            "directly reducing an ACTIVE account's balance below its min_balance."
        ),
        "test_pass_sql": (
            "-- Allowed: Toggles account #4 between ACTIVE and FROZEN; passes guard & writes audit_log\n"
            "UPDATE accounts\n"
            "SET acct_status = IF(acct_status = 'ACTIVE', 'FROZEN', 'ACTIVE')\n"
            "WHERE account_id = 4;"
        ),
        "test_fail_sql": (
            "-- Fails: Cannot close ACC-1001 while its balance is non-zero\n"
            "UPDATE accounts SET acct_status = 'CLOSED' WHERE account_id = 1;"
        ),
    },
    {
        "name": "trg_after_account_status_audit",
        "timing": "AFTER",
        "event": "UPDATE",
        "table": "accounts",
        "where_used": [
            "Account Status Controls (Freeze / Unfreeze / Close account)",
            "Policy updates to min_balance or interest_rate on accounts",
        ],
        "purpose": (
            "Captures old vs new acct_status, min_balance, and interest_rate into audit_log whenever "
            "account policy or status changes, avoiding noise from normal transaction balance syncs."
        ),
        "test_pass_sql": (
            "-- Allowed: Updates interest_rate (4.00 <-> 4.25) on account #4 and logs OLD->NEW to audit_log\n"
            "UPDATE accounts\n"
            "SET interest_rate = IF(interest_rate = 4.00, 4.25, 4.00)\n"
            "WHERE account_id = 4;"
        ),
        "test_fail_sql": None,
    },
    {
        "name": "trg_before_customer_delete_guard",
        "timing": "BEFORE",
        "event": "DELETE",
        "table": "customers",
        "where_used": [
            "Customers Directory -> Delete Customer action",
            "Any DELETE FROM customers query in the SQL Console",
        ],
        "purpose": (
            "Blocks deleting any customer who still owns bank accounts and returns a clear domain error "
            "before foreign-key constraints are hit; allows deleting customers with 0 accounts (e.g. Vikram Rao)."
        ),
        "test_pass_sql": (
            "-- Allowed: Creates a temporary unbanked customer (0 accounts) and deletes them via BEFORE DELETE trigger\n"
            "INSERT INTO customers (full_name, email, phone, city, kyc_status, risk_tier)\n"
            "VALUES ('Temp Demo Customer', 'temp.delete.demo@example.com', '+91-9000099999', 'Pune', 'PENDING', 'LOW');\n"
            "DELETE FROM customers WHERE email = 'temp.delete.demo@example.com';"
        ),
        "test_fail_sql": (
            "-- Fails: Aarav Sharma (customer_id=1) owns accounts -> DELETE blocked by trigger\n"
            "DELETE FROM customers WHERE customer_id = 1;"
        ),
    },
]


PROCEDURE_SPECS = [
    {
        "name": "sp_open_account",
        "signature": (
            "sp_open_account(IN p_customer_id INT, IN p_branch_id INT, IN p_account_type VARCHAR(20), "
            "IN p_initial_deposit DECIMAL(14,2), OUT p_new_account_id INT, OUT p_account_no VARCHAR(24), "
            "OUT p_status_msg VARCHAR(160))"
        ),
        "where_used": [
            "Banking Workbench -> Open New Account panel",
            "Database Seed Script (05_seed_data.sql)",
        ],
        "triggers_activated": ["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
        "purpose": (
            "Validates customer, branch, account type, and minimum opening deposit inside a transaction; "
            "generates ACC-xxxx and inserts the opening DEPOSIT row so triggers credit the balance and audit it."
        ),
        "sample_call": (
            "CALL sp_open_account(6, 2, 'SAVINGS', 5000.00, @new_id, @acct_no, @msg);\n"
            "SELECT @new_id AS new_account_id, @acct_no AS account_no, @msg AS status_msg;"
        ),
    },
    {
        "name": "sp_deposit_or_withdraw",
        "signature": (
            "sp_deposit_or_withdraw(IN p_account_id INT, IN p_tx_type VARCHAR(20), "
            "IN p_amount DECIMAL(14,2), IN p_description VARCHAR(255), "
            "OUT p_tx_id BIGINT, OUT p_new_balance DECIMAL(14,2))"
        ),
        "where_used": [
            "Banking Workbench -> Deposit / Withdraw panel",
        ],
        "triggers_activated": ["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
        "purpose": (
            "Acquires a row-level FOR UPDATE lock on the target account, validates parameters, and inserts "
            "into transactions so INSERT triggers verify min_balance/status, update balance, and audit."
        ),
        "sample_call": (
            "CALL sp_deposit_or_withdraw(1, 'DEPOSIT', 2500.00, 'Console deposit demo', @tx_id, @new_bal);\n"
            "SELECT @tx_id AS tx_id, @new_bal AS new_balance;"
        ),
    },
    {
        "name": "sp_transfer_funds",
        "signature": (
            "sp_transfer_funds(IN p_from_account_id INT, IN p_to_account_id INT, "
            "IN p_amount DECIMAL(14,2), IN p_note VARCHAR(255), "
            "OUT p_tx_ref VARCHAR(40), OUT p_status_msg VARCHAR(160))"
        ),
        "where_used": [
            "Banking Workbench -> Atomic Fund Transfer panel",
            "ACID Rollback Showcase (transferring to FROZEN ACC-1005 rolls back both legs)",
        ],
        "triggers_activated": ["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
        "purpose": (
            "Locks both accounts in ascending account_id order to prevent deadlocks, writes paired "
            "TRANSFER_OUT and TRANSFER_IN rows inside START TRANSACTION, and uses an EXIT HANDLER "
            "to ROLLBACK + RESIGNAL if either trigger rejects the operation."
        ),
        "sample_call": (
            "CALL sp_transfer_funds(1, 3, 1500.00, 'Procedure console transfer', @ref, @msg);\n"
            "SELECT @ref AS tx_ref, @msg AS status_msg;"
        ),
    },
    {
        "name": "sp_apply_monthly_interest",
        "signature": (
            "sp_apply_monthly_interest(IN p_bonus_rate DECIMAL(5,2), "
            "OUT p_accounts_credited INT, OUT p_total_interest DECIMAL(14,2))"
        ),
        "where_used": [
            "Banking Workbench -> Batch Monthly Interest Run (Cursor + Loop Showcase)",
        ],
        "triggers_activated": ["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
        "purpose": (
            "Demonstrates a MySQL CURSOR + LOOP over all active SAVINGS and FIXED_DEPOSIT accounts, "
            "computing monthly interest (with optional bonus rate for balances >= 50,000) and posting "
            "INTEREST transactions processed by the ledger triggers."
        ),
        "sample_call": (
            "CALL sp_apply_monthly_interest(0.50, @credited, @total_int);\n"
            "SELECT @credited AS accounts_credited, @total_int AS total_interest;"
        ),
    },
    {
        "name": "sp_get_account_statement",
        "signature": "sp_get_account_statement(IN p_account_id INT, IN p_limit INT)",
        "where_used": [
            "Banking Workbench -> Account Statement Inspector (multi-result-set procedure)",
        ],
        "triggers_activated": [],
        "purpose": (
            "Returns two result sets in a single CALL: (1) joined account/customer/branch summary "
            "and (2) chronological transaction history with a running_net_flow Window Function."
        ),
        "sample_call": "CALL sp_get_account_statement(1, 15);",
    },
]


def _extract_object_sql(file_path: Path, pattern: str) -> str:
    """Extract a CREATE TRIGGER or CREATE PROCEDURE block from a SQL file."""
    if not file_path.exists():
        return ""
    content = file_path.read_text(encoding="utf-8")
    match = re.search(pattern, content, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return ""
    return match.group(0).strip()


def get_full_catalog(database_name: str = "ledger_db") -> dict:
    """Return Basics of SQL queries, Trigger specs with source DDL, and Procedure specs with source DDL."""
    db_name = database_name.strip() or "ledger_db"
    triggers_file = SQL_DIR / "02_triggers.sql"
    procedures_file = SQL_DIR / "03_procedures.sql"
    views_file = SQL_DIR / "04_views_and_basics.sql"
    schema_file = SQL_DIR / "01_schema.sql"

    basics_out = []
    for item in BASICS_SQL_QUERIES:
        if db_name != "ledger_db" and item["id"] in ("meta_show_triggers", "meta_show_procedures"):
            sql_text = item["sql"].replace("ledger_db", db_name)
            desc_text = item["description"].replace("ledger_db", db_name)
            basics_out.append({**item, "sql": sql_text, "description": desc_text})
        else:
            basics_out.append(dict(item))

    triggers_out = []
    for spec in TRIGGER_SPECS:
        name = spec["name"]
        sql_def = _extract_object_sql(
            triggers_file,
            rf"CREATE\s+TRIGGER\s+{re.escape(name)}\b[\s\S]*?END\s*//",
        )
        triggers_out.append({**spec, "sql_definition": sql_def})

    procedures_out = []
    for spec in PROCEDURE_SPECS:
        name = spec["name"]
        sql_def = _extract_object_sql(
            procedures_file,
            rf"CREATE\s+PROCEDURE\s+{re.escape(name)}\b[\s\S]*?END\s*//",
        )
        procedures_out.append({**spec, "sql_definition": sql_def})

    schema_sql = schema_file.read_text(encoding="utf-8") if schema_file.exists() else ""
    views_sql = views_file.read_text(encoding="utf-8") if views_file.exists() else ""

    return {
        "basics_queries": basics_out,
        "triggers": triggers_out,
        "procedures": procedures_out,
        "schema_sql": schema_sql,
        "views_sql": views_sql,
    }

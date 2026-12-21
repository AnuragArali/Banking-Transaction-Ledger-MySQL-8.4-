# SQL Ledger Studio — Banking & Transaction Ledger (MySQL 8.4)

An interactive, **SQL-first DBMS project** built on **MySQL 8.4** and **FastAPI** where SQL is the centerpiece: every banking workflow displays the live SQL / `CALL` statement, query timing, `OUT` parameter results, and real-time trigger side effects.

## Project Structure

- `sql/01_schema.sql` — Normalized 3NF schema (`branches`, `customers`, `accounts`, `transactions`, `audit_log`, `fraud_alerts`) with `PRIMARY KEY`, `FOREIGN KEY`, `UNIQUE`, `CHECK`, `ENUM`, and indexes.
- `sql/02_triggers.sql` — 5 MySQL 8.4 triggers (`BEFORE`/`AFTER` on `INSERT`, `UPDATE`, `DELETE`).
- `sql/03_procedures.sql` — 5 MySQL 8.4 stored procedures (`IN`/`OUT` params, `FOR UPDATE` row locking, `START TRANSACTION`/`COMMIT`/`ROLLBACK`, `EXIT HANDLER FOR SQLEXCEPTION`, `CURSOR` + `LOOP`, and multi-result-set Window Functions).
- `sql/04_views_and_basics.sql` — 3 SQL Views (`v_account_portfolio`, `v_branch_summary`, `v_transaction_ledger`).
- `sql/05_seed_data.sql` — Seed branches, customers, accounts, and transactions executed through the real procedures and triggers.
- `app.py`, `db.py`, `sql_parser.py`, `sql_catalog.py` — FastAPI backend, MySQL `DELIMITER`-aware SQL script parser, and live SQL telemetry collector.
- `static/` — Browser workbench (`index.html`, `styles.css`, `app.js`).

## Where Triggers Are Used

| Trigger Name | Timing &amp; Event | Table | Where Used &amp; What It Enforces |
|---|---|---|---|
| `trg_before_tx_validate` | `BEFORE INSERT` | `transactions` | Fires on every deposit, withdrawal, transfer leg, interest run, or raw `INSERT INTO transactions`. Rejects non-positive amounts, blocks `FROZEN`/`CLOSED` accounts (`SQLSTATE '45000'`), enforces `min_balance`, and computes `NEW.balance_after`. |
| `trg_after_tx_sync_and_audit` | `AFTER INSERT` | `transactions` | Fires after every valid transaction insert. Syncs `accounts.balance` and `last_tx_at`, writes an immutable row to `audit_log`, and raises a `fraud_alerts` entry (`HIGH` / `CRITICAL`) when `amount >= 50,000`. |
| `trg_before_account_update_guard` | `BEFORE UPDATE` | `accounts` | Fires on account status/balance updates (Freeze / Unfreeze / Close UI or direct `UPDATE`). Prevents closing an account with non-zero balance and prevents reducing an active account below `min_balance`. |
| `trg_after_account_status_audit` | `AFTER UPDATE` | `accounts` | Fires when `acct_status`, `min_balance`, or `interest_rate` changes, logging `OLD -> NEW` transitions into `audit_log`. |
| `trg_before_customer_delete_guard` | `BEFORE DELETE` | `customers` | Fires on customer deletion (`DELETE FROM customers`). Blocks deleting customers who still own accounts (`SQLSTATE '45000'`), while allowing safe removal of unbanked customers. |

## Where Stored Procedures Are Used

| Procedure | Signature | Where Used &amp; Triggers Activated |
|---|---|---|
| `sp_open_account` | `(IN customer_id, IN branch_id, IN account_type, IN initial_deposit, OUT new_account_id, OUT account_no, OUT status_msg)` | **Open New Account** workflow &amp; `05_seed_data.sql`. Validates minimum opening deposit, creates `ACC-xxxx`, and posts the opening `DEPOSIT` (fires `trg_before_tx_validate` &amp; `trg_after_tx_sync_and_audit`). |
| `sp_deposit_or_withdraw` | `(IN account_id, IN tx_type, IN amount, IN description, OUT tx_id, OUT new_balance)` | **Deposit / Withdraw** workflow. Locks account row (`FOR UPDATE`) and writes to `transactions` (fires `trg_before_tx_validate` &amp; `trg_after_tx_sync_and_audit`). |
| `sp_transfer_funds` | `(IN from_account_id, IN to_account_id, IN amount, IN note, OUT tx_ref, OUT status_msg)` | **Atomic Fund Transfer** &amp; **ACID Rollback Demo**. Locks both accounts in ascending ID order, inserts paired `TRANSFER_OUT`/`TRANSFER_IN` rows, and rolls back atomically via `EXIT HANDLER` if either trigger rejects the operation. |
| `sp_apply_monthly_interest` | `(IN bonus_rate, OUT accounts_credited, OUT total_interest)` | **Batch Monthly Interest Run**. Uses a MySQL `CURSOR` + `LOOP` over active `SAVINGS` and `FIXED_DEPOSIT` accounts, crediting `INTEREST` transactions through the `transactions` triggers. |
| `sp_get_account_statement` | `(IN account_id, IN limit)` | **Account Statement Inspector**. Returns two result sets: joined account/customer/branch profile + transaction ledger with `SUM(...) OVER (...)` window-function running net flow. |

## Running Locally

```powershell
python app.py
```

Open **http://localhost:8000** in your browser, connect with your local MySQL 8.4 credentials (or configure `.env` from `.env.example`), and click **Create & Seed `ledger_db`**.

## Safety notes

- **Local demo only:** the app has no login and its SQL console executes SQL against the connected database. It binds to `127.0.0.1`; do not port-forward it or deploy it publicly without adding authentication and authorization first.
- **Reset deletes data:** Create & Seed / Initialize drops and recreates the ledger tables in the target database. The UI and API require explicit confirmation (`confirm_reset=true`) before doing this.
- **Saved credentials are plain text:** choosing “Save credentials” writes the MySQL password to a local `.env` file. It is git-ignored, but anyone who can read that file can read the password.
- Money amounts are accepted as decimal values in the API and stored as MySQL `DECIMAL`, avoiding binary floating-point rounding.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The MySQL integration tests are skipped unless `MYSQL_INTEGRATION=1` is set with `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, and `MYSQL_DATABASE` pointing at a disposable test database. In CI, run the same command with a MySQL 8.4 service and those environment variables set.

"""FastAPI server for SQL Ledger Studio (MySQL 8.4 Basics, Triggers & Procedures)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import pymysql

import db
from sql_catalog import get_full_catalog

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="SQL Ledger Studio — MySQL 8.4 DBMS Showcase",
    description="Local-only interactive SQL-first Banking & Transaction Ledger. Do not expose this unauthenticated SQL console beyond your own machine.",
    version="1.0.0",
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _sql_literal(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace("'", "''")
    return f"'{escaped}'"


class ConnectRequest(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=3306, ge=1, le=65535)
    user: str = "root"
    password: str = ""
    database: str = "ledger_db"
    save_env: bool = False
    use_saved_password: bool = False


class InitDbRequest(BaseModel):
    # Initialization drops and recreates the ledger tables, so callers must
    # explicitly confirm that existing data in the target database may be lost.
    confirm_reset: bool = False


class SqlExecuteRequest(BaseModel):
    sql: str = Field(..., min_length=1)
    read_only: bool = False


class OpenAccountRequest(BaseModel):
    customer_id: int = Field(..., ge=1)
    branch_id: int = Field(..., ge=1)
    account_type: Literal["SAVINGS", "CHECKING", "FIXED_DEPOSIT"]
    initial_deposit: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)


class TxRequest(BaseModel):
    account_id: int = Field(..., ge=1)
    tx_type: Literal["DEPOSIT", "WITHDRAWAL"]
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    description: str = ""


class TransferRequest(BaseModel):
    from_account_id: int = Field(..., ge=1)
    to_account_id: int = Field(..., ge=1)
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    note: str = ""


class InterestRequest(BaseModel):
    bonus_rate: Decimal = Field(default=Decimal("0.50"), ge=0, le=10, max_digits=5, decimal_places=2)


class StatementRequest(BaseModel):
    account_id: int = Field(..., ge=1)
    limit: int = Field(default=25, ge=1, le=200)


class AccountStatusRequest(BaseModel):
    acct_status: Literal["ACTIVE", "FROZEN", "CLOSED"]


class AlertStatusRequest(BaseModel):
    alert_status: Literal["OPEN", "REVIEWED", "DISMISSED"]


class CreateCustomerRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=120)
    phone: str = Field(..., min_length=5, max_length=20)
    city: str = Field(..., min_length=2, max_length=60)
    kyc_status: Literal["VERIFIED", "PENDING", "REJECTED"] = "PENDING"
    risk_tier: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"


@app.get("/", include_in_schema=False)
def serve_home() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend index.html not found.")
    return FileResponse(index_path)


@app.get("/api/status")
def api_status() -> dict:
    cfg = db.get_config()
    try:
        conn_info = db.test_connection()
        return {"config": cfg.safe_dict(), **conn_info, "error": None}
    except pymysql.MySQLError as exc:
        errno = exc.args[0] if len(exc.args) > 0 else None
        msg = exc.args[1] if len(exc.args) > 1 else str(exc)
        return {
            "config": cfg.safe_dict(),
            "connected": False,
            "mysql_version": None,
            "database": cfg.database,
            "db_exists": False,
            "schema_ready": False,
            "counts": {"tables": 0, "views": 0, "triggers": 0, "procedures": 0},
            "error": {"errno": errno, "message": str(msg)},
        }


@app.post("/api/connect")
def api_connect(req: ConnectRequest) -> dict:
    effective_password = (
        db.get_config().password
        if req.use_saved_password and req.password == ""
        else req.password
    )
    try:
        clean_db = db.validate_database_name(req.database)
        info = db.test_connection(
            host=req.host,
            port=req.port,
            user=req.user,
            password=effective_password,
            database=clean_db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except pymysql.MySQLError as exc:
        errno = exc.args[0] if len(exc.args) > 0 else None
        msg = exc.args[1] if len(exc.args) > 1 else str(exc)
        raise HTTPException(status_code=400, detail=f"MySQL connection failed ({errno}): {msg}") from exc

    cfg = db.update_config(
        host=req.host,
        port=req.port,
        user=req.user,
        password=effective_password,
        database=clean_db,
        save_env=req.save_env,
    )
    return {"ok": True, "config": cfg.safe_dict(), **info}


@app.post("/api/init-db")
def api_init_db(req: InitDbRequest | None = None) -> dict:
    if req is None or not req.confirm_reset:
        raise HTTPException(
            status_code=400,
            detail=(
                "Database initialization drops and recreates the ledger tables. "
                "Resend with confirm_reset=true only if existing data in the "
                "target database may be deleted."
            ),
        )
    try:
        return db.initialize_database()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except pymysql.MySQLError as exc:
        errno = exc.args[0] if len(exc.args) > 0 else None
        msg = exc.args[1] if len(exc.args) > 1 else str(exc)
        raise HTTPException(status_code=400, detail=f"Database initialization failed ({errno}): {msg}") from exc


@app.get("/api/catalog")
def api_catalog() -> dict:
    return get_full_catalog(database_name=db.get_config().database)


@app.get("/api/dashboard")
def api_dashboard() -> dict:
    try:
        return db.fetch_dashboard_snapshot()
    except pymysql.MySQLError as exc:
        errno = exc.args[0] if len(exc.args) > 0 else None
        msg = exc.args[1] if len(exc.args) > 1 else str(exc)
        raise HTTPException(status_code=400, detail=f"Failed to query dashboard ({errno}): {msg}") from exc


@app.post("/api/sql/execute")
def api_sql_execute(req: SqlExecuteRequest) -> dict:
    return db.run_sql_console(req.sql, read_only=req.read_only)


@app.post("/api/procedures/open-account")
def api_open_account(req: OpenAccountRequest) -> dict:
    display_sql = (
        f"CALL sp_open_account({req.customer_id}, {req.branch_id}, "
        f"{_sql_literal(req.account_type)}, {req.initial_deposit:.2f}, "
        "@new_account_id, @account_no, @status_msg);\n"
        "SELECT @new_account_id AS new_account_id, @account_no AS account_no, @status_msg AS status_msg;"
    )
    return db.run_tracked_call(
        "CALL sp_open_account(%s, %s, %s, %s, @new_account_id, @account_no, @status_msg)",
        (req.customer_id, req.branch_id, req.account_type, req.initial_deposit),
        out_select_sql=(
            "SELECT @new_account_id AS new_account_id, "
            "@account_no AS account_no, @status_msg AS status_msg"
        ),
        display_sql=display_sql,
        procedure_name="sp_open_account",
        triggers_expected=["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
    )


@app.post("/api/procedures/tx")
def api_tx(req: TxRequest) -> dict:
    display_sql = (
        f"CALL sp_deposit_or_withdraw({req.account_id}, {_sql_literal(req.tx_type)}, "
        f"{req.amount:.2f}, {_sql_literal(req.description)}, @tx_id, @new_balance);\n"
        "SELECT @tx_id AS tx_id, @new_balance AS new_balance;"
    )
    return db.run_tracked_call(
        "CALL sp_deposit_or_withdraw(%s, %s, %s, %s, @tx_id, @new_balance)",
        (req.account_id, req.tx_type, req.amount, req.description),
        out_select_sql="SELECT @tx_id AS tx_id, @new_balance AS new_balance",
        display_sql=display_sql,
        procedure_name="sp_deposit_or_withdraw",
        triggers_expected=["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
    )


@app.post("/api/procedures/transfer")
def api_transfer(req: TransferRequest) -> dict:
    display_sql = (
        f"CALL sp_transfer_funds({req.from_account_id}, {req.to_account_id}, "
        f"{req.amount:.2f}, {_sql_literal(req.note)}, @tx_ref, @status_msg);\n"
        "SELECT @tx_ref AS tx_ref, @status_msg AS status_msg;"
    )
    return db.run_tracked_call(
        "CALL sp_transfer_funds(%s, %s, %s, %s, @tx_ref, @status_msg)",
        (req.from_account_id, req.to_account_id, req.amount, req.note),
        out_select_sql="SELECT @tx_ref AS tx_ref, @status_msg AS status_msg",
        display_sql=display_sql,
        procedure_name="sp_transfer_funds",
        triggers_expected=["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
    )


@app.post("/api/procedures/interest")
def api_interest(req: InterestRequest) -> dict:
    display_sql = (
        f"CALL sp_apply_monthly_interest({req.bonus_rate:.2f}, @accounts_credited, @total_interest);\n"
        "SELECT @accounts_credited AS accounts_credited, @total_interest AS total_interest;"
    )
    return db.run_tracked_call(
        "CALL sp_apply_monthly_interest(%s, @accounts_credited, @total_interest)",
        (req.bonus_rate,),
        out_select_sql=(
            "SELECT @accounts_credited AS accounts_credited, @total_interest AS total_interest"
        ),
        display_sql=display_sql,
        procedure_name="sp_apply_monthly_interest",
        triggers_expected=["trg_before_tx_validate", "trg_after_tx_sync_and_audit"],
    )


@app.post("/api/procedures/statement")
def api_statement(req: StatementRequest) -> dict:
    display_sql = f"CALL sp_get_account_statement({req.account_id}, {req.limit});"
    return db.run_tracked_call(
        "CALL sp_get_account_statement(%s, %s)",
        (req.account_id, req.limit),
        display_sql=display_sql,
        procedure_name="sp_get_account_statement",
        triggers_expected=[],
    )


@app.post("/api/accounts/{account_id}/status")
def api_account_status(account_id: int, req: AccountStatusRequest) -> dict:
    display_sql = (
        f"UPDATE accounts\n"
        f"SET acct_status = {_sql_literal(req.acct_status)}\n"
        f"WHERE account_id = {account_id};"
    )
    return db.run_tracked_call(
        "UPDATE accounts SET acct_status = %s WHERE account_id = %s",
        (req.acct_status, account_id),
        display_sql=display_sql,
        procedure_name=None,
        triggers_expected=[
            "trg_before_account_update_guard",
            "trg_after_account_status_audit",
        ],
    )


@app.post("/api/fraud-alerts/{alert_id}/status")
def api_fraud_alert_status(alert_id: int, req: AlertStatusRequest) -> dict:
    display_sql = (
        f"UPDATE fraud_alerts\n"
        f"SET alert_status = {_sql_literal(req.alert_status)}\n"
        f"WHERE alert_id = {alert_id};"
    )
    return db.run_tracked_call(
        "UPDATE fraud_alerts SET alert_status = %s WHERE alert_id = %s",
        (req.alert_status, alert_id),
        display_sql=display_sql,
        procedure_name=None,
        triggers_expected=[],
    )


@app.post("/api/customers")
def api_create_customer(req: CreateCustomerRequest) -> dict:
    display_sql = (
        "INSERT INTO customers (full_name, email, phone, city, kyc_status, risk_tier)\n"
        f"VALUES ({_sql_literal(req.full_name)}, {_sql_literal(req.email)}, "
        f"{_sql_literal(req.phone)}, {_sql_literal(req.city)}, "
        f"{_sql_literal(req.kyc_status)}, {_sql_literal(req.risk_tier)});"
    )
    return db.run_tracked_call(
        "INSERT INTO customers (full_name, email, phone, city, kyc_status, risk_tier) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (req.full_name, req.email, req.phone, req.city, req.kyc_status, req.risk_tier),
        display_sql=display_sql,
        procedure_name=None,
        triggers_expected=[],
    )


@app.delete("/api/customers/{customer_id}")
def api_delete_customer(customer_id: int) -> dict:
    display_sql = f"DELETE FROM customers WHERE customer_id = {customer_id};"
    return db.run_tracked_call(
        "DELETE FROM customers WHERE customer_id = %s",
        (customer_id,),
        display_sql=display_sql,
        procedure_name=None,
        triggers_expected=["trg_before_customer_delete_guard"],
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=False)

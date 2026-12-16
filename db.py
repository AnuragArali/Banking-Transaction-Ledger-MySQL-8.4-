"""MySQL 8.4 connection manager, schema initializer, and SQL telemetry runner."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, datetime
from decimal import Decimal
import os
from pathlib import Path
import re
import time
from typing import Any

from dotenv import load_dotenv
import pymysql
from pymysql.cursors import DictCursor

from sql_parser import split_mysql_script, strip_sql_comments

BASE_DIR = Path(__file__).resolve().parent
SQL_DIR = BASE_DIR / "sql"
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)

SQL_INIT_FILES = [
    ("01_schema.sql", "Tables, Primary/Foreign Keys & Check Constraints"),
    ("02_triggers.sql", "5 Production Triggers (BEFORE/AFTER INSERT, UPDATE, DELETE)"),
    ("03_procedures.sql", "5 Stored Procedures (ACID Transactions, Cursors & Handlers)"),
    ("04_views_and_basics.sql", "3 SQL Views for Portfolio, Branches & Ledger"),
    ("05_seed_data.sql", "Initial Seed Data Executed Through Procedures & Triggers"),
]

BLOCKED_GLOBAL_PREFIXES = (
    "SHUTDOWN",
    "GRANT ",
    "REVOKE ",
    "CREATE USER",
    "DROP USER",
    "ALTER USER",
    "DROP DATABASE",
)

READ_ONLY_PREFIXES = ("SELECT", "WITH", "SHOW", "DESCRIBE", "DESC", "EXPLAIN")
_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
_READ_ONLY_FORBIDDEN_RE = re.compile(
    r"\bINTO\s+(?:OUTFILE|DUMPFILE)\b|\)\s*(?:INSERT|UPDATE|DELETE|REPLACE)\b"
)


def validate_database_name(database: str) -> str:
    """Validate and return a safe MySQL schema identifier."""
    cleaned = database.strip() or "ledger_db"
    if not _DB_NAME_RE.match(cleaned):
        raise ValueError(
            "Database name must be 1-64 characters using only letters, digits, and underscores."
        )
    return cleaned


def _format_env_line(key: str, val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return f'{key}="{escaped}"'


def _is_read_only_statement(normalized_sql: str) -> bool:
    if not any(normalized_sql.startswith(prefix) for prefix in READ_ONLY_PREFIXES):
        return False
    return _READ_ONLY_FORBIDDEN_RE.search(normalized_sql) is None


@dataclass
class MySQLConfig:
    host: str = os.getenv("MYSQL_HOST", "127.0.0.1")
    port: int = int(os.getenv("MYSQL_PORT", "3306"))
    user: str = os.getenv("MYSQL_USER", "root")
    password: str = os.getenv("MYSQL_PASSWORD", "")
    database: str = os.getenv("MYSQL_DATABASE", "ledger_db")
    configured: bool = bool(os.getenv("MYSQL_USER") and os.getenv("MYSQL_PASSWORD") is not None and ENV_FILE.exists())

    def safe_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("password", None)
        data["has_password"] = bool(self.password)
        return data


_config = MySQLConfig()


def get_config() -> MySQLConfig:
    return _config


def update_config(
    *,
    host: str,
    port: int,
    user: str,
    password: str,
    database: str = "ledger_db",
    save_env: bool = False,
) -> MySQLConfig:
    global _config
    clean_db = validate_database_name(database)
    _config = MySQLConfig(
        host=host.strip() or "127.0.0.1",
        port=int(port),
        user=user.strip() or "root",
        password=password,
        database=clean_db,
        configured=True,
    )
    if save_env:
        lines = [
            _format_env_line("MYSQL_HOST", _config.host),
            _format_env_line("MYSQL_PORT", str(_config.port)),
            _format_env_line("MYSQL_USER", _config.user),
            _format_env_line("MYSQL_PASSWORD", _config.password),
            _format_env_line("MYSQL_DATABASE", _config.database),
        ]
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _config


def _serialize_value(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, (datetime, date)):
        return val.isoformat(sep=" ") if isinstance(val, datetime) else val.isoformat()
    if isinstance(val, (bytes, bytearray)):
        return val.decode("utf-8", errors="replace")
    return val


def serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: _serialize_value(v) for k, v in row.items()} for row in rows]


def _connect(use_database: bool = True) -> pymysql.connections.Connection:
    kwargs: dict[str, Any] = {
        "host": _config.host,
        "port": _config.port,
        "user": _config.user,
        "password": _config.password,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": True,
        "connect_timeout": 5,
    }
    if use_database and _config.database:
        kwargs["database"] = _config.database
    return pymysql.connect(**kwargs)


def test_connection(
    *,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
    database: str | None = None,
) -> dict[str, Any]:
    """Test MySQL server connectivity and check whether ledger_db schema is initialized."""
    h = host if host is not None else _config.host
    p = int(port if port is not None else _config.port)
    u = user if user is not None else _config.user
    pw = password if password is not None else _config.password
    db_name = validate_database_name(database if database is not None else _config.database)

    conn = pymysql.connect(
        host=h,
        port=p,
        user=u,
        password=pw,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=True,
        connect_timeout=5,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION() AS version")
            ver_row = cur.fetchone() or {}
            cur.execute("SHOW DATABASES LIKE %s", (db_name,))
            db_exists = cur.fetchone() is not None

            tables_count = 0
            triggers_count = 0
            procedures_count = 0
            views_count = 0
            if db_exists:
                cur.execute(
                    "SELECT table_type AS table_type, COUNT(*) AS cnt FROM information_schema.tables "
                    "WHERE table_schema = %s GROUP BY table_type",
                    (db_name,),
                )
                for row in cur.fetchall():
                    t_type = row.get("table_type") or row.get("TABLE_TYPE")
                    cnt = int(row.get("cnt") or row.get("CNT") or 0)
                    if t_type == "BASE TABLE":
                        tables_count = cnt
                    elif t_type == "VIEW":
                        views_count = cnt

                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM information_schema.triggers WHERE trigger_schema = %s",
                    (db_name,),
                )
                triggers_count = int((cur.fetchone() or {}).get("cnt", 0))

                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM information_schema.routines "
                    "WHERE routine_schema = %s AND routine_type = 'PROCEDURE'",
                    (db_name,),
                )
                procedures_count = int((cur.fetchone() or {}).get("cnt", 0))

            schema_ready = (
                db_exists
                and tables_count >= 6
                and triggers_count >= 5
                and procedures_count >= 5
                and views_count >= 3
            )
            return {
                "connected": True,
                "mysql_version": ver_row.get("version", "Unknown"),
                "database": db_name,
                "db_exists": db_exists,
                "schema_ready": schema_ready,
                "counts": {
                    "tables": tables_count,
                    "views": views_count,
                    "triggers": triggers_count,
                    "procedures": procedures_count,
                },
            }
    finally:
        conn.close()


def _rewrite_target_database(stmt: str, target_db: str) -> str:
    """Rewrite default ledger_db schema creation/selection statements when using a custom DB name."""
    if target_db == "ledger_db":
        return stmt
    quoted = f"`{target_db}`"
    stmt = re.sub(
        r"\bCREATE\s+DATABASE\s+IF\s+NOT\s+EXISTS\s+ledger_db\b",
        f"CREATE DATABASE IF NOT EXISTS {quoted}",
        stmt,
        flags=re.IGNORECASE,
    )
    stmt = re.sub(
        r"\bUSE\s+ledger_db\b",
        f"USE {quoted}",
        stmt,
        flags=re.IGNORECASE,
    )
    return stmt


def initialize_database() -> dict[str, Any]:
    """Execute all 01..05 SQL scripts sequentially to build schema, triggers, procedures, views, and seed."""
    started = time.perf_counter()
    steps: list[dict[str, Any]] = []
    target_db = validate_database_name(_config.database)

    conn = _connect(use_database=False)
    try:
        with conn.cursor() as cur:
            for filename, label in SQL_INIT_FILES:
                file_path = SQL_DIR / filename
                if not file_path.exists():
                    raise FileNotFoundError(f"Missing SQL script: {file_path}")
                raw_sql = file_path.read_text(encoding="utf-8")
                stmts = split_mysql_script(raw_sql)
                file_start = time.perf_counter()
                for stmt in stmts:
                    cur.execute(_rewrite_target_database(stmt, target_db))
                    while cur.nextset():
                        pass
                steps.append(
                    {
                        "file": filename,
                        "label": label,
                        "statements": len(stmts),
                        "duration_ms": round((time.perf_counter() - file_start) * 1000, 2),
                    }
                )
    finally:
        conn.close()

    status = test_connection()
    return {
        "ok": True,
        "total_duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "steps": steps,
        "status": status,
    }


def _snapshot_telemetry_cursors(cur: DictCursor) -> tuple[int, int]:
    try:
        cur.execute("SELECT COALESCE(MAX(audit_id), 0) AS max_id FROM audit_log")
        prev_audit = int((cur.fetchone() or {}).get("max_id", 0))
        cur.execute("SELECT COALESCE(MAX(alert_id), 0) AS max_id FROM fraud_alerts")
        prev_alert = int((cur.fetchone() or {}).get("max_id", 0))
        return prev_audit, prev_alert
    except pymysql.MySQLError:
        return 0, 0


def _collect_telemetry_deltas(
    cur: DictCursor, prev_audit: int, prev_alert: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        cur.execute(
            "SELECT audit_id, table_name, record_id, action_type, trigger_name, "
            "event_summary, old_value, new_value, created_at "
            "FROM audit_log WHERE audit_id > %s ORDER BY audit_id ASC",
            (prev_audit,),
        )
        new_audits = serialize_rows(cur.fetchall())

        cur.execute(
            "SELECT alert_id, tx_id, account_id, alert_type, severity, amount, "
            "alert_status, trigger_name, created_at "
            "FROM fraud_alerts WHERE alert_id > %s ORDER BY alert_id ASC",
            (prev_alert,),
        )
        new_alerts = serialize_rows(cur.fetchall())
        return new_audits, new_alerts
    except pymysql.MySQLError:
        return [], []


def _format_mysql_error(exc: pymysql.MySQLError) -> dict[str, Any]:
    errno = exc.args[0] if len(exc.args) > 0 else None
    msg = exc.args[1] if len(exc.args) > 1 else str(exc)
    sql_state = "45000" if errno == 1644 else None
    return {
        "errno": errno,
        "sql_state": sql_state,
        "message": str(msg),
        "blocked_by_trigger_or_proc": errno == 1644,
    }


def _drain_result_sets(cur: DictCursor) -> list[dict[str, Any]]:
    result_sets: list[dict[str, Any]] = []
    while True:
        if cur.description:
            columns = [desc[0] for desc in cur.description]
            rows = serialize_rows(cur.fetchall())
            result_sets.append(
                {
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                }
            )
        if not cur.nextset():
            break
    return result_sets


def run_sql_console(sql_text: str, *, read_only: bool = False) -> dict[str, Any]:
    """Execute one or more SQL statements on a single MySQL session with full telemetry."""
    stmts = split_mysql_script(sql_text)
    if not stmts:
        return {
            "ok": False,
            "executed_sql": sql_text.strip(),
            "error": {"message": "No executable SQL statement provided."},
        }

    for stmt in stmts:
        normalized = " ".join(strip_sql_comments(stmt).upper().split())
        if any(normalized.startswith(prefix) for prefix in BLOCKED_GLOBAL_PREFIXES):
            return {
                "ok": False,
                "executed_sql": stmt,
                "error": {
                    "message": "Server-level administrative commands (DROP DATABASE, USER/GRANT, SHUTDOWN) are blocked in the studio console."
                },
            }
        if read_only and not _is_read_only_statement(normalized):
            return {
                "ok": False,
                "executed_sql": stmt,
                "error": {
                    "message": "Read-Only Mode is active. Disable Read-Only Mode to execute INSERT, UPDATE, DELETE, or CALL statements."
                },
            }

    conn: pymysql.connections.Connection | None = None
    prev_audit = 0
    prev_alert = 0
    started = time.perf_counter()
    try:
        conn = _connect(use_database=True)
        with conn.cursor() as cur:
            prev_audit, prev_alert = _snapshot_telemetry_cursors(cur)
            statement_results: list[dict[str, Any]] = []
            total_affected = 0

            for idx, stmt in enumerate(stmts, start=1):
                cur.execute(stmt)
                affected = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
                total_affected += affected
                rsets = _drain_result_sets(cur)
                statement_results.append(
                    {
                        "index": idx,
                        "sql": stmt,
                        "affected_rows": affected,
                        "result_sets": rsets,
                    }
                )

            new_audits, new_alerts = _collect_telemetry_deltas(cur, prev_audit, prev_alert)
            return {
                "ok": True,
                "executed_sql": sql_text.strip(),
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "statement_count": len(stmts),
                "total_affected_rows": total_affected,
                "statements": statement_results,
                "triggers_fired": new_audits,
                "alerts_triggered": new_alerts,
            }
    except pymysql.MySQLError as exc:
        new_audits: list[dict[str, Any]] = []
        new_alerts: list[dict[str, Any]] = []
        if conn is not None:
            with conn.cursor() as err_cur:
                new_audits, new_alerts = _collect_telemetry_deltas(err_cur, prev_audit, prev_alert)
        return {
            "ok": False,
            "executed_sql": sql_text.strip(),
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": _format_mysql_error(exc),
            "triggers_fired": new_audits,
            "alerts_triggered": new_alerts,
        }
    finally:
        if conn is not None:
            conn.close()


def run_tracked_call(
    call_sql: str,
    params: tuple[Any, ...],
    *,
    out_select_sql: str | None = None,
    display_sql: str,
    procedure_name: str | None = None,
    triggers_expected: list[str] | None = None,
) -> dict[str, Any]:
    """Execute a stored procedure CALL or tracked DML statement with SQL telemetry."""
    conn: pymysql.connections.Connection | None = None
    started = time.perf_counter()
    try:
        conn = _connect(use_database=True)
        with conn.cursor() as cur:
            prev_audit, prev_alert = _snapshot_telemetry_cursors(cur)
            cur.execute(call_sql, params)
            affected = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            result_sets = _drain_result_sets(cur)

            out_values: dict[str, Any] = {}
            if out_select_sql:
                cur.execute(out_select_sql)
                row = cur.fetchone() or {}
                out_values = {k: _serialize_value(v) for k, v in row.items()}

            new_audits, new_alerts = _collect_telemetry_deltas(cur, prev_audit, prev_alert)
            return {
                "ok": True,
                "executed_sql": display_sql,
                "procedure_name": procedure_name,
                "triggers_expected": triggers_expected or [],
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "affected_rows": affected,
                "out_params": out_values,
                "result_sets": result_sets,
                "triggers_fired": new_audits,
                "alerts_triggered": new_alerts,
            }
    except pymysql.MySQLError as exc:
        return {
            "ok": False,
            "executed_sql": display_sql,
            "procedure_name": procedure_name,
            "triggers_expected": triggers_expected or [],
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": _format_mysql_error(exc),
            "triggers_fired": [],
            "alerts_triggered": [],
        }
    finally:
        if conn is not None:
            conn.close()


def fetch_dashboard_snapshot() -> dict[str, Any]:
    """Fetch live portfolio, branches, customers, ledger, triggers, procedures, and alerts."""
    conn = _connect(use_database=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM v_account_portfolio ORDER BY account_id ASC")
            accounts = serialize_rows(cur.fetchall())

            cur.execute("SELECT * FROM v_branch_summary ORDER BY branch_id ASC")
            branches = serialize_rows(cur.fetchall())

            cur.execute(
                "SELECT c.*, COUNT(a.account_id) AS account_count "
                "FROM customers c LEFT JOIN accounts a ON a.customer_id = c.customer_id "
                "GROUP BY c.customer_id ORDER BY c.customer_id ASC"
            )
            customers = serialize_rows(cur.fetchall())

            cur.execute("SELECT * FROM v_transaction_ledger ORDER BY tx_id DESC LIMIT 40")
            transactions = serialize_rows(cur.fetchall())

            cur.execute("SELECT * FROM audit_log ORDER BY audit_id DESC LIMIT 40")
            audit_log = serialize_rows(cur.fetchall())

            cur.execute(
                "SELECT f.*, a.account_no "
                "FROM fraud_alerts f INNER JOIN accounts a ON a.account_id = f.account_id "
                "ORDER BY f.alert_id DESC LIMIT 20"
            )
            fraud_alerts = serialize_rows(cur.fetchall())

            cur.execute("SELECT COUNT(*) AS cnt FROM transactions")
            total_transactions = int((cur.fetchone() or {}).get("cnt", len(transactions)))

            cur.execute("SELECT COUNT(*) AS cnt FROM audit_log")
            total_audit_events = int((cur.fetchone() or {}).get("cnt", len(audit_log)))

            cur.execute("SELECT COUNT(*) AS cnt FROM fraud_alerts WHERE alert_status = 'OPEN'")
            open_alerts = int((cur.fetchone() or {}).get("cnt", 0))

            cur.execute("SHOW TRIGGERS FROM `" + _config.database.replace("`", "") + "`")
            live_triggers = serialize_rows(cur.fetchall())

            cur.execute(
                "SHOW PROCEDURE STATUS WHERE Db = %s",
                (_config.database,),
            )
            live_procedures = serialize_rows(cur.fetchall())

            total_deposits = round(sum(float(a["balance"]) for a in accounts), 2)
            active_accounts = sum(1 for a in accounts if a["acct_status"] == "ACTIVE")
            frozen_accounts = sum(1 for a in accounts if a["acct_status"] == "FROZEN")

            return {
                "summary": {
                    "total_deposits": total_deposits,
                    "total_accounts": len(accounts),
                    "active_accounts": active_accounts,
                    "frozen_accounts": frozen_accounts,
                    "total_customers": len(customers),
                    "total_transactions": total_transactions,
                    "audit_events": total_audit_events,
                    "open_alerts": open_alerts,
                },
                "accounts": accounts,
                "branches": branches,
                "customers": customers,
                "transactions": transactions,
                "audit_log": audit_log,
                "fraud_alerts": fraud_alerts,
                "live_triggers": live_triggers,
                "live_procedures": live_procedures,
            }
    finally:
        conn.close()

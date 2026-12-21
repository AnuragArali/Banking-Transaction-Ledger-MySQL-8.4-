"""Tests for SQL parser, catalog extraction, and FastAPI studio endpoints."""

from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as studio_app
from sql_catalog import get_full_catalog
from sql_parser import split_mysql_script, strip_sql_comments

SQL_DIR = ROOT / "sql"
client = TestClient(studio_app.app)


def test_split_mysql_script_handles_delimiter_and_quotes() -> None:
    sample = """
    -- Leading comment
    SELECT 'a;b//c' AS txt;
    DELIMITER //
    CREATE PROCEDURE demo_p()
    BEGIN
        SELECT 'inside;proc';
    END //
    DELIMITER ;
    -- Trailing comment only
    """
    stmts = split_mysql_script(sample)
    assert len(stmts) == 2
    assert "SELECT 'a;b//c' AS txt" in stmts[0]
    assert stmts[1].startswith("CREATE PROCEDURE demo_p()")
    assert "DELIMITER" not in stmts[1].upper()


def test_real_sql_files_parse_cleanly() -> None:
    triggers_sql = (SQL_DIR / "02_triggers.sql").read_text(encoding="utf-8")
    trigger_stmts = split_mysql_script(triggers_sql)
    create_triggers = [s for s in trigger_stmts if "CREATE TRIGGER" in s.upper()]
    assert len(create_triggers) == 5

    procs_sql = (SQL_DIR / "03_procedures.sql").read_text(encoding="utf-8")
    proc_stmts = split_mysql_script(procs_sql)
    create_procs = [s for s in proc_stmts if "CREATE PROCEDURE" in s.upper()]
    assert len(create_procs) == 5

    for name in ("01_schema.sql", "04_views_and_basics.sql", "05_seed_data.sql"):
        stmts = split_mysql_script((SQL_DIR / name).read_text(encoding="utf-8"))
        assert len(stmts) >= 3


def test_catalog_syncs_with_sql_files() -> None:
    catalog = get_full_catalog()
    assert len(catalog["basics_queries"]) >= 8
    assert len(catalog["triggers"]) == 5
    assert len(catalog["procedures"]) == 5
    for trg in catalog["triggers"]:
        assert trg["where_used"]
        assert trg["sql_definition"].upper().startswith("CREATE TRIGGER")
        assert trg["name"] in trg["sql_definition"]
    for proc in catalog["procedures"]:
        assert proc["where_used"]
        assert proc["sql_definition"].upper().startswith("CREATE PROCEDURE")
        assert proc["name"] in proc["sql_definition"]


def test_static_and_catalog_routes() -> None:
    home = client.get("/")
    assert home.status_code == 200
    assert "SQL Ledger Studio" in home.text

    cat = client.get("/api/catalog")
    assert cat.status_code == 200
    data = cat.json()
    assert len(data["triggers"]) == 5
    assert len(data["procedures"]) == 5


def test_sql_console_safety_guards() -> None:
    blocked = client.post("/api/sql/execute", json={"sql": "DROP DATABASE ledger_db;"})
    assert blocked.status_code == 200
    assert blocked.json()["ok"] is False
    assert "blocked" in blocked.json()["error"]["message"].lower()

    commented_blocked = client.post(
        "/api/sql/execute",
        json={"sql": "-- sneak past\nDROP DATABASE ledger_db;"},
    )
    assert commented_blocked.status_code == 200
    assert commented_blocked.json()["ok"] is False
    assert "blocked" in commented_blocked.json()["error"]["message"].lower()

    ro = client.post(
        "/api/sql/execute",
        json={"sql": "-- comment\nDELETE FROM customers WHERE customer_id = 1;", "read_only": True},
    )
    assert ro.status_code == 200
    assert ro.json()["ok"] is False
    assert "read-only" in ro.json()["error"]["message"].lower()


def test_status_never_crashes_without_mysql_creds() -> None:
    res = client.get("/api/status")
    assert res.status_code == 200
    body = res.json()
    assert "connected" in body
    assert "config" in body
    assert "password" not in body["config"]


def test_procedure_and_dml_endpoints_payload_mapping(monkeypatch) -> None:
    captured = []

    def fake_tracked_call(call_sql, params, **kwargs):
        captured.append((call_sql, params, kwargs))
        return {
            "ok": True,
            "executed_sql": kwargs["display_sql"],
            "procedure_name": kwargs.get("procedure_name"),
            "triggers_expected": kwargs.get("triggers_expected", []),
            "duration_ms": 1.2,
            "affected_rows": 1,
            "out_params": {},
            "result_sets": [],
            "triggers_fired": [],
            "alerts_triggered": [],
        }

    monkeypatch.setattr(studio_app.db, "run_tracked_call", fake_tracked_call)

    r1 = client.post(
        "/api/procedures/open-account",
        json={"customer_id": 1, "branch_id": 1, "account_type": "SAVINGS", "initial_deposit": 5000},
    )
    assert r1.status_code == 200
    assert "sp_open_account" in r1.json()["executed_sql"]

    r2 = client.post(
        "/api/procedures/tx",
        json={"account_id": 1, "tx_type": "DEPOSIT", "amount": 2500, "description": "Paycheck's test"},
    )
    assert r2.status_code == 200
    assert "Paycheck''s test" in r2.json()["executed_sql"]

    r3 = client.post(
        "/api/procedures/transfer",
        json={"from_account_id": 1, "to_account_id": 3, "amount": 1500, "note": "Rent"},
    )
    assert r3.status_code == 200
    assert r3.json()["procedure_name"] == "sp_transfer_funds"

    r4 = client.post("/api/procedures/interest", json={"bonus_rate": 0.5})
    assert r4.status_code == 200
    assert r4.json()["procedure_name"] == "sp_apply_monthly_interest"

    r5 = client.post("/api/procedures/statement", json={"account_id": 1, "limit": 20})
    assert r5.status_code == 200
    assert r5.json()["procedure_name"] == "sp_get_account_statement"

    r6 = client.post("/api/accounts/5/status", json={"acct_status": "ACTIVE"})
    assert r6.status_code == 200
    assert "UPDATE accounts" in r6.json()["executed_sql"]

    r7 = client.post(
        "/api/customers",
        json={"full_name": "Meera Joshi", "email": "meera@example.com", "phone": "+91-9000011111", "city": "Pune"},
    )
    assert r7.status_code == 200
    assert "INSERT INTO customers" in r7.json()["executed_sql"]

    r8 = client.delete("/api/customers/6")
    assert r8.status_code == 200
    assert "DELETE FROM customers WHERE customer_id = 6;" in r8.json()["executed_sql"]

    r9 = client.post("/api/fraud-alerts/1/status", json={"alert_status": "REVIEWED"})
    assert r9.status_code == 200
    assert "UPDATE fraud_alerts" in r9.json()["executed_sql"]
    assert len(captured) == 9


def test_sql_console_and_tracked_call_handle_connection_errors_cleanly(monkeypatch) -> None:
    import pymysql

    def fail_connect(use_database: bool = True):
        raise pymysql.err.OperationalError(1045, "Access denied for user 'root'@'localhost'")

    monkeypatch.setattr(studio_app.db, "_connect", fail_connect)

    res_sql = client.post("/api/sql/execute", json={"sql": "SELECT 1;"})
    assert res_sql.status_code == 200
    body_sql = res_sql.json()
    assert body_sql["ok"] is False
    assert body_sql["error"]["errno"] == 1045

    res_proc = client.post("/api/procedures/interest", json={"bonus_rate": 0.5})
    assert res_proc.status_code == 200
    body_proc = res_proc.json()
    assert body_proc["ok"] is False
    assert body_proc["error"]["errno"] == 1045


def test_read_only_blocks_mutating_cte_and_outfile() -> None:
    r1 = client.post(
        "/api/sql/execute",
        json={"sql": "WITH x AS (SELECT 1) DELETE FROM customers WHERE customer_id = 1;", "read_only": True},
    )
    assert r1.status_code == 200
    assert r1.json()["ok"] is False
    assert "read-only" in r1.json()["error"]["message"].lower()

    r2 = client.post(
        "/api/sql/execute",
        json={"sql": "SELECT * FROM customers INTO OUTFILE '/tmp/out.csv';", "read_only": True},
    )
    assert r2.status_code == 200
    assert r2.json()["ok"] is False
    assert "read-only" in r2.json()["error"]["message"].lower()


def test_database_name_validation_and_custom_catalog() -> None:
    bad = client.post(
        "/api/connect",
        json={"host": "127.0.0.1", "port": 3306, "user": "root", "password": "", "database": "bad;db"},
    )
    assert bad.status_code == 400
    assert "database name" in bad.json()["detail"].lower()

    cat = get_full_catalog("custom_bank_db")
    meta_sqls = [q["sql"] for q in cat["basics_queries"] if q["id"].startswith("meta_")]
    assert any("custom_bank_db" in s for s in meta_sqls)

    trg_del = next(t for t in cat["triggers"] if t["name"] == "trg_before_customer_delete_guard")
    stmts = split_mysql_script(trg_del["test_pass_sql"])
    assert len(stmts) == 2
    assert strip_sql_comments(stmts[0]).upper().startswith("INSERT INTO CUSTOMERS")
    assert strip_sql_comments(stmts[1]).upper().startswith("DELETE FROM CUSTOMERS")


def test_test_connection_handles_uppercase_information_schema_keys(monkeypatch) -> None:
    class FakeCursor:
        def __init__(self):
            self._last_sql = ""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=None):
            self._last_sql = sql

        def fetchone(self):
            if "SELECT VERSION()" in self._last_sql:
                return {"version": "8.4.13"}
            if "SHOW DATABASES" in self._last_sql:
                return {"Database (ledger_db)": "ledger_db"}
            if "information_schema.triggers" in self._last_sql:
                return {"cnt": 5}
            if "information_schema.routines" in self._last_sql:
                return {"cnt": 5}
            return {}

        def fetchall(self):
            if "information_schema.tables" in self._last_sql:
                return [
                    {"TABLE_TYPE": "BASE TABLE", "cnt": 6},
                    {"TABLE_TYPE": "VIEW", "cnt": 3},
                ]
            return []

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def close(self):
            pass

    monkeypatch.setattr(studio_app.db.pymysql, "connect", lambda **kwargs: FakeConn())
    info = studio_app.db.test_connection(host="127.0.0.1", port=3306, user="root", password="x", database="ledger_db")
    assert info["schema_ready"] is True
    assert info["counts"] == {"tables": 6, "views": 3, "triggers": 5, "procedures": 5}


def test_init_db_requires_explicit_reset_confirmation(monkeypatch) -> None:
    called = []
    monkeypatch.setattr(
        studio_app.db,
        "initialize_database",
        lambda: called.append(True) or {"ok": True},
    )

    missing = client.post("/api/init-db")
    assert missing.status_code == 400
    assert "confirm_reset=true" in missing.json()["detail"]
    assert called == []

    refused = client.post("/api/init-db", json={"confirm_reset": False})
    assert refused.status_code == 400
    assert called == []

    confirmed = client.post("/api/init-db", json={"confirm_reset": True})
    assert confirmed.status_code == 200
    assert confirmed.json() == {"ok": True}
    assert called == [True]


def test_money_amounts_are_decimal_not_float(monkeypatch) -> None:
    from decimal import Decimal

    captured = {}

    def fake_tracked_call(call_sql, params, **kwargs):
        captured["params"] = params
        return {"ok": True, "executed_sql": kwargs["display_sql"]}

    monkeypatch.setattr(studio_app.db, "run_tracked_call", fake_tracked_call)
    res = client.post(
        "/api/procedures/tx",
        json={
            "account_id": 1,
            "tx_type": "DEPOSIT",
            "amount": "123456789012.34",
            "description": "precision check",
        },
    )
    assert res.status_code == 200
    assert captured["params"][2] == Decimal("123456789012.34")
    assert isinstance(captured["params"][2], Decimal)

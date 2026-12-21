"""Integration tests against a disposable MySQL 8.4 database.

Skipped unless MYSQL_INTEGRATION=1. The configured database is dropped and
reseeded by these tests, so never point them at data you care about.
"""

from decimal import Decimal
import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("MYSQL_INTEGRATION") != "1",
    reason="set MYSQL_INTEGRATION=1 with a disposable MySQL database to run",
)


@pytest.fixture(scope="module")
def ledger_db():
    import db

    db.update_config(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DATABASE", "ledger_db_test"),
        save_env=False,
    )
    result = db.initialize_database()
    assert result["ok"] is True
    assert result["status"]["schema_ready"] is True
    assert result["status"]["counts"] == {
        "tables": 6,
        "views": 3,
        "triggers": 5,
        "procedures": 5,
    }
    return db


def _balance(db, account_id: int) -> Decimal:
    result = db.run_sql_console(
        f"SELECT balance FROM accounts WHERE account_id = {account_id};",
        read_only=True,
    )
    assert result["ok"] is True
    rows = result["statements"][0]["result_sets"][0]["rows"]
    return Decimal(str(rows[0]["balance"]))


def test_seed_balances_and_frozen_account(ledger_db) -> None:
    assert _balance(ledger_db, 1) == Decimal("51500.00")
    assert _balance(ledger_db, 3) == Decimal("36000.00")
    assert _balance(ledger_db, 5) == Decimal("18000.00")


def test_transfer_to_frozen_account_rolls_back(ledger_db) -> None:
    before = _balance(ledger_db, 1)
    result = ledger_db.run_tracked_call(
        "CALL sp_transfer_funds(%s, %s, %s, %s, @tx_ref, @status_msg)",
        (1, 5, Decimal("100.00"), "should roll back"),
        out_select_sql="SELECT @tx_ref AS tx_ref, @status_msg AS status_msg",
        display_sql="CALL sp_transfer_funds(1, 5, 100.00, 'should roll back', @tx_ref, @status_msg);",
        procedure_name="sp_transfer_funds",
    )
    assert result["ok"] is False
    assert _balance(ledger_db, 1) == before
    assert _balance(ledger_db, 5) == Decimal("18000.00")


def test_large_deposit_creates_audit_and_fraud_alert(ledger_db) -> None:
    result = ledger_db.run_tracked_call(
        "CALL sp_deposit_or_withdraw(%s, %s, %s, %s, @tx_id, @new_balance)",
        (1, "DEPOSIT", Decimal("60000.00"), "integration-test large deposit"),
        out_select_sql="SELECT @tx_id AS tx_id, @new_balance AS new_balance",
        display_sql="CALL sp_deposit_or_withdraw(1, 'DEPOSIT', 60000.00, 'integration-test large deposit', @tx_id, @new_balance);",
        procedure_name="sp_deposit_or_withdraw",
    )
    assert result["ok"] is True
    assert result["triggers_fired"]
    assert result["alerts_triggered"]

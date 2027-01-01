"""Run against Postgres. Every test uses its own temporary schema, never real tables."""

import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "api"))
import main  # noqa: E402

REPORT = (ROOT / "samples/week45_report.xml").read_bytes()
DUPLICATE = (ROOT / "samples/week45_duplicate.xml").read_bytes()


@pytest.fixture
def client(monkeypatch, tmp_path):
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
    monkeypatch.setattr(main, "INBOX", tmp_path)
    with psycopg.connect() as conn:
        conn.execute((ROOT / "schema.sql").read_text())
    yield TestClient(main.app)
    monkeypatch.delenv("PGOPTIONS")
    with psycopg.connect(autocommit=True) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def send(client, content, name="report.xml"):
    return client.post("/process-xml", files={"file": (name, content, "text/xml")})


def query(statement):
    with psycopg.connect() as conn:
        return conn.execute(statement).fetchall()


def test_matches_original_november_results(client):
    assert send(client, REPORT).json()["report"]["total_new_loads"] == 6
    second = send(client, DUPLICATE, "week45_duplicate.xml").json()
    assert second["filename"] == "week45_duplicate.xml"
    assert second["report"] == {
        "payroll_period": "2026-W45", "total_new_loads": 1, "total_duplicates": 1,
        "duplicate_load_numbers": ["LD-4501"],
    }
    assert query("SELECT driver_id, total_gross, total_deductions, final_payable "
                 "FROM settlements ORDER BY 1") == [
        ("DRV-001", Decimal("6060.00"), Decimal("425.00"), Decimal("5635.00")),
        ("DRV-002", Decimal("3680.00"), Decimal("400.00"), Decimal("3280.00")),
        ("DRV-003", Decimal("5720.00"), Decimal("850.00"), Decimal("4870.00")),
    ]
    assert query("SELECT details FROM audit_log WHERE action_type = 'DUPLICATE_BLOCKED'") == [
        ("Load LD-4501 already exists with status 'PENDING'. Skipped to prevent double payout.",)
    ]


def test_repeat_within_one_file_and_different_case(client):
    content = DUPLICATE.replace(b"LD-4510", b" ld-4501 ")
    assert send(client, content).json()["report"]["total_duplicates"] == 1
    assert query("SELECT count(*) FROM loads") == [(1,)]


def test_simultaneous_imports_pay_once(client):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: send(client, REPORT).json()["report"], range(8)))
    assert sum(r["total_new_loads"] for r in results) == 6
    assert query("SELECT sum(final_payable) FROM settlements") == [(Decimal("12155.00"),)]


@pytest.mark.parametrize("old,new", [
    (b"<GrossPay>1600.00", b"<GrossPay>abc"),
    (b"<GrossPay>1600.00", b"<GrossPay>NaN"),
    (b"<GrossPay>1600.00", b"<GrossPay>-5"),
    (b"<GrossPay>1600.00", b"<GrossPay>1.005"),
    (b"<GrossPay>1600.00", b"<GrossPay>"),
    (b"2026-11-08", b"08/11/2026"),
    (b"2026-W45", b"W45"),
    (b"</PayrollReport>", b""),
])
def test_invalid_report_imports_nothing(client, tmp_path, old, new):
    content = DUPLICATE.replace(old, new)
    (tmp_path / "bad.xml").write_bytes(content)
    assert send(client, content, "bad.xml").status_code == 422
    assert query("SELECT count(*) FROM loads") == [(0,)]
    assert not (tmp_path / "bad.xml").exists()
    assert len(list((tmp_path / "failed").iterdir())) == 1


def test_entity_expansion_is_rejected(client):
    content = b'<!DOCTYPE x [<!ENTITY a "b">]><PayrollReport>&a;</PayrollReport>'
    assert send(client, content).status_code == 422


def test_approved_settlement_is_not_changed(client):
    send(client, REPORT)
    query("UPDATE settlements SET status = 'APPROVED' RETURNING 1")
    assert send(client, DUPLICATE).status_code == 409
    assert query("SELECT count(*) FROM loads") == [(6,)]
    assert send(client, REPORT).json()["report"]["total_duplicates"] == 6


def test_previous_balance_is_kept(client):
    send(client, REPORT)
    query("UPDATE settlements SET previous_balance = 100 RETURNING 1")
    send(client, DUPLICATE)
    assert query("SELECT final_payable FROM settlements WHERE driver_id = 'DRV-001'") == [
        (Decimal("5735.00"),)
    ]


def test_processed_file_leaves_inbox_but_changed_file_stays(client, tmp_path):
    (tmp_path / "a.xml").write_bytes(REPORT)
    (tmp_path / "b.xml").write_bytes(b"newer version")
    send(client, REPORT, "a.xml")
    send(client, REPORT, "b.xml")
    assert not (tmp_path / "a.xml").exists()
    assert (tmp_path / "b.xml").exists()


def test_path_in_filename_cannot_leave_inbox(client, tmp_path):
    outside = tmp_path.parent / f"{uuid.uuid4().hex}.xml"
    outside.write_bytes(REPORT)
    send(client, REPORT, f"../{outside.name}")
    assert outside.exists()


def test_database_outage_keeps_file(client, tmp_path, monkeypatch):
    (tmp_path / "a.xml").write_bytes(REPORT)
    with monkeypatch.context() as patch:
        patch.setenv("PGPORT", "1")
        assert send(client, REPORT, "a.xml").status_code == 503
        assert client.get("/health").status_code == 503
    assert (tmp_path / "a.xml").exists()

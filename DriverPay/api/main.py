"""DriverPay reconciliation API. Database settings come from the PG* variables."""

import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from fastapi import FastAPI, File, HTTPException, UploadFile

from importer import SettlementClosedError, import_report
from report import ReportError, parse_report

MAX_FILE_BYTES = 5 * 1024 * 1024
INBOX = Path(os.environ.get("INBOX_DIR", "/inbox"))

log = logging.getLogger("uvicorn.error")
app = FastAPI(title="DriverPay reconciliation API")


@app.get("/health")
def health() -> dict:
    try:
        with psycopg.connect(connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError as error:
        raise HTTPException(503, "Database unavailable") from error
    return {"status": "ok"}


@app.post("/process-xml")
def process_xml(file: UploadFile = File(...)) -> dict:
    original_name = re.split(r"[\\/]", file.filename or "")[-1]
    filename = re.sub(r"[^\w.\- ]", "_", original_name)[:255] or "report.xml"
    content = file.file.read(MAX_FILE_BYTES + 1)

    try:
        if len(content) > MAX_FILE_BYTES:
            raise ReportError("The file is larger than 5 MB")
        report = parse_report(content)
        with psycopg.connect(connect_timeout=5) as conn:
            result = import_report(conn, report, filename)
    except (ReportError, SettlementClosedError) as error:
        _move_from_inbox(original_name, filename, content, "failed")
        status = 409 if isinstance(error, SettlementClosedError) else 422
        raise HTTPException(status, str(error)) from error
    except psycopg.OperationalError as error:
        # The file stays in the inbox and is retried on the next run.
        raise HTTPException(503, "Database unavailable") from error

    _move_from_inbox(original_name, filename, content, "processed")
    return {"filename": filename, "report": result}


def _move_from_inbox(original_name: str, filename: str, content: bytes, folder: str) -> None:
    """Move the file out of the inbox so the next scheduled run does not resend it."""
    if original_name in ("", ".", ".."):
        return
    source = INBOX / original_name
    try:
        if not source.is_file():
            return
        with source.open("rb") as stream:
            if stream.read(MAX_FILE_BYTES + 1) != content:
                return  # replaced since n8n read it: leave the new version for the next run
        target = INBOX / folder
        target.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        source.rename(target / f"{stamp}_{filename[-200:]}")
    except OSError:
        log.exception("Could not move %s to %s", filename, folder)

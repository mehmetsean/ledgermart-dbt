import hashlib
import json
from pathlib import Path

SCHEMA = {
    "synthetic": True,
    "tables": {
        "accounts": {
            "description": "Tiny accounts.",
            "columns": [
                {"name": "account_id", "type": "string", "description": "Id."},
                {"name": "account_name", "type": "string", "description": "Name."},
            ],
        },
        "lines": {
            "description": "Tiny lines.",
            "columns": [
                {"name": "line_id", "type": "string", "description": "Id."},
                {"name": "posted", "type": "date", "description": "Date."},
                {"name": "account_id", "type": "string", "description": "Account."},
                {"name": "debit_cents", "type": "integer", "description": "Debit."},
                {"name": "credit_cents", "type": "integer", "description": "Credit."},
                {"name": "memo", "type": "string", "description": "Memo."},
            ],
        },
    },
}

ACCOUNTS = "account_id,account_name\n1000,Cash\n4000,Sales\n6000,Rent\n"

LINES = (
    "line_id,posted,account_id,debit_cents,credit_cents,memo\n"
    "L1,2025-01-05,1000,10050,0,\n"
    "L2,2025-01-05,4000,0,10050,Sale\n"
    "L3,2025-01-31,6000,2500,0,\n"
    "L4,2025-01-31,1000,0,2500,Rent paid\n"
)

ROWS = {"accounts": 3, "lines": 4}
DEBIT_TOTAL = 12550
CREDIT_TOTAL = 12550


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_tiny(folder: Path, lines: str = LINES) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "accounts.csv").write_text(ACCOUNTS, encoding="utf-8")
    (folder / "lines.csv").write_text(lines, encoding="utf-8")
    (folder / "schema.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
    files = {"accounts.csv": sha(ACCOUNTS), "lines.csv": sha(LINES)}
    manifest = {"synthbiz_version": "test", "files": files}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

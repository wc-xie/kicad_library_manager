"""Read-only merging of incremental batch data. Local values always win."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from app.models.component import ComponentRecord

FIELDS = ("manufacturer", "package", "description", "datasheet")


def missing(value: str) -> bool:
    return value.strip().casefold() in {"", "~", "-", "none", "n/a", "null", "unknown"}


def load_details(directory: Path, *, strict: bool = False) -> dict:
    details = {}
    for path in sorted(directory.glob("batch-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for change in data["parts"]:
                key = (change["mpn"], change["number"])
                values = details.setdefault(key, {})
                for field in (*FIELDS, "catalog"):
                    value = change.get(field)
                    if isinstance(value, str) and not missing(value):
                        values.setdefault(field, value)
        except (TypeError, ValueError, OSError, KeyError) as exc:
            if strict:
                raise ValueError(f"Cannot read {path.name}. Check the file and retry.") from exc
            logging.warning("Unreadable batch data %s: %s", path, exc)
    return details


def load_sources(directory: Path) -> dict:
    sources = {}
    for path in sorted(directory.glob("sources-*.json")):
        try:
            for row in json.loads(path.read_text(encoding="utf-8")):
                if all(isinstance(row[k], str) for k in ("mpn", "kind", "source")):
                    sources.setdefault(row["mpn"], {})[row["kind"]] = row["source"]
        except (TypeError, ValueError, OSError, KeyError) as exc:
            logging.warning("Unreadable source record %s: %s", path, exc)
    return sources


def apply_details(record: ComponentRecord, details: dict) -> None:
    number = record.jlc_no.upper().strip()
    if number.isascii() and number.isdigit():
        number = "C" + number
    values = details.get((record.mpn, number), {})
    for key in FIELDS:
        if key in values and missing(getattr(record, key)):
            setattr(record, key, values[key])
    record.catalog = values.get("catalog", "")

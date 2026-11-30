from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone


class Rejected(ValueError):
    pass


class Conflict(Rejected):
    pass


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def decode(raw):
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise Rejected("Duplicate JSON field")
            obj[key] = value
        return obj

    try:
        return json.loads(
            raw.decode("utf-8") if isinstance(raw, bytes) else raw,
            object_pairs_hook=pairs,
            parse_constant=lambda _: (_ for _ in ()).throw(Rejected("Non-finite JSON")),
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise Rejected("Invalid UTF-8 JSON") from exc


def text(value, name, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise Rejected(f"{name} must contain 1–{maximum} characters")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise Rejected(f"{name} contains control characters")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise Rejected(f"{name} contains an invalid Unicode scalar") from exc
    return value.strip()


def key(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value
    ):
        raise Rejected(
            "Request key must be 1–64 ASCII letters, digits, periods, underscores or hyphens"
        )
    return value


def specification(value):
    if not isinstance(value, dict) or set(value) != {"title", "scenario", "target"}:
        raise Rejected("Expected exactly title, scenario and target")
    title = text(value["title"], "Title", 100)
    if value["scenario"] not in (
        "clean",
        "lost-response",
        "receiver-offline",
        "conflicting-pixels",
    ):
        raise Rejected("Unsupported authored scenario")
    if type(value["target"]) is not int or not 1 <= value["target"] <= 12:
        raise Rejected("Target must be a spatial instance number from 1 to 12")
    return {"title": title, "scenario": value["scenario"], "target": value["target"]}


def review(value):
    if not isinstance(value, dict) or set(value) != {
        "revision",
        "classification",
        "note",
    }:
        raise Rejected("Expected revision, classification and note")
    if type(value["revision"]) is not int or not 0 <= value["revision"] < 100:
        raise Rejected("Invalid review revision")
    if value["classification"] not in ("investigating", "explained", "resolved"):
        raise Rejected("Invalid classification")
    return {**value, "note": text(value["note"], "Note", 1200)}

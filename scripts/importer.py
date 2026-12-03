"""Importer for official exports of encrypted products.

Products such as TRAE and Doubao keep local data encrypted, but they offer an
official export. This reusable importer reads an exported JSON / JSONL file,
a folder of them, or a zip archive (in memory, nothing extracted to disk), and
maps the common export shapes onto the unified Conversation model. It is
deliberately permissive about field names so it can be reused across vendors.
"""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from core import parse_ts, stable_id
from models import (COVERAGE_FULL, KIND_TEXT, Message, ROLE_ASSISTANT,
                    ROLE_USER, Conversation)


def import_path(path: str, product: str = "generic") -> list[Conversation]:
    target = Path(path)
    if target.is_dir():
        files = [p for p in target.rglob("*") if p.is_file()]
        return _from_files([(p.name, p.read_bytes()) for p in files], product)
    if target.suffix.lower() == ".zip":
        with zipfile.ZipFile(target) as zf:
            entries = [(n, zf.read(n)) for n in zf.namelist()
                       if not n.endswith("/")]
        return _from_files(entries, product)
    return _from_files(
        [(target.name, target.read_bytes())], product)


def _from_files(entries: list[tuple[str, bytes]], product: str
                ) -> list[Conversation]:
    out: list[Conversation] = []
    for name, raw in entries:
        if not name.lower().endswith((".json", ".jsonl")):
            continue
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            if name.lower().endswith(".jsonl"):
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                loaded = json.loads(text)
                rows = loaded if isinstance(loaded, list) else [loaded]
        except json.JSONDecodeError:
            continue
        out.extend(_rows_to_conversations(rows, product))
    return out


def _rows_to_conversations(rows: list, product: str) -> list[Conversation]:
    conversations = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        # Shape A: an object that already groups messages.
        nested = row.get("messages") or row.get("conversations") or row.get("turns")
        if isinstance(nested, list):
            conversations.append(_build(
                row.get("id") or row.get("topic_id") or str(len(conversations)),
                row.get("title", ""), nested, product))
            continue
        # Shape B: bare message rows; collect them into one conversation.
        conversations.append(_build(
            f"export-{len(conversations)}", "", rows, product))
        break
    return [c for c in conversations if c.messages]


def _build(cid, title, message_rows, product) -> Conversation:
    messages = []
    seq = 0
    for item in message_rows:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or item.get("author") or "").lower()
        content = (item.get("content") or item.get("text")
                   or item.get("message") or "")
        if isinstance(content, list):
            content = " ".join(
                str(b.get("text", "")) for b in content if isinstance(b, dict))
        if role in ("user", "human") and content:
            norm = ROLE_USER
        elif role in ("assistant", "model", "bot") and content:
            norm = ROLE_ASSISTANT
        else:
            continue
        ts = parse_ts(item.get("timestamp") or item.get("ts") or item.get("time"))
        messages.append(Message(
            id=stable_id(product, cid, seq, norm), source=product,
            conversation_id=str(cid), role=norm, text=str(content),
            ts=ts, seq=seq, kind=KIND_TEXT))
        seq += 1
    return Conversation(
        id=str(cid), source=product, title=title or (messages[0].text if messages else ""),
        started_at=messages[0].ts if messages else None,
        last_active=messages[-1].ts if messages else None,
        messages=messages, coverage=COVERAGE_FULL)

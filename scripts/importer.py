"""导入官方导出的 JSON、JSONL 或 ZIP 文件，只解析支持的对话数据。"""
from __future__ import annotations

import json
import warnings
import zipfile
from pathlib import Path
from typing import BinaryIO, Iterable

from core import parse_ts, stable_id
from models import (COVERAGE_FULL, KIND_TEXT, Message, ROLE_ASSISTANT,
                    ROLE_USER, Conversation)


def import_path(path: str, product: str = "generic") -> list[Conversation]:
    target = Path(path)
    out: list[Conversation] = []
    suffixes = (".json", ".jsonl")
    if target.suffix.lower() == ".zip" and target.is_file():
        with zipfile.ZipFile(target) as archive:
            for entry in archive.infolist():
                if entry.is_dir() or not entry.filename.lower().endswith(suffixes):
                    continue
                with archive.open(entry) as stream:
                    out.extend(_read_export(stream, entry.filename, product))
        return out

    paths = sorted(target.rglob("*")) if target.is_dir() else [target]
    for file in paths:
        if file.suffix.lower() not in suffixes or file.is_dir():
            continue
        with file.open("rb") as stream:
            out.extend(_read_export(stream, file.name, product))
    return out


def _jsonl_rows(stream: BinaryIO) -> Iterable[object]:
    skipped = 0
    for line in stream:
        if not line.strip():
            continue
        try:
            yield json.loads(line.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            skipped += 1
    if skipped:
        warnings.warn(f"已跳过 {skipped} 行无效的 JSONL 数据。", stacklevel=2)


def _read_export(stream: BinaryIO, name: str, product: str) -> list[Conversation]:
    if name.lower().endswith(".jsonl"):
        return _rows_to_conversations(_jsonl_rows(stream), product)
    try:
        loaded = json.load(stream)
    except (UnicodeDecodeError, json.JSONDecodeError):
        warnings.warn("已跳过一份格式无效的 JSON 文件。", stacklevel=2)
        return []
    return _rows_to_conversations(loaded if isinstance(loaded, list) else [loaded], product)


def _fallback_id(product: str, row: object) -> str:
    # 导出目录和文件名变化时仍能识别同一内容。
    payload = json.dumps(row, sort_keys=True, separators=(",", ":"))
    return "export-" + stable_id(product, payload)


def _rows_to_conversations(rows: Iterable[object], product: str) -> list[Conversation]:
    conversations = []
    messages = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        nested = next((row[k] for k in ("messages", "conversations", "turns")
                       if isinstance(row.get(k), list) and row[k]), None)
        if nested is None:
            if "role" in row or "author" in row:
                messages.append(row)
            continue
        cid = row.get("id")
        if cid in (None, ""):
            cid = row.get("topic_id")
        if cid in (None, ""):
            cid = _fallback_id(product, row)
        conversations.append(_build(cid, row.get("title", ""), nested, product))
    if messages:
        conversations.append(_build(_fallback_id(product, messages), "", messages, product))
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

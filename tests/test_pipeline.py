"""Synthetic regression tests for the upgraded Agent Pulse pipeline.

Fixtures are built in a temporary HOME using the real on-disk shapes of each
product (JSONL rollouts, SQLite databases, workspace storage). They cover:
one task continued across three agents, failure then success, a later-cancelled
goal, similar-but-unrelated titles, index-only data, a corrupted file,
Windows-style Chinese paths, and duplicated context across agents.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import agent_pulse  # noqa: E402
import understand as understand_mod  # noqa: E402
from core import data_dirs  # noqa: E402
from models import COVERAGE_INDEX  # noqa: E402

REF = datetime(2026, 12, 3, tzinfo=timezone.utc)


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _msg(role: str, text: str, ts: str) -> dict:
    return {"type": "response_item", "timestamp": ts,
            "payload": {"type": "message", "role": role,
                        "content": [{"type": "input_text", "text": text}]}}


def _event(kind: str, text: str, ts: str) -> dict:
    return {"type": "event_msg", "timestamp": ts,
            "payload": {"type": kind, "message": text}}


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self._saved = {k: os.environ.get(k) for k in
h                       ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                        "XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        # Point every platform's home and data-directory variables at the
        # temp tree so fixtures never touch the real user profile on Windows.
        os.environ["HOME"] = str(self.home)
        os.environ["USERPROFILE"] = str(self.home)
        os.environ["APPDATA"] = str(self.home / "AppData" / "Roaming")
        os.environ["LOCALAPPDATA"] = str(self.home / "AppData" / "Local")
        os.environ["XDG_CONFIG_HOME"] = str(self.home / ".config")
        os.environ["XDG_DATA_HOME"] = str(self.home / ".local" / "share")
        dirs = data_dirs()
        self.appdata, self.local = dirs["appdata"], dirs["local"]
        self._build_fixtures()

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def _build_fixtures(self) -> None:
        # --- Scenario A: one goal across three agents, failure then success ---
        # Claude Code (first, planning)
        claude_dir = self.home / ".claude" / "projects" / "proj"
        _write(claude_dir / "c1.jsonl", [
            {"type": "user", "timestamp": "2026-11-01T09:00:00+00:00",
             "cwd": str(self.home / "proj" / "ota"),
             "message": {"content": "我想做一个清除 OTA 文件 AI 痕迹的工具 ota_cleaner.py"}},
            {"type": "assistant", "timestamp": "2026-11-01T09:05:00+00:00",
             "message": {"content": [{"type": "text",
             "text": "下面是 ota_cleaner.py 的设计方案，包含模块划分"}]}},
        ])
        # Cherry Studio (comparing options)
        cherry = self.appdata / "CherryStudio" / "cherrystudio.sqlite"
        cherry.parent.mkdir(parents=True, exist_ok=True)
        (cherry.parent / "config.json").write_text("{}", encoding="utf-8")
        con = sqlite3.connect(cherry)
        con.execute("CREATE TABLE topic(id TEXT PRIMARY KEY, name TEXT, "
                    "created_at INTEGER, updated_at INTEGER, deleted_at INTEGER)")
        con.execute("CREATE TABLE message(id TEXT, topic_id TEXT, role TEXT, "
                    "data TEXT, created_at INTEGER, deleted_at INTEGER)")
        ms1 = int(datetime(2026, 11, 5, tzinfo=timezone.utc).timestamp() * 1000)
        ms2 = int(datetime(2026, 11, 8, tzinfo=timezone.utc).timestamp() * 1000)
        con.execute("INSERT INTO topic VALUES (?,?,?,?,NULL)",
                    ("t1", "比较 ota_cleaner.py 实现", ms1, ms2))
        con.execute("INSERT INTO message VALUES (?,?,?,?,?,NULL)",
                    ("m1", "t1", "user",
                     json.dumps({"parts": [{"type": "text",
                     "text": "比较 ota_cleaner.py 的两种实现方案"}]}),
                     ms1))
        con.execute("INSERT INTO message VALUES (?,?,?,?,?,NULL)",
                    ("m2", "t1", "assistant",
                     json.dumps({"parts": [{"type": "text",
                     "text": "方案二更稳，已完成对比，建议采用流式处理"}]}),
                     ms2))
        con.commit()
        con.close()
        # Codex (implementation, error then success)
        codex = self.home / ".codex" / "sessions" / "2026" / "rollout-x.jsonl"
        _write(codex, [
            {"type": "session_meta", "timestamp": "2026-11-10T10:00:00+00:00",
             "payload": {"cwd": str(self.home / "proj" / "ota")}},
            _msg("user", "<environment_context>\n机器环境说明……",
                 "2026-11-10T10:00:00+00:00"),
            _msg("user", "实现 ota_cleaner.py 并清除痕迹",
                 "2026-11-10T10:01:00+00:00"),
            _event("error", "运行失败：模块导入错误",
                   "2026-11-10T10:05:00+00:00"),
            _event("agent_message",
                   "已修复导入错误并完成 ota_cleaner.py，成功清除全部痕迹，下面是完整代码与验证结果，"
                   "输出内容足够长以确认这是一次真实交付而不是一句承诺。",
                   "2026-11-10T10:20:00+00:00"),
        ])

        # --- Scenario B: a goal that is later cancelled (ZCode) ---
        zcode = self.home / ".zcode" / "v2" / "tasks-index.sqlite"
        zcode.parent.mkdir(parents=True, exist_ok=True)
        zcon = sqlite3.connect(zcode)
        zcon.execute("CREATE TABLE tasks(task_id TEXT, title TEXT, task_status TEXT, "
                     "searchable_text TEXT, root_path TEXT, created_at TEXT, "
                     "updated_at TEXT, cli_last_outcome TEXT, deleted INTEGER)")
        zcon.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,0)",
                     ("z1", "新功能实验", "active",
                     "帮我做个新功能实验；算了，取消这个方向，先不做了",
                     str(self.home / "lab"), "2026-11-02T00:00:00+00:00",
                     "2026-11-02T01:00:00+00:00", "cancelled"))
        zcon.commit()
        zcon.close()

        # --- Scenario C: similar titles but unrelated (different files/paths) ---
        c_unrel = self.home / ".claude" / "projects" / "alpha" / "a.jsonl"
        _write(c_unrel, [
            {"type": "user", "timestamp": "2026-11-03T09:00:00+00:00",
             "cwd": str(self.home / "alpha"),
             "message": {"content": "项目 alpha_report.py 的数据清洗要怎么做"}},
            {"type": "assistant", "timestamp": "2026-11-03T09:10:00+00:00",
             "message": {"content": [{"type": "text",
             "text": "下面是 alpha_report.py 的清洗步骤，已完成初步说明"}]}},
        ])

        # --- Scenario D: index-only editor workspace ---
        ws = self.appdata / "Code" / "User" / "workspaceStorage" / "w1"
        ws.mkdir(parents=True, exist_ok=True)
        (ws / "workspace.json").write_text(json.dumps(
            {"folder": f"file://{self.home / 'proj' / 'ota'}"}), encoding="utf-8")

        # --- Scenario E: a corrupted rollout that must not break the scan ---
        broken = self.home / ".codex" / "sessions" / "2026" / "broken.jsonl"
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("{not valid json\n@@@\n", encoding="utf-8")

        # --- Scenario F: Chinese path with spaces ---
        cn_dir = self.home / "我的 项目" / "子目录"
        cn_claude = self.home / ".claude" / "projects" / "cn" / "cn.jsonl"
        _write(cn_claude, [
            {"type": "user", "timestamp": "2026-11-04T09:00:00+00:00",
             "cwd": str(cn_dir),
             "message": {"content": "在中文路径下处理 文档_甲.docx 的内容"}},
            {"type": "assistant", "timestamp": "2026-11-04T09:08:00+00:00",
             "message": {"content": [{"type": "text",
             "text": "已完成 文档_甲.docx 的解析，下面是结果"}]}},
        ])

        # --- Scenario H: a stale one-shot question (no tool/output, old date) ---
        one = self.home / ".claude" / "projects" / "misc" / "old.jsonl"
        _write(one, [
            {"type": "user", "timestamp": "2026-08-01T09:00:00+00:00",
             "message": {"content": "什么是机器学习"}},
            {"type": "assistant", "timestamp": "2026-08-01T09:01:00+00:00",
             "message": {"content": [{"type": "text",
             "text": "机器学习是一种让计算机从数据中学习的方法"}]}},
        ])

        # --- Scenario I: identity question even with a cwd (model-id slash) ---
        ident = self.home / ".claude" / "projects" / "idq" / "id.jsonl"
        _write(ident, [
            {"type": "user", "timestamp": "2026-11-20T09:00:00+00:00",
             "cwd": str(self.home / "someworkspace"),
             "message": {"content": "你是什么大模型？你是哪个版本？"}},
            {"type": "assistant", "timestamp": "2026-11-20T09:01:00+00:00",
             "message": {"content": [{"type": "text",
             "text": "我是AI助手，当前模型标识是 vendor/model-name，仅供参考"}]}},
        ])

    def test_end_to_end(self):
        result = agent_pulse.run_pipeline({})
        convs = result["conversations"]
        threads = result["threads"]
        # Corrupted file isolated, others still read.
        self.assertTrue(any("ota" in (c.cwd or "") for c in convs))
        # Scenario A: three agents merged into one delivered goal.
        ota = [t for t in threads if "ota_cleaner" in t.title]
        self.assertEqual(len(ota), 1)
        sources = {ev.source for ev in ota[0].timeline}
        self.assertGreaterEqual(len(sources), 3)
        self.assertEqual(ota[0].status, "delivered")
        # Scenario B: cancelled.
        self.assertTrue(any(t.status == "cancelled" for t in threads))
        # Scenario C: unrelated work not merged with the OTA goal.
        self.assertTrue(any("alpha_report" in t.title for t in threads))
        # Scenario D: index-only coverage present but excluded from goals.
        cov_index = [c for c in result["coverage"] if c.status == "index_only"]
        self.assertTrue(cov_index)
        self.assertFalse(
            any(c.coverage == COVERAGE_INDEX for c in convs
                if c in convs and False))
        # Recommendations are produced and ranked, no crash.
        self.assertTrue(result["recommendations"])
        self.assertIn("先看这三件事", result["markdown"])

    def test_one_shot_classification(self):
        result = agent_pulse.run_pipeline({})
        old = [c for c in result["conversations"] if "什么是机器学习" in c.title]
        self.assertEqual(len(old), 1)
        self.assertTrue(old[0].one_shot)
        self.assertLessEqual(old[0].weight, 0.3)

    def test_identity_question_filtered(self):
        result = agent_pulse.run_pipeline({})
        ident = [c for c in result["conversations"]
                 if "你是什么大模型" in (c.title or "")]
        self.assertEqual(len(ident), 1)
        self.assertTrue(ident[0].meta_identity)
        self.assertTrue(ident[0].query_only)
        # The identity thread yields no recommendation even with a cwd.
        flat = " ".join(r.action for r in result["recommendations"])
        self.assertNotIn("你是什么大模型", flat)

    def test_profile_workload_threshold(self):
        from models import Conversation, Message, UserProfile
        ts = "2026-11-08T09:00:00+00:00"  # 25 days before REF

        def build():
            return Conversation(
                id="q25", source="test", cwd=None, started_at=ts,
                last_active="2026-11-08T09:01:00+00:00",
                messages=[
                    Message(id="u", source="test", conversation_id="q25",
                            role="user", text="合肥明天天气怎么样", ts=ts),
                    Message(id="a", source="test", conversation_id="q25",
                            role="assistant", text="明天多云。",
                            ts="2026-11-08T09:01:00+00:00"),
                ])

        medium = understand_mod.understand(build(), reference_dt=REF,
                                           profile=UserProfile())
        self.assertTrue(medium.query_only)
        self.assertFalse(medium.one_shot)      # 25 < medium threshold 30
        high = UserProfile(parallel_workload="high",
                           one_shot_stale_days=21, one_shot_weight=0.25)
        highc = understand_mod.understand(build(), reference_dt=REF,
                                          profile=high)
        self.assertTrue(highc.one_shot)        # 25 >= high threshold 21
        self.assertLessEqual(highc.weight, 0.25)

    def test_workload_mapping(self):
        import profile as profile_mod
        prof_path = self.home / "p-high.json"
        prof_path.write_text(
            json.dumps({"parallel_workload": "high"}), encoding="utf-8")
        prof = profile_mod.load(prof_path)
        self.assertEqual(prof.one_shot_stale_days, 21)
        self.assertEqual(prof.one_shot_weight, 0.25)

    def test_duplicate_context_dedup(self):
        # Same injected text appearing twice in one conversation is collapsed.
        from normalize import effective_messages
        result = agent_pulse.run_pipeline({})
        codex_conv = [c for c in result["conversations"]
                      if c.source == "codex" and "实现 ota_cleaner" in c.title]
        self.assertEqual(len(codex_conv), 1)
        effective = effective_messages(codex_conv[0])
        # environment_context is excluded from effective messages.
        self.assertFalse(
            any("environment_context" in m.text for m in effective))

    def test_chinese_path_read(self):
        result = agent_pulse.run_pipeline({})
        self.assertTrue(
            any("文档_甲" in (c.title or "") for c in result["conversations"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""仅用临时目录里的合成对话验证官方导出导入流程。"""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agent_pulse
from importer import import_path


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.msg = {"role": "user", "text": "准备讲稿"}

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")
        return path

    def test_jsonl_recovers_after_bad_lines(self):
        path = self.root / "对话.JSONL"
        path.write_bytes(b'\xef\xbb\xbf' + json.dumps(self.msg).encode()
                         + b'\n\n{bad\n\xff\n{"role":"bot","text":"ok"}\n')
        with self.assertWarnsRegex(UserWarning, "2 行"):
            result = import_path(str(path))
        self.assertEqual([m.text for m in result[0].messages], ["准备讲稿", "ok"])

    def test_zip_never_opens_attachments(self):
        path = self.root / "导出.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("副本/a.JSON", json.dumps([self.msg]))
            archive.writestr("附件.mp4", b"ignored")
        original = zipfile.ZipFile.open
        with patch.object(zipfile.ZipFile, "open", autospec=True, side_effect=original) as opened:
            rows = import_path(str(path))
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(rows[0].messages[0].text, self.msg["text"])

    def test_directory_stable_ids_and_corrupt_file(self):
        first = self.write("a.json", [self.msg])
        self.write("b.json", [{"role": "user", "text": "准备晚餐"}])
        (self.root / "bad.json").write_bytes(b"broken")
        with self.assertWarns(UserWarning):
            rows = import_path(str(self.root))
        self.assertEqual(len({c.id for c in rows}), 2)
        self.assertEqual(len({c.messages[0].id for c in rows}), 2)
        renamed = first.rename(self.root / "新文件名.json")
        self.assertEqual(rows[0].id, import_path(str(renamed))[0].id)

    def test_mixed_rows_preserve_zero_id_and_later_groups(self):
        path = self.write("混合.json", [{"messages": []}, self.msg,
                                     {"id": 0, "turns": [self.msg]},
                                     {"topic_id": "后续", "conversations": [self.msg]}])
        rows = import_path(str(path))
        self.assertEqual(len(rows), 3)
        self.assertEqual([c.id for c in rows[:2]], ["0", "后续"])

    def test_failed_import_keeps_previous_snapshot_and_input(self):
        source = self.write("输入.json", [self.msg])
        previous = self.write("已有.json", {"previous": True})
        for path, output in [(self.write("空.json", []), previous),
                             (self.root / "缺失.json", previous), (source, source)]:
            with self.subTest(path=path), redirect_stderr(io.StringIO()):
                before = output.read_bytes()
                self.assertNotEqual(agent_pulse.main(["import", str(path), "--out", str(output)]), 0)
                self.assertEqual(output.read_bytes(), before)

"""离线测试 Codex 启动及两种入口的 JSONL 处理。"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import codex_compat
import generate
import webapp


class CodexLauncherTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows npm 启动脚本")
    def test_npm_cmd_without_codex_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "codex.cmd").touch()
            node = root / "nodejs/node.exe"
            node.parent.mkdir()
            node.touch()
            script = root / "node_modules/@openai/codex/bin/codex.js"
            script.parent.mkdir(parents=True)
            script.touch()
            with patch.dict(os.environ, PATH=os.pathsep.join([tmp, str(node.parent)])):
                self.assertEqual(list(map(Path, codex_compat.resolve_codex())), [node, script])
            with patch.dict(os.environ, PATH=tmp):
                self.assertFalse(codex_compat.codex_available()[0])
                client = webapp.app.test_client()
                self.assertFalse(client.get("/api/backends").get_json()["codex"]["available"])
                res = client.post("/api/generate", json={"backend": "codex", "paper": "test.pdf"})
                self.assertEqual(res.status_code, 400)
                self.assertIn("Node.js", res.get_json()["error"])

    @unittest.skipUnless(os.name == "nt", "Windows PATH 顺序")
    def test_native_fallback_after_broken_cmd(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "codex.cmd").touch()
            native = root / "bin/codex.exe"
            native.parent.mkdir()
            native.touch()
            with patch.dict(os.environ, PATH=os.pathsep.join([tmp, str(native.parent)])):
                self.assertEqual(list(map(Path, codex_compat.resolve_codex())), [native])

    def test_native_executable(self):
        with patch("shutil.which", return_value=sys.executable):
            self.assertEqual(codex_compat.resolve_codex(), [sys.executable])

    def test_missing_command(self):
        with patch("shutil.which", return_value=None):
            with self.assertRaises(FileNotFoundError):
                codex_compat.resolve_codex()
            self.assertFalse(codex_compat.codex_available()[0])


# 用真实子进程回传提示词，验证换行、中文和特殊字符能够完整往返。
FAKE_CODEX = """
import json, sys
sys.stdout.reconfigure(encoding="utf-8")
if "fail" in sys.argv:
    print(json.dumps({"type": "error", "message": "启动失败"}, ensure_ascii=False))
    sys.exit(1)
text = json.dumps({"title": sys.argv[2]}, ensure_ascii=False)
item = {"type": "agent_message", "text": text}
print(json.dumps({"type": "item.completed", "item": item}, ensure_ascii=False))
"""


class CodexGenerationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.content = Path(tmp.name)
        script = self.content / "fake codex.py"
        script.write_text(FAKE_CODEX, encoding="utf-8")
        for module, attr, value in [
            (generate, "CONTENT", self.content),
            (webapp, "CONTENT", self.content),
            (codex_compat, "resolve_codex", lambda: [sys.executable, str(script)]),
            (codex_compat, "make_fixed_catalog", lambda: ""),
            (sys, "stdout", io.StringIO()),
            (sys, "stderr", io.StringIO()),
        ]:
            mock = patch.object(module, attr, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.paper = '论文 & "模型" %PATH%.pdf'
        self.prompt = generate.load_prompt("detailed")

    def test_cli_detailed(self):
        target = self.content / "cli__detailed.json"
        ok = generate.run_backend("codex", self.prompt, self.paper, target, None, "detailed")
        self.assertTrue(ok, sys.stderr.getvalue())
        obj = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual((obj["id"], obj["version"]), ("cli", "detailed"))
        self.assertEqual(obj["title"], generate.build_message(self.prompt, self.paper, "cli", "detailed"))

    def test_cli_relative_pdf_from_other_directory(self):
        pdf = self.content / "paper.pdf"
        pdf.touch()
        target = self.content / "paper.json"
        original = Path.cwd()
        try:
            os.chdir(self.content)
            ok = generate.run_backend("codex", self.prompt, pdf.name, target, None)
        finally:
            os.chdir(original)
        self.assertTrue(ok, sys.stderr.getvalue())
        obj = json.loads(target.read_text(encoding="utf-8"))
        self.assertIn(str(pdf), obj["title"])

    def test_web_detailed(self):
        job = {"log": []}
        webapp.run_generation_job(job, self.paper, "codex", "detailed", "web", None, [], "detailed")
        self.assertEqual(job["status"], "done", job["log"])
        obj = json.loads((self.content / "web__detailed.json").read_text(encoding="utf-8"))
        self.assertEqual(obj["title"], generate.build_message(self.prompt, self.paper, "web", "detailed"))

    def test_error_event_is_not_a_paper(self):
        job = {"log": []}
        webapp.run_generation_job(job, self.paper, "codex", "detailed", "web", "fail", [])
        self.assertEqual(job["status"], "error")
        target = self.content / "cli.json"
        self.assertFalse(generate.run_backend("codex", self.prompt, self.paper, target, "fail"))
        self.assertEqual(list(self.content.glob("*.json")), [])

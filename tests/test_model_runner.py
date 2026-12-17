"""验证 Windows 长输入、后端事件解析以及探索流程和预处理流程隔离。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import model_runner


class RunnerTests(unittest.TestCase):
    @patch("codex_compat.make_fixed_catalog", return_value="")
    @patch("codex_compat.resolve_codex", return_value=["codex.exe"])
    def test_codex_stdin_and_final_message(self, *_):
        stream = [
            {"type": "item.completed", "item": {"type": "agent_message", "text": "进度"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": '{"title":"中文"}'}},
            {"type": "turn.completed", "usage": {"output_tokens": 18}},
        ]
        stdout = "\n".join(json.dumps(x, ensure_ascii=False) for x in stream).encode()
        prompt = ("中文 %PATH% & 符号\n" * 9000)
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout)) as run:
            for mode, level in (("quick", "low"), ("standard", "medium"), ("deep", "high")):
                result, stats = model_runner.complete(prompt, "codex", mode)
                self.assertEqual(json.loads(result)["title"], "中文")
                self.assertEqual(stats["output_tokens"], 18)
                argv = run.call_args.args[0]
                self.assertEqual(argv[-1], "-")
                self.assertNotIn(prompt, argv)
                self.assertIn("read-only", argv)
                self.assertIn(f'model_reasoning_effort="{level}"', argv)
                self.assertEqual(run.call_args.kwargs["input"].decode(), prompt)

    @patch("model_runner.resolve_opencode", return_value=["opencode.exe"])
    def test_opencode_deny_tools_and_extract_body(self, _):
        raw = b'{"type":"step_start"}\n{"type":"text","part":{"text":"body"}}'
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, raw)) as run:
            result, _ = model_runner.complete("test", "opencode", "quick", "provider/example")
            self.assertEqual(result, "body")
            cfg = json.loads(run.call_args.kwargs["env"]["OPENCODE_CONFIG_CONTENT"])
            self.assertEqual(cfg["permission"]["*"], "deny")
            self.assertIn("provider/example", run.call_args.args[0])

    def test_failed_or_empty_events_are_not_model_output(self):
        for backend in ("opencode", "codex"):
            for raw, code in [('{"type":"error"}', 0), ('{"type":"turn.failed"}', 1), ("", 0)]:
                with self.assertRaises(RuntimeError):
                    model_runner._response(raw, backend, code)

"""隔离论文目录，使用真实的 Flask 路由、异步任务、校验器和 HTML 渲染器。"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE)]
import pipeline
import render
import webapp
from test_reading import sample


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.content = root / "content"
        self.content.mkdir()
        self.html = root / "papers/fish/index.html"
        shutil.copytree(render.ROOT / "template", root / "template")
        self.mock(render, "ROOT", new=root)
        self.mock(webapp, "CONTENT", new=self.content)
        self.mock(webapp, "PAPERS", new=root / "papers")
        self.mock(webapp, "JOBS", new={})
        self.mock(webapp, "TASKS_ORDER", new=[])
        self.mock(webapp.GEN, "backend_available", return_value=(True, ""))
        self.prepare = self.mock(pipeline.paper_source, "prepare_source", return_value={
            "source": "fish.pdf", "text": "[Page 1]\nFish study\n[Page 2]\nEvidence",
            "figures": [], "pages": 2, "cached": True,
        })
        self.complete = self.mock(pipeline.model_runner, "complete", return_value=(
            json.dumps(sample("standard")), {"output_tokens": 300},
        ))
        self.mock(webapp, "threading").Thread.side_effect = self.thread
        self.client = webapp.app.test_client()
        self.original = render.put_version("fish", "original", {"title": "旧稿", "blocks": []})
        self.before = self.original.read_bytes()

    def mock(self, obj, key, **kwargs):
        p = patch.object(obj, key, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def thread(self, **kwargs):
        self.worker = Thread(**kwargs)
        self.addCleanup(self.worker.join, 5)
        return self.worker

    def generate(self, **fields):
        return self.client.post("/api/generate", json={"paper": "fish.pdf", **fields})

    def wait(self, response, status="done"):
        self.assertEqual(response.status_code, 200, response.json)
        self.worker.join(5)
        self.assertFalse(self.worker.is_alive())
        job = self.client.get("/api/jobs/" + response.json["jid"]).json
        self.assertEqual(job["status"], status, job["log"])
        self.assertEqual(self.original.read_bytes(), self.before)
        return job

    def test_default_standard_with_preview_and_versioned_edit(self):
        started, finish = Event(), Event()

        def model(*args):
            started.set()
            if not finish.wait(5):
                raise TimeoutError("未收到结束信号")
            return self.complete.return_value

        self.complete.side_effect = model
        response = self.generate()
        try:
            self.assertTrue(started.wait(5))
            url = "/api/jobs/" + response.json["jid"]
            self.assertTrue(self.client.get(url).json["draft"])
            self.assertIn("Fish study", self.client.get(url + "/preview").get_data(as_text=True))
            self.assertFalse(self.html.exists())
            self.assertEqual(self.generate(mode="quick").status_code, 409)
        finally:
            finish.set()
        job = self.wait(response)
        self.assertEqual((job["version"], job["progress"]), ("standard", 100))
        self.assertEqual(job["metrics"]["output_tokens"], 300)
        self.assertEqual(self.complete.call_args.args[1:3], ("codex", "standard"))
        self.assertEqual(self.client.get(url + "/preview").status_code, 404)
        html = self.html.read_text(encoding="utf-8")
        for version in ("original", "standard"):
            self.assertIn(f'data-version-block="{version}"', html)
        self.assertEqual(self.generate().status_code, 409)
        edit = "/api/papers/fish?version=standard"
        data = self.client.get(edit).json
        data.update(title="标准版改稿", id="other", version="original")
        self.assertEqual(self.client.put(edit, json=data).status_code, 200)
        saved = self.client.get(edit).json
        self.assertEqual((saved["title"], saved["id"], saved["version"]), ("标准版改稿", "fish", "standard"))
        self.assertEqual(self.original.read_bytes(), self.before)

    def test_invalid_retry_preserves_previous_publication(self):
        path = render.put_version("fish", "standard", sample("standard"))
        before = path.read_bytes()
        render.publish("fish", render.load_versions("fish"), "ink")
        old_html = self.html.read_bytes()
        self.complete.return_value = ('{"type":"error"}', {})
        self.wait(self.generate(force=True), "error")
        self.assertEqual(self.complete.call_count, 2)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.html.read_bytes(), old_html)

    def test_legacy_and_explicit_exploration(self):
        agent = self.mock(webapp, "run_generation_job")
        agent.side_effect = lambda job, *args: job.update(status="done")
        for params in ({"prompt": "detailed"}, {"pipeline": "explore", "backend": "opencode", "id": "new"}):
            job = self.wait(self.generate(**params))
            self.assertEqual(job["version"], params.get("prompt", "original"))
            self.assertEqual(agent.call_args.args[2], params.get("backend", "codex"))
        self.prepare.assert_not_called()
        self.complete.assert_not_called()

    def test_invalid_paths_are_rejected_before_starting_job(self):
        for fields in ({"id": "../x"}, {"id": "fish__quick"}, {"prompt": "original", "version": "../x"}):
            self.assertEqual(self.generate(**fields).status_code, 400)
        self.assertEqual(self.client.get("/api/papers/fish?version=../x").status_code, 400)
        self.assertFalse(webapp.JOBS)

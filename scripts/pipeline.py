"""网页和命令行共用的预处理、生成、校验与发布流程。"""
from __future__ import annotations

import threading
import time

import model_runner
import paper_source
import reading
import render

PUBLISH_LOCK = threading.Lock()


def generate(paper, pid, mode="standard", backend="codex", model=None, theme="ink",
             *, log=print, progress=None, preview=None, force=False):
    start = time.monotonic()
    metrics = {"mode": mode, "backend": backend, "attempts": 0}
    target = render.version_path(pid, mode)
    if target.exists() and not force:
        raise FileExistsError(f"已存在 {target.name}，请改用其他版本或 ID。")

    def stage(name, percent):
        if progress:
            progress(name, percent)
        log(name)

    stage("获取论文，提取正文和配图", 10)
    source = paper_source.prepare_source(paper, pid, mode, log)
    prompt = reading.build_prompt(source, mode)
    metrics.update(pages=source["pages"], chars=len(source["text"]), cached=source["cached"],
                   prep_seconds=round(time.monotonic() - start, 2))
    if preview:
        excerpt = [{"type": "p", "text": source["text"][:1800]}]
        excerpt.extend({"type": "figure", "src": f["src"], "caption": f"{f['label']} · 第 {f['page']} 页"}
                       for f in source["figures"])
        preview({"title": "原文摘录与候选配图", "subtitle": "解读生成中，以下内容直接来自 PDF。",
                 "blocks": excerpt}, "查看原文与配图")
    model_start = time.monotonic()
    for attempt in range(2):
        metrics["attempts"] += 1
        stage("模型正在撰写解读" if not attempt else "模型正在修正格式", 35 if not attempt else 72)
        raw, usage = model_runner.complete(prompt, backend, mode, model)
        for key in ("input_tokens", "output_tokens", "cached_input_tokens"):
            if isinstance(usage.get(key), int):
                metrics[key] = metrics.get(key, 0) + usage[key]
        try:
            data = reading.parse_reading(raw, source, mode, pid)
            break
        except ValueError as exc:
            if attempt:
                raise ValueError(f"二次校验失败，未覆盖原稿。{exc}") from exc
            log(f"首稿需修正，自动重试一次。{exc}")
            prompt += f"\n上次响应未通过校验。{exc}。请严格按规则重新生成完整 JSON。"
    metrics["model_seconds"] = round(time.monotonic() - model_start, 2)
    data["theme"] = theme
    if preview:
        preview(data, "预览草稿")
    stage("核对章节、证据和配图，生成阅读页", 92)
    with PUBLISH_LOCK:
        if target.exists() and not force:
            raise FileExistsError("该版本已在其他窗口生成，未覆盖。")
        versions = render.load_versions(pid)
        versions[mode] = data
        # 同一论文的 HTML 由全部版本共用。如果 JSON 写入失败，恢复上一次发布。
        page = render.ROOT / "papers" / pid / "index.html"
        old_page = page.read_text(encoding="utf-8") if page.exists() else None
        render.publish(pid, versions, theme, mode)
        try:
            render.put_version(pid, mode, data)
        except Exception:
            if old_page is None:
                page.unlink(missing_ok=True)
            else:
                render.write_text(page, old_page)
            raise
    metrics.update(seconds=round(time.monotonic() - start, 2),
                   blocks=len(data["blocks"]),
                   figures=sum(b["type"] == "figure" for b in data["blocks"]),
                   evidence=sum(bool(b.get("evidence")) for b in data["blocks"]))
    log(f"✓ 已保存「{render.VERSION_LABELS[mode]}」 · {metrics['blocks']} 个内容块 · "
        f"{metrics['figures']} 张原图 · {metrics['evidence']} 处依据 · {metrics['seconds']} 秒")
    return metrics

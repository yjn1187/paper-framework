"""非探索调用：只经 stdin 传入论文文本，在空目录运行 CLI，取最终答复。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import codex_compat

EFFORT = {"quick": "low", "standard": "medium", "deep": "high"}


def resolve_opencode() -> list[str]:
    entry = shutil.which("opencode")
    if not entry:
        raise FileNotFoundError("未找到 OpenCode，请检查 PATH。")
    path = Path(entry).absolute()
    if os.name != "nt" or path.suffix.lower() == ".exe":
        return [str(path)]
    modules = path.parent.parent if path.parent.name == ".bin" else path.parent / "node_modules"
    native = modules / "opencode-ai" / "bin" / "opencode.exe"
    if native.is_file():
        return [str(native)]
    standalone = shutil.which("opencode.exe")
    if standalone:
        return [standalone]
    raise FileNotFoundError("找不到 OpenCode 的可执行程序，请检查 opencode-ai 或 opencode.exe。")


def _command(backend, mode, model):
    if backend == "codex":
        cmd = [*codex_compat.resolve_codex(), "exec", "--ephemeral", "--skip-git-repo-check",
               "--sandbox", "read-only", "--json", "-c", f'model_reasoning_effort="{EFFORT[mode]}"',
               "-c", 'web_search="disabled"', "-c", "features.shell_tool=false",
               "-c", "features.multi_agent=false", "-c", "features.apps=false",
               "-c", "features.plugins=false"]
        catalog = codex_compat.make_fixed_catalog()
        if catalog:
            cmd += ["-c", "model_catalog_json=" + json.dumps(catalog, ensure_ascii=False)]
        if model:
            cmd += ["--model", model]
        return [*cmd, "-"]
    if backend == "opencode":
        cmd = [*resolve_opencode(), "run", "--format", "json"]
        return cmd + (["--model", model] if model else [])
    raise ValueError("未知模型后端")


def _response(raw, backend, code):
    """只接受模型正文，避免把日志、工具输出和错误事件当成解读。"""
    parts, usage = [], {}
    failed = False
    for line in raw.splitlines():
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        kind = ev.get("type")
        if kind in ("turn.failed", "error"):
            failed = True
        if backend == "codex":
            if kind == "turn.completed":
                usage = ev.get("usage") or {}
                failed = False  # 可恢复的网络重连也会先发 error 事件
            item = ev.get("item") or {}
            if kind == "item.completed" and item.get("type") == "agent_message":
                parts = [item.get("text", "")]
        elif kind == "text":
            parts.append((ev.get("part") or {}).get("text", ""))
    if code or failed or not parts:
        lower = raw.lower()
        reason = "请检查 CLI 登录状态、网络和模型名称"
        if "rate_limit" in lower or "quota" in lower or "429 too many" in lower:
            reason = "请求受限，请检查用量或稍后重试"
        elif "reasoning_effort" in lower or "reasoning effort" in lower:
            reason = "所选模型不支持本档推理强度，请换用兼容模型"
        elif "context_length" in lower or "context window" in lower:
            reason = "原文超过模型上下文，请改用快速模式或较大上下文的模型"
        raise RuntimeError(f"{backend} 未返回有效正文（退出码 {code}），{reason}。")
    return "\n".join(parts).strip(), usage


def complete(prompt: str, backend: str, mode: str, model: str | None = None) -> tuple[str, dict]:
    cmd = _command(backend, mode, model)
    env = os.environ.copy()
    if backend == "opencode":
        # 仅限制本次生成，不改变用户日常使用的 OpenCode 配置。
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"permission": {"*": "deny"}})
    with tempfile.TemporaryDirectory(prefix="paper-reading-") as folder:
        try:
            proc = subprocess.run(cmd, cwd=folder, env=env, input=prompt.encode("utf-8"),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("模型调用超时（15 分钟），已保留解析缓存。") from exc
    return _response(proc.stdout.decode("utf-8", errors="replace"), backend, proc.returncode)

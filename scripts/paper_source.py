"""准备可追溯的 PDF 正文和插图。解析缓存按文件内容索引，三档共用。"""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import threading
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"
CACHE = ROOT / ".cache" / "parsed"
LIMITS = {"quick": (18_000, 2), "standard": (60_000, 4), "deep": (120_000, 6)}
MAX_BYTES = 64 * 1024 * 1024
ARXIV_ID = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z][a-z.\-]*/\d{7})(?:v[1-9]\d*)?", re.I)
CAPTION = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*([A-Z]?\d+(?:\.\d+)*)\s*(?:[:：．–-]|\.(?!\d))", re.I)
REFERENCES = re.compile(r"^(?:\d+\.? +)?(?:references|bibliography|参考文献)\s*$", re.I | re.M)
KEY_SECTION = re.compile(r"^(?:\d+\.?\s*)?(?:theorem|conclusion|results|实验结果|结论|定理)", re.I | re.M)
_PDF_LOCK = threading.Lock()  # PyMuPDF 不能由多个 Flask 线程并发调用。


def _arxiv_url(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc.lower() in {
        "arxiv.org", "www.arxiv.org", "export.arxiv.org",
    }


def arxiv_id(paper: str) -> str | None:
    """只从白名单网址或明确编号构造下载地址，不转发查询参数。"""
    paper = paper.strip()
    if "://" in paper:
        if not _arxiv_url(paper):
            raise ValueError("只支持 HTTPS arXiv 论文链接、arXiv 编号或本地 PDF。")
        path = urlsplit(paper).path.rstrip("/")
        match = re.fullmatch(r"/(?:abs|pdf|html)/(.+?)(?:\.pdf)?", path, re.I)
        if not match or not ARXIV_ID.fullmatch(match[1]):
            raise ValueError("无法识别 arXiv 论文编号，请检查链接。")
        return match[1]
    value = re.sub(r"^arxiv:\s*", "", paper, flags=re.I)
    return value if ARXIV_ID.fullmatch(value) else None


class _ArxivRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _arxiv_url(newurl):
            raise ValueError("arXiv 下载重定向到非官方地址，已停止。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(identifier: str) -> bytes:
    request = Request("https://arxiv.org/pdf/" + identifier,
                      headers={"User-Agent": "paper-framework/1.0", "Accept": "application/pdf"})
    try:
        with build_opener(_ArxivRedirect()).open(request, timeout=20) as response:
            if not _arxiv_url(response.geturl()):
                raise ValueError("下载来源不是 arXiv 官方域名。")
            return response.read(MAX_BYTES + 1)
    except (URLError, OSError) as exc:
        raise ValueError(f"下载 arXiv PDF 失败，请确认编号或上传本地 PDF。{exc}") from exc


def _write(path: Path, data: bytes):
    """在同一目录写完后发布，避免并发读到半个 PDF、PNG 或索引。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _read_pdf(paper: str, log):
    identifier = arxiv_id(paper)
    store = CONTENT / "uploads" / "sources"
    if identifier:
        source = f"https://arxiv.org/abs/{identifier}"
        path = store / ("arxiv-" + identifier.replace("/", "-") + ".pdf")
        if path.exists():
            log("复用已下载的 arXiv PDF")
        else:
            log("正在下载 arXiv PDF")
            return _download(identifier), path, source
    else:
        path = Path(paper).expanduser()
        if paper.startswith(("//", "\\\\")) or path.suffix.lower() != ".pdf":
            raise ValueError("请提供 arXiv 链接、编号或本地 PDF 文件。")
        if path.parts and path.parts[0] == "uploads":
            path = (CONTENT / path).resolve()
            if not path.is_relative_to((CONTENT / "uploads").resolve()):
                raise ValueError("上传文件路径无效。")
        source = path.name
    if not path.is_file():
        raise ValueError(f"未找到 PDF 文件 {path.name}，请确认路径或重新上传。")
    with path.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    return data, path if identifier else None, source


def _regions(page, blocks):
    """按图注向上找到图形区域。保留整幅矢量图、嵌入位图和文字标签。"""
    if page.rotation:
        return []
    captions = [(b, m) for b in blocks if (m := CAPTION.match(b[4].strip()))]
    if not captions:
        return []
    width, height = page.rect.width, page.rect.height
    marks = [(kind, r) for kind, r in page.get_bboxlog() if not kind.endswith("text")]
    found = []
    for cap, match in captions:
        x0, bottom, x1 = cap[:3]
        # 窄栏图注只取本栏，跨栏图保留整页宽度。
        left = width / 2 if x0 > width / 2 else 0
        right = width / 2 if x1 < width / 2 else width
        top = max((b[3] for b in blocks if b[3] < bottom and left < (b[0] + b[2]) / 2 < right
                   and (len(b[4]) > 120 or CAPTION.match(b[4]))), default=0)
        art = [(kind, r) for kind, r in marks if top <= (r[1] + r[3]) / 2 < bottom
               and left < (r[0] + r[2]) / 2 < right and r[3] - r[1] < .94 * height]
        if not art:
            continue
        first = min(r[1] for _, r in art)
        last = max(r[3] for _, r in art)
        if last - first < 32 or bottom - last > 65:
            continue
        # 图标题有时比首条线高几行，向上保留空间但不越过正文。
        top = max(top + 2, first - 24)
        if bottom - top < 38:
            continue
        caption = " ".join(cap[4].split())[:600]
        score = min((bottom - top) / 100, 3) + int(any(k == "fill-image" for k, _ in art))
        score += 2 * bool(re.search(r"architecture|framework|overview|example|canonical|示例|框架|架构", caption[:100], re.I))
        found.append({"page": page.number + 1, "label": f"Figure {match[1]}", "caption": caption,
                      "clip": [left, top, right, bottom - 2], "score": score})
    return found


def _extract(doc, log):
    pages, figures = [], []
    for page in doc:
        blocks = [b for b in page.get_text("blocks", sort=True) if b[6] == 0]
        parts = [" ".join(b[4].split()) for b in blocks]
        if parts and parts[-1] == str(page.number + 1):
            parts.pop()
        pages.append("\n".join(parts))
        try:
            figures.extend(_regions(page, blocks))
        except (RuntimeError, ValueError):
            log(f"第 {page.number+1} 页图形无法识别，继续提取正文")
    if not any(len(p.strip()) >= 40 for p in pages):
        raise ValueError("未发现足够的可提取文字。扫描件请先做 OCR，或改用探索模式。")
    return {"pages": pages, "figures": figures}


def _select_text(pages, limit, figure_pages):
    """先保留主文，补充关键图、定理证明和附录。截取后页码仍对应原 PDF。"""
    ranked = []
    section = "body"
    for i, text in enumerate(pages, 1):
        if section == "references":
            appendix = re.search(r"(?m)^(?:Appendix\b|A\.? +[A-Z][a-z]+ |附录)", text)
            if not appendix:
                continue
            section, text = "appendix", text[appendix.start():]
        refs = REFERENCES.search(text)
        if refs:
            text, section = text[:refs.start()], "references"
        if not text.strip():
            continue
        score = 10 if section != "appendix" else 0
        score += 10 * (i == 1) + 3 * (i in figure_pages)
        score += 4 * bool(KEY_SECTION.search(text))
        score += 4 * bool(re.search(r"proof of theorem|定理.*证明", text, re.I))
        ranked.append((score, i, text))
    selected = []
    # 快读按段落取样，避免几页很长的引言把结论和关键图全部挤掉。
    if not ranked:
        raise ValueError("未提取到可用正文，请检查论文或改用探索模式。")
    sample = limit == LIMITS["quick"][0] and sum(len(t) for _, _, t in ranked) > limit
    budget = limit // min(6, len(ranked)) if sample else limit
    for _, i, text in sorted(ranked, key=lambda item: -item[0]):
        header = f"[Page {i}]\n"
        room = min(budget, limit) - len(header) - 2
        if room < 80:
            break
        if sample and len(text) > room:
            heading = KEY_SECTION.search(text)
            if i > 1 and heading and heading.start() > room // 2:
                start = min(heading.start() - room // 2, len(text) - room + 1)
                text = "…" + text[start:]
            if len(text) > room:
                text = text[:room - 1] + "…"
        part = header + text[:room].strip()
        selected.append((i, part))
        limit -= len(part) + 2
    return "\n\n".join(part for _, part in sorted(selected))


def _render_figures(doc, candidates, pid, digest, count, log):
    figures = []
    for f in sorted(candidates, key=lambda item: -item["score"]):
        if len(figures) == count:
            break
        if any(entry["label"] == f["label"] for entry in figures):
            continue
        path = CONTENT / "assets" / pid / f"fig{f['label'].split()[-1]}-{digest[:12]}.png"
        if not path.exists():
            try:
                page = doc[f["page"] - 1]
                scale = min(3, 1800 / max(page.rect.width, page.rect.height * .65))
                pix = page.get_pixmap(dpi=max(1, int(scale * 72)), clip=f["clip"], alpha=False)
                _write(path, pix.tobytes("png"))
            except (OSError, RuntimeError, ValueError):
                log(f"{f['label']} 裁图失败，保留正文和图注")
                continue
        figures.append({"src": path.relative_to(CONTENT).as_posix(), "page": f["page"],
                        "label": f["label"], "caption": f["caption"]})
    return sorted(figures, key=lambda f: f["page"])


def prepare_source(paper: str, pid: str, mode: str, log) -> dict:
    if mode not in LIMITS:
        raise ValueError("未知解读模式。")
    if not re.fullmatch(r"[\w-][\w.\-]{0,127}", pid) or ".." in pid:
        raise ValueError("论文 ID 只能包含文字、数字、下划线、短横线和单个点。")
    try:
        import pymupdf
    except ImportError as exc:
        raise ValueError("默认流程需要 PyMuPDF，请运行 python -m pip install PyMuPDF。") from exc
    limit, count = LIMITS[mode]
    data, remote, source = _read_pdf(paper.strip(), log)
    if len(data) > MAX_BYTES:
        raise ValueError("PDF 超过 64 MiB，请压缩后重试。")
    if b"%PDF-" not in data[:1024]:
        raise ValueError("文件不含有效的 PDF 标头，请检查输入。")
    digest = hashlib.sha256(data).hexdigest()
    pdf = remote or CONTENT / "uploads" / "sources" / f"{digest}.pdf"
    cache = CACHE / f"v1-{digest}.json"
    with _PDF_LOCK:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except (RuntimeError, ValueError) as exc:
            raise ValueError("无法解析 PDF，请确认文件完整后重试。") from exc
        with doc:
            if doc.needs_pass:
                raise ValueError("PDF 已加密，请上传可直接读取的版本。")
            if not 1 <= len(doc) <= 500:
                raise ValueError("支持 1 到 500 页的 PDF。")
            if not pdf.exists():
                _write(pdf, data)
            try:
                parsed = json.loads(cache.read_text(encoding="utf-8"))
                cached = True
                log(f"复用 {len(doc)} 页正文和插图索引")
            except (OSError, ValueError):
                log(f"提取 {len(doc)} 页正文及图注")
                parsed = _extract(doc, log)
                _write(cache, json.dumps(parsed, ensure_ascii=False).encode("utf-8"))
                cached = False
            pages, candidates = parsed["pages"], parsed["figures"]
            if mode == "quick":
                # 快读篇幅有限，先用正文图，避免只带附录图而没有对应的文字。
                end = next((n for n, p in enumerate(pages, 1) if REFERENCES.search(p)), len(doc))
                candidates = [f for f in candidates if f["page"] <= end]
            figures = _render_figures(doc, candidates, pid, digest, count, log)
            # arXiv 首页可能只印名首字母。本地 PDF 不传入作者元数据，以免泄漏用户名。
            authors = (doc.metadata.get("author") or "")[:1200].strip() if remote else ""
    text = _select_text(pages, limit, {f["page"] for f in figures})
    log(f"已准备 {len(text):,} 字符和 {len(figures)} 张原图")
    return {"text": text, "pages": len(parsed["pages"]), "figures": figures,
            "source": source, "source_pdf": pdf.relative_to(CONTENT).as_posix(),
            "authors": authors, "cached": cached}

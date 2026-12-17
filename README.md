<p align="center">
  <img src="docs/assets/paper-framework-icon-v1-app-store.png" width="144" alt="paper-framework 图标">
</p>

<h1 align="center">paper-framework</h1>

<p align="center">把论文 PDF 或 arXiv 链接，变成清晰、可切换主题、可追溯原文的阅读网页。</p>

## 两种网页效果

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/paper-ink.png" alt="ink 主题论文页">
      <br><sub><b>ink</b> · 克制的衬线阅读版式</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/paper-simona.png" alt="simona 主题论文页">
      <br><sub><b>simona</b> · 更醒目的信息卡片与强调色</sub>
    </td>
  </tr>
</table>

在同一张阅读页切换主题和已生成的版本。每个版本独立保存，编辑标准版不会修改原版。

## 快速开始

需要 Python 3.10 或更高版本，以及已在本机配置好的 Codex CLI 或 OpenCode。使用以下命令启动工作台。

```powershell
python -m pip install -r requirements.txt
python scripts/webapp.py --open
```

打开 [论文解读工作台](http://127.0.0.1:8000)，粘贴 arXiv 编号、HTTPS 链接，或上传 PDF。默认使用 **Python 预处理、Codex 和标准解读**。两个后端都支持下列档位。

| 版本 | 适合的阅读目标 | 解读结构 | 原文字符预算 |
|---|---|---|---:|
| 快速解读 `quick` | 判断是否值得精读 | 3 节，聚焦问题、证据与局限 | 18,000 |
| 标准解读 `standard` | 理解核心方法 | 6 节，含例子、关键结果和五维模拟审稿 | 60,000 |
| 科研精读 `deep` | 核对推导与适用边界 | 15 节，含图解、证据、评审与阅读定位 | 120,000 |

**Python 预处理**负责下载、提取带页码的正文、筛选图注与裁图。可直接预览原文摘录和候选图。模型根据提供的文本与图注生成结构化解读。程序校验 JSON、章节、页码范围和配图路径，通过后合并各版本并生成网页。若结构不合格，最多自动重试一次。任务结束可查看预处理、模型和总用时。

**智能体探索**保留 Codex 和 OpenCode 的自主检索、工具调用与写盘流程。可选择原版 `original` 或详细版 `detailed` 提示词。收到文件变更且草稿可以解析时，工作台提供只读预览。

### 原文、缓存与限制

- 默认流程支持带可提取文本的 PDF，上限为 64 MiB、500 页。扫描件需先 OCR，或改用探索模式。
- 原文超出预算时优先选取主体章节、结论、定理和关键图所在页。图注识别或裁图可能遗漏图片。页码校验只能检查范围，重要论断请回到原文复核。评审为 AI 模拟意见。
- PDF 存在 `content/uploads/`，文字与插图索引按文件内容缓存在 `.cache/parsed/`，不同档位可以复用。arXiv 需要指定修订版时，可在编号后附版本号，例如 `v2`。不同修订版要分开保存时请指定不同论文 ID。
- 预处理在本机执行，选取的论文文本和图注将传给所选 CLI 配置的模型。请确认材料允许交给该服务。删除论文条目会删除解读与阅读页，保留已缓存的原文与配图。
- 生成的网页依赖 KaTeX CDN 排版公式。通过工作台访问时可以使用本地 PDF 按钮。

## 目录

```
paper-framework/
├── prompts/          # 两套提示词
│   ├── original.md
│   └── detailed.md
├── AGENTS-usage.md   # opencode/codex 命令、提示词、事件流解析详解
├── content/
│   ├── schema.md                 # content.json 结构说明（含版本/来源）
│   ├── <id>.json                 # 一篇论文的原版解读（默认版本）
│   ├── <id>__<version>.json      # 每个解读档位单独保存
│   ├── papers.json               # 论文清单（每篇一次，聚合各版本）
│   ├── uploads/<...>.pdf         # 本地原始 PDF（可被论文页打开）
│   └── assets/<id>/              # 按内容摘要命名的原图
├── template/
│   ├── style.css     # 主题 · ink（默认）
│   └── style.simona.css         # 主题 · simona（复刻原 paper-to-html）
├── scripts/
│   ├── webapp.py     # ★ 浏览器版工作台（生成/编辑/渲染/预览/论文库，无需终端）
│   ├── generate.py   # 调用 opencode/codex 或手动生成 content.json
│   ├── pipeline.py   # 预处理、模型调用、校验与发布
│   ├── paper_source.py # 下载 PDF、缓存、正文选页与裁图
│   ├── model_runner.py # 使用标准输入向 CLI 传递长文本
│   ├── reading.py    # 三档提示词与解读结构校验
│   ├── render.py     # content.json → 自包含 index.html（多主题+多版本+来源）
│   ├── serve.py      # 独立静态论文库（可选，默认端口 8020）
│   └── codex_compat.py  # codex 模型目录兼容（补全 cc-switch 缺失字段）
├── web/
│   └── index.html    # Web 工作台前端（单页）
├── papers/<id>/      # 渲染产物（含版本间切换）
└── index.html        # 独立静态库首页，由 serve.py 生成
```

## 命令行

```powershell
# 默认生成标准版并渲染。也可指定 --mode quick 或 --mode deep。
python scripts/generate.py --paper 2612.27078
python scripts/generate.py --paper 2612.27078 --mode quick --backend opencode

# 沿用原来的探索提示词。显式指定 --prompt 或 --version 的旧命令也会进入探索流程。
python scripts/generate.py --pipeline explore --paper "https://arxiv.org/abs/2612.27078" --prompt original --backend codex
python scripts/generate.py --pipeline explore --paper "https://arxiv.org/abs/2612.27078" --prompt detailed --version detailed --backend opencode
python scripts/render.py 2612.27078 --theme ink

# 手写模板并渲染独立阅读页
python scripts/generate.py --manual --id my-paper
python scripts/render.py my-paper --inline-assets
```

使用 `--id` 指定论文 ID，`--model` 选择模型。已有同 ID 同版本时默认拒绝覆盖，确认重新生成后可使用 `--force`。原版保存在 `content/<id>.json`，其他版本保存在 `content/<id>__<version>.json`。在网页里可以按版本编辑、保存和重渲染。

可用 `python -m unittest discover -s tests -v` 运行离线回归测试，无须调用真实模型。

## 语义组件速查（`content.json` 的 `blocks`）

| 类型 | 用途 |
|------|------|
| `p` `list` | 段落 / 列表（支持 `**加粗**`、`*斜体*`、`$公式$`） |
| `section` `sub` | 章节 / 小节标题 |
| `concept` | 核心概念（title/body/why） |
| `insight` | 核心洞见（竖向引线） |
| `figure` | 论文原图（src/caption/evidence） |
| `formula` | 关键公式（title/tex/note/evidence） |
| `architecture` | 等宽方程流程块（text/evidence，`white-space:pre`） |
| `table` | 结果表（headers/rows/highlights/caption/evidence） |
| `verdict` | 明确判断 |
| `proscons` | 优点 vs 缺点 |
| `review` | 博导审稿（五维 strong/weak/mixed + overall） |
| `callout` | 提示框（info/warn/tip） |
| `takeaway` | 一句话总结 |

完整说明见 `content/schema.md`。

更详细的调用约定见 [AGENTS-usage.md](AGENTS-usage.md)。

## Codex 探索模式兼容说明

若 codex 启动报 `failed to parse model_catalog_json ... missing field base_instructions`（常见于 `cc-switch`
写的模型目录缺字段），框架会为两种流程生成兼容副本。下面列出探索模式的具体行为。
1. 从 `~/.codex/cc-switch-model-catalog.json` 读出并**补齐缺失字段**，写一份副本到 `.cache/`（不改动原文件）；
2. 通过 `-c model_catalog_json=<副本>` 传给 codex；
3. 以 `codex exec ... --json` 运行，输出 JSONL 事件流，框架据此展示 🧠 思考 / `$ 命令` / ⚠ 出错等实时日志；
4. 沙箱用 `workspace-write`，让 codex 能在项目内直接写 `content/<id>.json`；
5. 附带 `--skip-git-repo-check` 以便在非 git 目录运行。

> 注意：`codex` 的沙箱网络可能无法解析 arXiv 域名（`Could not resolve host`），框架会如实记录到日志；
> 此时可换成 opencode 生成，或等 codex 走浏览器工具。桌面端 codex 不受影响（它用另一份配置）。

## Git 约定（示例论文随库携带，个人论文不入库）

- **示例论文**（`2507-01599v1`、`ai-scientist`、`mamba`、`wanghuang` 及其 `__detailed` 版，共 8 个 JSON）
  随代码库一起提交，clone 下来即可直接渲染阅读。
- **你以后新生成的论文**：`content/*.json` 中**除示例外的一律不进 git**。
  这是通过 `.gitignore` 实现的——默认忽略 `content/*.json`，仅用 `!` 反向保留几个示例文件。

```gitignore
# .gitignore（节选）
content/*.json            # 忽略所有论文解读 JSON
!content/mamba.json       # 反向保留示例……
!content/mamba__detailed.json
# ……其余示例同理
```

效果：
```bash
git status                # 你新增论文后，这里干净，不会看到 content/新增的 json
git add -A                # 也不会把新论文加进 git
```

**如果你想把某篇新论文也入库**（例如作为新的示例分享），两种方式：
1. 在 `.gitignore` 的 `content/*.json` 之后补一行 `!content/你论文的id.json`（以及 `__detailed`）。
2. 或先 `git add -f content/你论文的id.json` 强制加入（推荐用方式 1，更持久）。

> 注：`content/papers.json`（serve.py 生成的索引）已取消跟踪，属生成物；任何人 clone 后运行
> `python3 scripts/serve.py --build-only` 或启动 webapp 即会自动重建。

---

由 opencode 协助搭建。核心思想：**AI 决定信息类型，CSS 决定视觉，证据让解读可信。**

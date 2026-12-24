# 🧠 Zotero Paper Coach

让你的 AI Agent 用**大白话**给论文、财报/商业长文、网页文章和 EPUB 电子书做词解、标跳过提示与重点标注，放进 Zotero 直接读；也能反过来只读拉出你自己划过的线，陪你继续搞懂没看明白的地方。

<p align="center">
  <img src="./docs/assets/banner.png" alt="Zotero Paper Coach 头图：几页带彩色高亮和边注标记的论文，中间是项目名" width="100%" />
</p>

[![CI](https://github.com/RZX00/zotero-paper-coach/actions/workflows/ci.yml/badge.svg)](https://github.com/RZX00/zotero-paper-coach/actions/workflows/ci.yml)

## 🔍 实际效果

![ReAct 论文第 1 页被标注后的样子：绿色是背景和定义，黄色是核心主张，粉色是限制，蓝色是证据数字，橙色是可复用的句子](./docs/assets/demo-react-annotated.png)

上图是一篇真实论文：ReAct（Yao 等，ICLR 2023，[arXiv 2210.03629](https://arxiv.org/abs/2210.03629)，CC BY 4.0）。按快速抓重点、中文人话边注标注全文：14 处高亮落在第 1、3、6、8、9 页，零匹配失败。

> **[主张]** 这篇论文核心是让模型边想边做，把“思考”和“动作”交替写出来，而不是先闷头想完再做。
> **[限制]** 这里说的毛病是纯思维链（CoT）的问题，不是 ReAct 自己的短板；它自己的短板在第 6 页。
> **[证据]** ALFWorld 成功率高 34 个百分点、WebShop 高 10 个百分点（绝对差值，不是百分比倍数）。

## ✨ 支持的 4 类阅读材料

| 材料 | 怎么处理 | 放进 Zotero 怎么看 |
|---|---|---|
| **PDF**（论文 / 财报 / 研报） | `extract_pdf_outline.py --summary` 先看书签和扫描件检测 → `annotate_pdf.py` 写入高亮内嵌边注 | 默认 **不双写重复黄色便签**（Zotero 左栏干净）；字符级匹配防截断、保护负号和数字区间 |
| **EPUB 电子书** | `annotate_epub.py` 纯标准库解包，在难词/难段下方插柔和的 `<aside>` 人话词解小框 | 输出新文件 `.annotated.epub`（原书不动），亮暗主题都能看，`--clean` 可一键清除 |
| **网页长文 / HTML / Markdown** | `ingest_to_pdf.py` 排版成带页码和目录书签的 A4 PDF（嵌入本地图片，并报告跳过的远程图片；可选配合 `defuddle` 抓公开网页），再标高亮 | 一键导入 Zotero 11 并可指定分类和标签 |
| **你在 Zotero 里自己划的线** | `zotero_read.py` 复制数据库到临时目录**严格只读**读取（通吃 PDF / EPUB / 网页快照） | 只针对你划过、标红或打问号的句子继续做人话拆解；PDF 链接用 `?annotation=<key>` 不跳错页 |

## 📌 状态与限制

- **能用在哪**：任何加载 Agent Skills 的 Agent（Claude Code、Codex、Antigravity 等）。
- **写在哪**：PDF 写进文件本体（默认先备份、只清本技能自己的旧标注）；EPUB 生成新副本插入行内词解小框；Zotero 读回全程严格只读，**绝不直接写 `zotero.sqlite`**。
- **不适合**：没有文字层的纯图片扫描件 PDF（只出导读和计划，不硬画框）；需要绕过登录或验证码的网页。
- **依赖**：仅 PDF 相关脚本需要 Python 3 和 PyMuPDF（推荐最新版；`1.25.3` 等旧版在少数 PDF 的 `rawdict` 提取上会偶发丢字）；`annotate_epub.py`、`import_pdf_to_zotero.py`、`zotero_read.py` 全部**零第三方依赖**。
- **数据去向**：本地脚本默认不联网（仅 `ingest_to_pdf.py` 传公开 URL 时抓取该网页，导入 Zotero 时只连本机 `127.0.0.1:23119` 并自动绕过系统代理）。

## 📦 安装

**推荐**：把这句话发给你的 Agent，它会按 [`docs/install.md`](./docs/install.md) 装到正确位置。

```text
帮我安装 Zotero Paper Coach：https://raw.githubusercontent.com/RZX00/zotero-paper-coach/main/docs/install.md
```

手动安装：把仓库里的 `zotero-paper-coach/` 整个复制到你的技能目录：

| Agent | 技能目录 |
|---|---|
| Claude Code | `~/.claude/skills/` |
| Codex / Antigravity 及通用 Agent | `~/.agents/skills/` |

## 🚀 常用指令

- **标论文或财报**：`用 zotero-paper-coach，按 business-finance 目标用大白话标注这篇 PDF：<路径>`
- **标 EPUB**：`用 zotero-paper-coach 给这本 EPUB 加人话词解小框：<路径.epub>`
- **抓公开长文进 Zotero**：`把这篇文章转成带人话标注的 PDF 导入 Zotero：<URL>`
- **读完反向陪读**：`拉我 Zotero 里刚刚那篇 PMF 的划线，针对我标红的地方用人话解释`

### 配置项

| 配置项 | 可选值 | 默认 |
|---|---|---|
| `goal` 阅读目标 | `beginner-learning`、`quick-read`、`exam-prep`、`literature-review`、`replication`、`citation-harvest`、`business-finance` 财报/商业长文精读 | `beginner-learning` |
| `style` 风格 | `mentor`、`top-student`、`critical-researcher`、`executive-brief` | `mentor` |
| `density` 密度 | `light`、`medium`、`heavy`、`teaching`（超过 40 页自动建议按章分批标） | `medium` |
| `color scheme` 配色 | `standard`（黄核心 / 蓝证据指标 / 粉限制风险 / 绿词解指路 / 橙可复用）、`minimal`、`research` | `standard` |
| `note-style` 边注位置 | `highlight`（内嵌进高亮，Zotero 不重复）、`icon`（仅黄色便签）、`both`（高亮+页边便签） | `highlight` |
| `rewrite mode` 重写方式 | `clean-coach-only`、`append`、`wipe-all`（清空全部标注，需当次确认） | `clean-coach-only` |

<details>
<summary>不经过 Agent，直接跑脚本</summary>

```bash
cp docs/demo/sample-paper.pdf demo.pdf
python3 zotero-paper-coach/scripts/annotate_pdf.py demo.pdf docs/demo/sample-highlights.json --backup --dry-run --strict
python3 zotero-paper-coach/scripts/annotate_pdf.py demo.pdf docs/demo/sample-highlights.json --backup
# 输出 6：6 处高亮（每处自带边注，Zotero 左栏不重复）；想额外在页边放黄色便签图标加 --note-style both（输出 12）
```

导入 Zotero（同时支持 `.pdf` 和 `.epub`；WSL2 上请改用 Windows 侧 Python 调用）：

```bash
python3 zotero-paper-coach/scripts/import_pdf_to_zotero.py demo.pdf --title "Demo" --collection "Reading List" --tags "paper-coach" --json
```

</details>

## 📁 仓库内容

```text
zotero-paper-coach/            可安装的技能目录
├── SKILL.md
├── references/                4 个精简参考文件（目标与人话规范 / 密度 / 导读模板 / Zotero 与回退）
└── scripts/
    ├── extract_pdf_outline.py   抽取文本、目录书签、扫描件检测、--pages 分页
    ├── annotate_pdf.py          字符级匹配写入 PDF 高亮与边注（支持 --dry-run、去重、负号区间保真）
    ├── remove_coach_annots.py   清理本技能写入的标注（默认保留用户标注）
    ├── ingest_to_pdf.py         HTML / Markdown / 公开 URL → 带图带书签的 A4 PDF
    ├── annotate_epub.py         纯标准库 EPUB 章节抽取与行内词解小框注入/清理
    ├── import_pdf_to_zotero.py  经本地连接器导入 PDF/EPUB（绕过代理、支持分类/标签）
    └── zotero_read.py           严格只读的 Zotero 查库定位与划线提取
docs/
├── DESIGN.md                  设计说明与 Zotero 11 Local API 调研记录
├── install.md                 给 Agent 读的安装说明
└── demo/                      示例 PDF 与标注计划
tests/                         6 套自动化回归测试（CI 在 Ubuntu/Windows + 双版本 PyMuPDF 上执行）
tools/pack_skill.py            确定性打包与一致性检查
```

## 📄 许可证

MIT，详见 [`LICENSE`](./LICENSE)。

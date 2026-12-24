# Reading goals, styles, and plain-language note rules

Pick the simplest combination that fits what the reader is trying to do. Default: `beginner-learning` / `mentor` / `medium` / `explain` / `standard` / `clean-coach-only`.

## Reading goals (`goal`)

| Goal | What the reader needs | Prioritize | Skip / minimize |
|---|---|---|---|
| `beginner-learning` | Understand the question, main findings, and unfamiliar terms | Research question, definitions, plain-language notes, reading order | Method minutiae too early |
| `quick-read` | Get the main point fast | Abstract core lines, contributions, 3–8 strongest results, major limitation, conclusion | Dense setup details |
| `exam-prep` | Remember structure and testable ideas | Definitions, frameworks, compare/contrast lines, short restatements | Anecdotes |
| `literature-review` | Position the work and cite responsibly | Gap statement, novelty claim, strongest evidence, scope limits, quotable lines | Background filler |
| `replication` | Reproduce procedure and evaluate risks | Data sources/splits, parameters, metrics, evaluation protocol, implementation caveats | High-level narrative |
| `citation-harvest` | Collect reusable claims without overclaiming | Scoped findings, quotable definitions, limitation lines constraining reuse | Loose summaries |
| `business-finance` | Read earnings reports, prospectuses, analyst reports, or business essays without drowning in jargon | Plain definitions of metrics (EBITDA, ARR, NRR, gross margin, burn multiple, cash flow, SBC), facts vs PR claims, risk factors, `[跳过]` on boilerplate/fictional stories | Legal boilerplate and filler stories |

A useful run preserves four anchors whenever the document contains them: one core claim, one key evidence anchor, one limitation/caveat, and one reusable takeaway.

## Styles (`style`)

- **`mentor`**: Guide a first-time reader generously with plain-language explanations and reading-order signposts.
- **`top-student`**: High-yield passages only; short, recall-friendly notes.
- **`critical-researcher`**: Surface assumptions, baselines, limitations, and overclaim risk (more pink/orange highlights).
- **`executive-brief`**: Sparse highlights covering only thesis, key evidence, and main limitation.

## Color schemes (`color_scheme`)

- **`standard`** (default):
  - `yellow` — core claim, must-read takeaway
  - `blue` — evidence, method, metric, benchmark
  - `pink` — limitation, risk, premise boundary, counter-example
  - `green` — definition, term explanation, reading-order orientation
  - `orange` — quotable or reusable takeaway
- **`minimal`**: `yellow` (must-read), `pink` (caution/limitation)
- **`research`**: same 5-color mapping as `standard`, tuned for citation accuracy and scope limits.

## Plain-language note templates

Write for someone who **does not understand this document yet**.

- **Reading map**: `[怎么读] 这篇 31 页，不用全精读。重点看 p.2–7 和 p.8–17；后面扫一眼各章数字表就行。`
- **Skip hint**: `[跳过] 这一段是作者编的虚构公司例子，想省时间可以直接跳到下一页的数字总结。`
- **Term explainer**: `[词解] NRR ≥ 100% = 不拉新客户时，老客户加买的钱能盖过流失掉的钱。burn multiple（烧钱倍数）= 每多挣 1 块钱年收入烧掉了几块钱。`
- **Plain-language translation**: `[人话] 作者想说的是：靠倒贴钱换来很多人排队，不叫产品做对了，只是在发钱。`
- **Premise / boundary**: `[前提] 这篇文章总结的是靠销售去卖的企业软件；放到按调用量付费的 AI 产品里，要另算算力成本。`
- **Core takeaway / evidence**: `[核心] 这里的重点不是客户喜不喜欢，而是离开你之后他会不会卡住。`

### Good vs bad note comparison

| Bad (jargon / lecturing / AI clichés) | Good (actually helps you read) |
|---|---|
| `[限制] 全文适用边界先钉死：这套方法论样本来自「销售驱动型 B2B SaaS」（重 ACV、续约、销售漏斗）。` | `[前提] 这篇文章总结的是靠销售去卖的企业软件，不是免费试用自然传播的产品。后面提到的毛利 80% 是按传统软件算的。` |
| `[限制] 全场最锋利的思想实验：「1 美元换 100 美元」会让需求和满意度爆表，但却是致命海市蜃楼。` | `[人话] 作者举这个例子是想说：靠倒贴钱（比如大量送免费额度、亏本低价）换来很多人排队，不叫产品做对了，只是在发钱。` |
| `[主张] 破掉「有 PMF / 没 PMF」二分法。创业者常因焦虑在二选一里自欺或乱改……` | `[核心] 作者不同意把「有没有找到市场」当成非黑即白的事，而是拆成 4 个阶段，每一阶段先抓一件事就行。` |
| `[基准] NRR >110%、燃烧倍数 1–3x、魔力数 >.75` | `[词解] 这里的 3 个词：NRR >110% 表示老客户第二年多花的钱超过流失；burn multiple 1–3x 表示每多挣 1 元年收入烧 1–3 元。` |

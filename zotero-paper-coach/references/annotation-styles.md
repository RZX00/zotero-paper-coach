# Annotation styles

Use this file to map user intent to annotation behavior.

## Styles

### mentor
Best for beginners and guided reading.

Behavior:
- prefer section-anchor highlights over many micro-highlights
- add plain-language notes generously
- explain why a passage matters
- include reading order nudges

### top-student
Best for exam prep and efficient study.

Behavior:
- mark high-yield passages only
- prefer concise notes
- emphasize definitions, result statements, and compare/contrast ideas
- add `[复述]` notes for memorable takeaways

### critical-researcher
Best for literature review and advanced reading.

Behavior:
- emphasize assumptions, limitations, evaluation weaknesses, baseline choices, and overclaim risk
- highlight gap statements and novelty claims
- add more pink and orange annotations than mentor mode

### executive-brief
Best for busy readers.

Behavior:
- annotate sparingly
- focus on abstract, contribution, strongest results, and one major limitation
- prefer short notes or none

## Color schemes

### standard
- yellow = claim/takeaway
- blue = evidence/method
- pink = limitation/risk
- green = orientation/definition
- orange = reusable quote

### minimal
- yellow = must-read
- pink = caution/limitation

### research
- yellow = claim
- blue = method
- pink = limitation
- green = concept/definition
- orange = quotable line
- underline-style note content should emphasize citation usefulness and scope boundaries

## Note templates (plain-language first)

Write for a reader encountering the paper for the first time.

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

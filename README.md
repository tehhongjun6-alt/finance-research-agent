# Finance Research Agent

[English](#english) | [中文](#中文)

---

## English

> **A learning project, built together with AI** to understand how AI agents work underneath.

### About the project

Finance Research Agent is an AI assistant for finance research. You ask a question in plain language, and it finds the answer in official data sources instead of relying on the model's memory. Every number is recorded with its date and source (type `detail` to see them).

You can use it in two places:

- **Terminal**: answers in Chinese, for Chinese-speaking users in Malaysia.
- **Telegram bot**: tap **中文** or **English** once, and every answer comes back in that language, whichever language you ask in.

### How it works

One question goes through four stages: **plan → research loop → answer check → memory**. The model does the thinking; code checks its work at every stage and has the final say.

```mermaid
flowchart TD
    U(["💬 Question<br/>Telegram or terminal"]) --> P["🧭 Planner<br/>split into sub-questions, pick tools"]
    MEM[("🧠 Memory<br/>pinned · key points · recent turns")] -.-> P
    MEM -.-> LOOP
    P -->|unclear| ASK(["❓ Ask back<br/>Need more information: ..."])
    P -->|clear| LOOP{{"🔁 Research loop<br/>max 10 rounds"}}
    LOOP -->|tool calls| T["🛠 Tools<br/>FRED · BNM · SEC EDGAR · Twelve Data"]
    T -->|results| LOOP
    LOOP -->|final answer JSON| FIX["🔧 Repair in code<br/>small problems fixed directly"]
    FIX --> CHK{"✅ Check in code<br/>format · numbers · length · language"}
    CHK -->|fails, max 2 rewrites| LOOP
    CHK -->|passes| OUT(["📤 Short reply<br/>full report kept for /detail"])
    OUT --> SAVE["💾 Save turn<br/>compress if memory is full"]
    SAVE --> MEM
    OUT --> FILES["📄 /summary · /slides · /ppt"]

    classDef model fill:#E8F0FE,stroke:#4C6EF5,color:#1B2A4E
    classDef code fill:#E6F7EC,stroke:#2F9E44,color:#123D1F
    classDef data fill:#FFF4E0,stroke:#F08C00,color:#4A2D00
    classDef io fill:#F3E8FF,stroke:#7048E8,color:#2B1660
    class P,LOOP model
    class FIX,CHK,SAVE code
    class T,MEM data
    class U,ASK,OUT,FILES io
```

<sub>🟦 model · 🟩 code checks · 🟧 data and memory · 🟪 input and output</sub>

| Stage | What happens |
|---|---|
| **1. Plan** | The model splits the question into sub-questions and picks tools for each. If something essential is missing (which country? which rate?), it asks back instead of guessing. Concept questions get a plan with no tools, so the agent answers directly. |
| **2. Research loop** | The model calls tools (10 of them: OPR, exchange rates, FRED series and search, stock prices, SEC filings, financials, filing reader), reads the results and decides whether it has enough. Three stop rules: the model fails, the same tool fails 3 times in a row, or 10 rounds pass. |
| **3. Answer check** | The final answer must be JSON: `reply` (chat answer, max 200 characters), `answer`, `data` (each figure with date, source, link), `explanation` (the model's own commentary, marked as unverified) and `limitations`. Code fixes small problems itself and sends real problems back to the model, at most twice. |
| **4. Memory** | The turn is saved. When memory gets too long, it is compressed (see [Memory](#2-memory)). |

**What code checks in every answer**

- Every number in `reply` and `explanation` must appear in `data`. Rounding, signs, units (亿, billion, trillion) and basis points (25 bp = 0.25 percentage points) are understood.
- Sentences whose numbers can't be found are deleted; a missing `reply` is filled from `answer`; a long `reply` is trimmed at a sentence boundary.
- The answer must be in the chosen language: Chinese in the terminal, 中文 or English in Telegram (share of Chinese characters vs. English letters).
- API keys and tokens are masked out of everything sent to the model, the logs and error messages.

### APIs used

The agent connects to one LLM API, four financial data APIs and the Telegram Bot API, all called directly over HTTP with `requests`, without the providers' SDKs.

**LLM**

| API | How it's used |
|---|---|
| **OpenAI-compatible Chat Completions** (`/chat/completions`, currently `deepseek-v4-flash`) | Planning, function calling (the model picks tools and arguments), and writing the final answer as structured JSON. Bearer-token auth; retries on rate limits and server errors |

**Financial data**

| API | Data | Auth |
|---|---|---|
| **FRED API** (St. Louis Fed) | US interest rates, Treasury yields, inflation, unemployment | API key |
| **Twelve Data API** | Daily stock prices and gold (XAU/USD) | API key |
| **SEC EDGAR API** | US company filings (10-K, 10-Q, 8-K) and XBRL financials: revenue, profit, EPS, assets | User-Agent header (name + email) |
| **Bank Negara Malaysia OpenAPI** | Malaysia OPR history, ringgit exchange rates | None |

**Chat**

| API | How it's used | Auth |
|---|---|---|
| **Telegram Bot API** | Long polling (`getUpdates`) for messages, `sendMessage` with inline buttons for the language choice, `sendDocument` for generated files | Bot token |

All keys live in a local `.env` file (see [`.env.example`](.env.example)) and are masked out of logs, error messages and traces.

### Features

#### 1. Telegram bot

Chat with the agent from your phone. It uses the same agent, memory and checks as the terminal.

<p align="center">
  <img src="docs/images/telegram-chat.jpg" width="640" alt="English conversation with the Telegram bot">
</p>
<p align="center"><sub>English mode: it asks back when "interest rate" is unclear, then answers follow-ups from memory (some messages omitted)</sub></p>

- **Short, chat-style replies** backed by data. Behind each reply the agent keeps a full report; `/detail` shows the figures, dates, sources, the model's commentary and the data limitations.
- **Asks back instead of guessing** when a question is unclear. Concept questions ("why do rate hikes usually push stocks down?") are answered without calling tools. It won't invent figures or recommend stocks.
- **Choose a language**: `/start` shows **中文** and **English** buttons. After you pick one, answers, follow-up questions and generated files all use that language, whichever language you ask in. Code checks the language of each answer and sends it back for a rewrite if it's wrong.
- **Private**: it only replies to the Telegram user IDs in `TELEGRAM_ALLOWED_IDS`, so nobody else can spend your model budget. Group chats are ignored.
- **One memory per chat.**

| Command | What it does |
|---|---|
| `/start`, `/language` | Choose 中文 or English |
| `/detail` | Data, commentary and limitations behind the last answer |
| `/new` | Start a new topic (clear memory; the language stays) |
| `/summary`, `/slides`, `/ppt` | Generate the file and send it in the chat |
| `/help` | List the commands |

<details>
<summary>/detail and file downloads</summary>

<p align="center"><img src="docs/images/telegram-detail.jpg" width="640" alt="/detail in Telegram"></p>
<p align="center"><img src="docs/images/telegram-files.jpg" width="640" alt="/summary, /slides and /ppt in Telegram"></p>

</details>

#### 2. Memory

The agent remembers the conversation, so follow-up questions work naturally:

```
你的问题：苹果 FY2024 的营收是多少？
答案：苹果公司 2024 财年（2023-10-01 至 2024-09-28）的营业收入为 3,910.35 亿美元。
你的问题：那利润呢？
答案：苹果公司 FY2024（2023-10-01 至 2024-09-28）净利润为 937.36 亿美元。
```

The follow-up "那利润呢？" ("What about profit?") doesn't name the company or year; the agent fills them in from memory.

Memory has no turn limit. When it gets too long, it is **compressed instead of cut off**: what was hard to find is kept, what is cheap to look up again is dropped.

**Three sections**, given to the model in this order before every new question:

| Section | What it keeps | Changed by |
|---|---|---|
| **Pinned** | Your stated preferences, word for word (e.g. "show amounts in ringgit"). Never compressed. | Only added to, never rewritten |
| **Key points** | Older turns that were hard to get, each as one structured entry | Rewritten only when it gets too long |
| **Recent turns** | The last turns as they were. The newest 3 are never compressed. | Only dropped by the hard cap |

**What happens when memory is full**

```mermaid
flowchart TD
    A(["New turn saved"]) --> B{"Over 15,000<br/>characters?"}
    B -->|no| DONE(["Done"])
    B -->|yes| C["Move the oldest turns out<br/>until under 7,500<br/>the newest 3 stay"]
    C --> D{"Classify each turn<br/>by code"}
    D -->|"A: simple lookup,<br/>clarification, error"| E["🗑 Drop<br/>cheap to look up again"]
    D -->|"B: read a filing, searched FRED,<br/>3+ tool calls, calculated figure"| F["📝 Key-point entry<br/>question · conclusion · numbers<br/>how it was found · discussion"]
    C --> G["🤖 Model reads the moved turns:<br/>picks preferences,<br/>completes short follow-up questions"]
    G --> H{"Code check:<br/>user's exact words?<br/>no new numbers?"}
    H -->|yes| PIN["📌 Pinned / full question"]
    H -->|no| REJ["❌ Rejected"]
    F --> K{"Key points over<br/>3,000 characters?"}
    K -->|no| ADD["Append"]
    K -->|yes| RW["🤖 Model rewrites<br/>the key points shorter"]
    RW --> RC{"Code check:<br/>short enough?<br/>no new numbers?"}
    RC -->|yes| USE["Use the rewrite"]
    RC -->|no| OLD["Drop the oldest entry instead"]

    classDef model fill:#E8F0FE,stroke:#4C6EF5,color:#1B2A4E
    classDef code fill:#E6F7EC,stroke:#2F9E44,color:#123D1F
    classDef keep fill:#FFF4E0,stroke:#F08C00,color:#4A2D00
    classDef drop fill:#FDECEC,stroke:#E03131,color:#5C1010
    class G,RW model
    class B,D,H,K,RC,C code
    class F,PIN,ADD,USE keep
    class E,REJ,OLD drop
```

How each step works:

1. **Trigger**: after each turn, if memory is over 15,000 characters, the oldest turns are moved out until it is under 7,500. The newest 3 turns are never moved out.
2. **Classify (code, not the model)**: a turn is worth keeping (B) if it read a filing, searched for a FRED series, made 3 or more tool calls, or has a figure calculated by the agent. Everything else (A) is dropped: a simple lookup is cheap to repeat.
3. **Key-point entry**: each B turn becomes a fixed-format entry: question, conclusion, numbers, how it was found (tool and key arguments) and what was discussed. **The numbers are copied by code from the data table**, so the model can't change them.
4. **Preferences**: the model picks out preferences from the moved turns. Code accepts one only if it is the user's exact words.
5. **Complete questions**: short follow-ups like "那利润呢？" are rewritten as full questions before they become key points. Code rejects a rewrite that adds a number.
6. **Key points too long**: over 3,000 characters, the model rewrites the whole section shorter. Code rejects the rewrite if it is still too long or contains a number that wasn't there before, and drops the oldest entry instead.
7. **Hard cap**: if memory is still too long (e.g. the recent turns alone are huge), the oldest turn is dropped, keeping at least the newest one.

The rule behind it: **the model understands and rewrites; code checks and has a fallback.**

Type `new` (or `/new` in Telegram) to clear all three sections and start a new topic.

#### 3. Summary

Type `summary` to turn the whole conversation into a Markdown report: key takeaways, the questions asked, a data table, source links and data limitations.

<details>
<summary>Example summary (from the Telegram conversation above)</summary>

<p align="center"><img src="docs/images/summary.png" width="640" alt="Markdown summary generated by the agent"></p>

</details>

#### 4. Slides

Type `slides` to turn the conversation into an animated web page (one HTML file): key-number cards, takeaways, a timeline, each question and answer, and the data table.

<p align="center">
  <img src="docs/images/slides-demo.gif" width="720" alt="HTML slides generated by the agent">
</p>
<p align="center"><sub>Generated from an English Telegram conversation about the Fed's target range</sub></p>

#### 5. PowerPoint

Type `ppt` to turn the conversation into a PowerPoint deck, with key-number cards, a timeline, a stock price chart and transitions between slides.

<p align="center">
  <img src="docs/images/ppt-demo.gif" width="720" alt="PowerPoint deck generated by the agent">
</p>
<p align="center"><sub>Generated from two questions about NVIDIA's stock price and revenue</sub></p>

<details>
<summary>All 10 slides</summary>

![All slides](docs/images/ppt-slides.png)

</details>

### Quick start

Needs Python 3 (tested on 3.14).

```bash
git clone https://github.com/tehhongjun6-alt/finance-research-agent.git
cd finance-research-agent
python -m venv .venv
.venv\Scripts\activate          # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your keys. `RELAY_BASE_URL`, `RELAY_API_KEY` and `MODEL` are required; each data source works once its own key is set.

```bash
python src/main.py                              # conversation mode
python src/main.py "马来西亚现在的 OPR 是多少？"   # ask one question
```

In conversation mode: `detail`, `new`, `summary`, `ppt`, `slides`, `exit`. Add `--verbose` to see planning and tool calls.

**Telegram bot**: create a bot with [@BotFather](https://t.me/BotFather), then set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_IDS` (your numeric Telegram user ID; separate several with commas) in `.env`.

```bash
python src/telegram_bot.py
```

The bot answers only while this program is running. Press Ctrl+C to stop it.

### Testing

**Offline tests** (no keys, no cost; the model and Telegram are faked):

```bash
python tests/test_validation.py
python tests/test_robustness.py
python tests/test_language.py
python tests/test_telegram.py
python evals/test_graders.py
```

**Eval suite**: 32 cases in 7 categories (basic lookups, regressions, multi-step, refusals and clarifying questions, follow-ups, reading filings, chat and language). It calls the real model, so it costs tokens. See [`evals/README.md`](evals/README.md).

```bash
python evals/run_eval.py
```

Latest run (2026-12-19, each case once): **31 / 32 passed**, including all 4 language cases. The one failure is a known issue: when one question has a clear part and an unclear part, the agent asks back about the unclear part and skips the clear one.

---

## 中文

> **这是一个学习项目，和 AI 一起搭建**，目的是搞懂 AI agent 的底层运作。

### 项目介绍

Finance Research Agent 是一个做金融研究的 AI 助手。用一般的话提问，它会去官方数据源找答案，而不是靠模型的记忆。每个数字都有记录日期和来源（输入 `detail` 查看）。

可以在两个地方用：

- **终端**：用中文回答，为马来西亚的华语用户设计。
- **Telegram 机器人**：点一次 **中文** 或 **English**，之后不管你用什么语言问，都用选定的语言回答。

### 运作原理

一个问题会经过四个阶段：**规划 → 研究循环 → 检查答案 → 记忆**。模型负责思考；每个阶段都由程序检查，程序说了算。

```mermaid
flowchart TD
    U(["💬 提问<br/>Telegram 或终端"]) --> P["🧭 规划<br/>拆成小问题，选好工具"]
    MEM[("🧠 记忆<br/>固定区 · 重点区 · 最近对话")] -.-> P
    MEM -.-> LOOP
    P -->|不清楚| ASK(["❓ 反问<br/>需要更多信息：..."])
    P -->|清楚| LOOP{{"🔁 研究循环<br/>最多 10 轮"}}
    LOOP -->|调用工具| T["🛠 工具<br/>FRED · BNM · SEC EDGAR · Twelve Data"]
    T -->|结果| LOOP
    LOOP -->|最终答案 JSON| FIX["🔧 程序修补<br/>小问题直接修"]
    FIX --> CHK{"✅ 程序检查<br/>格式 · 数字 · 长度 · 语言"}
    CHK -->|不合格，最多重写 2 次| LOOP
    CHK -->|合格| OUT(["📤 简短回答<br/>完整报告留给 /detail"])
    OUT --> SAVE["💾 存进记忆<br/>满了就压缩"]
    SAVE --> MEM
    OUT --> FILES["📄 /summary · /slides · /ppt"]

    classDef model fill:#E8F0FE,stroke:#4C6EF5,color:#1B2A4E
    classDef code fill:#E6F7EC,stroke:#2F9E44,color:#123D1F
    classDef data fill:#FFF4E0,stroke:#F08C00,color:#4A2D00
    classDef io fill:#F3E8FF,stroke:#7048E8,color:#2B1660
    class P,LOOP model
    class FIX,CHK,SAVE code
    class T,MEM data
    class U,ASK,OUT,FILES io
```

<sub>🟦 模型 · 🟩 程序检查 · 🟧 数据和记忆 · 🟪 输入和输出</sub>

| 阶段 | 做什么 |
|---|---|
| **1. 规划** | 模型把问题拆成小问题，每个小问题选好工具。缺了关键信息（哪个国家？哪种利率？）就反问，不乱猜。概念题的计划里没有工具，agent 直接回答。 |
| **2. 研究循环** | 模型调用工具（共 10 个：OPR、汇率、FRED 指标和搜索、股价、SEC 文件、财报、读文件），看结果，判断够不够。三个停止条件：模型出错、同一个工具连续失败 3 次、跑满 10 轮。 |
| **3. 检查答案** | 最终答案必须是 JSON：`reply`（聊天回答，最多 200 字）、`answer`、`data`（每个数字都有日期、来源、连结）、`explanation`（模型自己的补充，标明未经核实）、`limitations`。小问题程序自己修，真正的问题退回模型重写，最多 2 次。 |
| **4. 记忆** | 这一轮存进记忆。记忆太长就压缩（见[记忆](#2-记忆)）。 |

**程序在每个答案里检查什么**

- `reply` 和 `explanation` 里的每个数字，都要在 `data` 里找得到。四舍五入、正负号、单位（亿、billion、trillion）和基点（25 基点 = 0.25 个百分点）都会换算。
- 找不到出处的数字，整句删掉；缺 `reply` 就用 `answer` 补；`reply` 太长就从句子结尾整句截掉。
- 答案必须是选定的语言：终端是中文，Telegram 是你选的中文或 English（看中文字和英文字母的比例）。
- API key 和 token 会从送给模型的内容、log 和错误信息里遮蔽掉。

### 使用的 API

连接了 1 个 LLM API、4 个金融数据 API 和 Telegram Bot API，全部用 `requests` 直接通过 HTTP 调用，没有用这些 API 的官方 SDK。

**LLM**

| API | 用途 |
|---|---|
| **兼容 OpenAI 的 Chat Completions**（`/chat/completions`，目前用 `deepseek-v4-flash`） | 规划、function calling（模型选择工具和参数）、用结构化 JSON 写最终答案。Bearer token 认证；遇到限速和服务器错误会自动重试 |

**金融数据**

| API | 数据 | 认证 |
|---|---|---|
| **FRED API**（圣路易斯联储） | 美国利率、国债收益率、通胀、失业率 | API key |
| **Twelve Data API** | 每日股价、黄金（XAU/USD） | API key |
| **SEC EDGAR API** | 美国上市公司的文件（10-K、10-Q、8-K）和 XBRL 财报：营收、利润、EPS、资产 | User-Agent 标头（名字 + 邮箱） |
| **马来西亚国家银行 OpenAPI** | OPR 历史、令吉汇率 | 不需要 |

**聊天**

| API | 用途 | 认证 |
|---|---|---|
| **Telegram Bot API** | 用轮询（`getUpdates`）收消息，`sendMessage` 加内嵌按钮选语言，`sendDocument` 发送生成的文件 | Bot token |

所有 key 都放在本地的 `.env`（见 [`.env.example`](.env.example)），并且会从 logs、错误信息和 trace 里遮蔽掉。

### 功能

#### 1. Telegram 机器人

用手机跟 agent 聊天。机器人用的是跟终端同一套 agent、记忆和检查。

<p align="center">
  <img src="docs/images/telegram-chat.jpg" width="640" alt="跟 Telegram 机器人的英文对话">
</p>
<p align="center"><sub>英文模式：“利率”不清楚时先反问，之后的追问靠记忆回答（中间省略部分消息）</sub></p>

- **像聊天一样的简短回答**，背后有数据根据。每个回答后面都留着一份完整报告，`/detail` 可以看数字、日期、来源、模型补充说明和数据限制。
- **不清楚就反问**，不乱猜。概念题（“为什么升息通常会压低股市？”）直接回答，不调用工具。不编造数字，也不推荐股票。
- **选择语言**：`/start` 会出现 **中文** 和 **English** 两个按钮。选了之后，不管你用什么语言问，回答、反问和生成的文件都用这个语言。程序会检查每个回答的语言，不对就退回模型重写。
- **只给自己用**：只回应 `TELEGRAM_ALLOWED_IDS` 名单里的 Telegram 用户，别人用不了，不会花到你的模型费用。群组消息一律不理。
- **每个聊天一份记忆。**

| 指令 | 作用 |
|---|---|
| `/start`、`/language` | 选择中文或 English |
| `/detail` | 上一题的数据、补充说明和数据限制 |
| `/new` | 开新话题（清空记忆，语言不变） |
| `/summary`、`/slides`、`/ppt` | 生成文件，直接发到聊天里 |
| `/help` | 列出所有指令 |

<details>
<summary>/detail 和下载文件</summary>

<p align="center"><img src="docs/images/telegram-detail.jpg" width="640" alt="Telegram 里的 /detail"></p>
<p align="center"><img src="docs/images/telegram-files.jpg" width="640" alt="Telegram 里的 /summary、/slides、/ppt"></p>

</details>

#### 2. 记忆

agent 记得整段对话，所以可以自然地追问：

```
你的问题：苹果 FY2024 的营收是多少？
答案：苹果公司 2024 财年（2023-10-01 至 2024-09-28）的营业收入为 3,910.35 亿美元。
你的问题：那利润呢？
答案：苹果公司 FY2024（2023-10-01 至 2024-09-28）净利润为 937.36 亿美元。
```

追问“那利润呢？”没有说公司和年份，agent 会从记忆里补上。

记忆没有轮数上限。太长的时候会**压缩，而不是直接丢掉**：难查到的留下，随时可以再查的丢掉。

**分三区**，每次提问前按这个顺序交给模型：

| 区 | 存什么 | 怎么变 |
|---|---|---|
| **固定区** | 你说过的偏好，一字不改（例如“金额用令吉表示”）。永远不会被压缩。 | 只会增加，不会重写 |
| **重点区** | 比较难查到的旧问答，每一轮整理成一条固定格式的重点 | 太长时才重写 |
| **最近对话** | 最近几轮，原文保留。最新的 3 轮永远不压缩。 | 只有硬上限会丢 |

**记忆满了会怎样**

```mermaid
flowchart TD
    A(["存进一轮新对话"]) --> B{"超过<br/>15,000 字？"}
    B -->|没有| DONE(["结束"])
    B -->|超过| C["把最旧的几轮移出来<br/>直到少于 7,500 字<br/>最新 3 轮不动"]
    C --> D{"程序逐轮分类"}
    D -->|"A：简单查数、<br/>反问、出错"| E["🗑 丢掉<br/>随时可以再查"]
    D -->|"B：读过文件、搜过 FRED、<br/>调用 3 次以上工具、有计算数字"| F["📝 写成一条重点<br/>问题 · 结论 · 数字<br/>怎么查到的 · 讨论重点"]
    C --> G["🤖 模型看移出来的对话：<br/>挑出偏好、<br/>把简短追问补成完整问题"]
    G --> H{"程序检查：<br/>是用户原话吗？<br/>有没有多出数字？"}
    H -->|通过| PIN["📌 放进固定区 / 用完整问题"]
    H -->|不通过| REJ["❌ 不收"]
    F --> K{"重点区超过<br/>3,000 字？"}
    K -->|没有| ADD["接在后面"]
    K -->|超过| RW["🤖 模型把重点区<br/>重写得更短"]
    RW --> RC{"程序检查：<br/>够短吗？<br/>有没有多出数字？"}
    RC -->|通过| USE["用重写的版本"]
    RC -->|不通过| OLD["改成丢掉最旧的一条"]

    classDef model fill:#E8F0FE,stroke:#4C6EF5,color:#1B2A4E
    classDef code fill:#E6F7EC,stroke:#2F9E44,color:#123D1F
    classDef keep fill:#FFF4E0,stroke:#F08C00,color:#4A2D00
    classDef drop fill:#FDECEC,stroke:#E03131,color:#5C1010
    class G,RW model
    class B,D,H,K,RC,C code
    class F,PIN,ADD,USE keep
    class E,REJ,OLD drop
```

每一步怎么做：

1. **什么时候压缩**：每存一轮就检查。超过 15,000 字，就把最旧的几轮移出来，直到少于 7,500 字。最新 3 轮不会被移出来。
2. **分类（由程序判断，不靠模型）**：读过 SEC 文件、搜过 FRED 指标、调用 3 次以上工具、或者有 agent 自己算出来的数字，就算值得留（B）。其他的（A）丢掉，因为简单查数再查一次就有。
3. **写成重点**：每个 B 轮整理成一条固定格式的重点：问题、结论、数字、怎么查到的（用了哪个工具、关键参数）、讨论了什么。**数字由程序从数据表直接抄**，模型改不了。
4. **偏好**：模型从移出来的对话挑出你的偏好。程序只收你的原话，不是原话就不收。
5. **补完整问题**："那利润呢？"这种简短追问，写成重点之前先补成完整问题。补出原文没有的数字，程序就拒绝。
6. **重点区太长**：超过 3,000 字，就让模型把整个重点区重写得更短。程序检查：还是太长或多出原来没有的数字，就不用重写的版本，改成丢掉最旧的一条。
7. **最后一道保险**：压缩完还是太长（例如最近几轮本身就很长），就从最旧的一轮开始丢，至少留下最新的一轮。

背后的原则：**模型负责理解和改写，程序负责检查和兜底。**

输入 `new`（Telegram 里是 `/new`）会清空三区，开新话题。

#### 3. 总结报告

输入 `summary`，把整个对话整理成 Markdown 报告：重点、问过的问题、数据表、来源连结和数据限制。

<details>
<summary>总结报告示例（来自上面的 Telegram 对话）</summary>

<p align="center"><img src="docs/images/summary.png" width="640" alt="agent 生成的 Markdown 总结报告"></p>

</details>

#### 4. 网页简报

输入 `slides`，把对话做成有动效的网页（一个 HTML 文件）：关键数字卡、重点、时间轴、每一题的问答和数据表。

<p align="center">
  <img src="docs/images/slides-demo.gif" width="720" alt="agent 生成的网页简报">
</p>
<p align="center"><sub>根据一段英文 Telegram 对话（美联储利率区间）自动生成</sub></p>

#### 5. PPT

输入 `ppt`，把对话做成 PowerPoint 简报，有关键数字卡、时间轴、股价图，页与页之间有切换动效。

<p align="center">
  <img src="docs/images/ppt-demo.gif" width="720" alt="agent 自动生成的 PPT">
</p>
<p align="center"><sub>根据两个英伟达股价和营收的问题自动生成</sub></p>

<details>
<summary>全部 10 页</summary>

![全部投影片](docs/images/ppt-slides.png)

</details>

### 快速开始

需要 Python 3（在 3.14 测试过）。

```bash
git clone https://github.com/tehhongjun6-alt/finance-research-agent.git
cd finance-research-agent
python -m venv .venv
.venv\Scripts\activate          # macOS / Linux：source .venv/bin/activate
pip install -r requirements.txt
```

把 `.env.example` 复制成 `.env`，填入自己的 key。`RELAY_BASE_URL`、`RELAY_API_KEY`、`MODEL` 必填；各个数据源填了自己的 key 才能用。

```bash
python src/main.py                              # 对话模式
python src/main.py "马来西亚现在的 OPR 是多少？"   # 只问一题
```

对话模式里可以输入：`detail`、`new`、`summary`、`ppt`、`slides`、`exit`。加 `--verbose` 可以看到规划和工具调用。

**Telegram 机器人**：先用 [@BotFather](https://t.me/BotFather) 建一个 bot，再在 `.env` 填 `TELEGRAM_BOT_TOKEN` 和 `TELEGRAM_ALLOWED_IDS`（你的 Telegram 数字用户 ID，多个用逗号隔开）。

```bash
python src/telegram_bot.py
```

这个程序开着，机器人才会回应。按 Ctrl+C 停止。

### 测试

**离线测试**（不需要 key、不花钱；模型和 Telegram 都是假的）：

```bash
python tests/test_validation.py
python tests/test_robustness.py
python tests/test_language.py
python tests/test_telegram.py
python evals/test_graders.py
```

**Eval**：32 题，分 7 类（基本查数、回归题、多步骤、拒绝和反问、多轮追问、读文件、聊天和语言）。会调用真的模型，所以要花费用。见 [`evals/README.md`](evals/README.md)。

```bash
python evals/run_eval.py
```

最近一次（2026-12-19，每题跑 1 次）：**32 题通过 31 题**，4 道语言题全部通过。没过的那题是已知问题：一个问题里一半清楚、一半不清楚时，agent 会整题停下来反问，连清楚的那一半也没先查。

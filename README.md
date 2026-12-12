<div align="center">

# EBSearch · 一个主题，一份 B 站综述报告

**输入一个主题，拿到一份有引用、自适应排版的研究报告——素材来自全站最相关的 B 站视频。**

_Give it a topic; get one cited, adaptively-laid-out research report synthesized from the most relevant Bilibili videos._

[![License](https://img.shields.io/badge/license-MIT-green.svg)](#-license--许可)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED.svg)](Dockerfile)
[![Stdlib core](https://img.shields.io/badge/core-stdlib%20only-informational.svg)](pyproject.toml)
[![Status](https://img.shields.io/badge/status-running%20in%20prod-success.svg)](#)

[功能亮点](#-功能亮点--features) · [架构](#️-架构--architecture) · [快速开始](#-快速开始--quickstart) · [报告类型](#-自适应报告类型--adaptive-report-types) · [路线图](#-路线图--roadmap)

</div>

> 这是一个双产品套件的一部分 · *Part of a two-product suite:*
> [**AIVideoSummary**](https://github.com/oliver-zhang987/AIVideoSummary)（单个视频 → 摘要）+ **EBSearch**（一个主题 → 综述报告，本仓库，**复用**前者的后端）。

---

## 中文版

### 一个故事

你想搞懂一个主题——「大语言模型 RAG 检索增强」「向量数据库怎么选」——但 B 站搜索给你几十条视频，
你不可能一条条看完。**EBSearch** 替你做了：它在全站搜出最相关的视频，挑出最好的 N 个，
**复用 [AIVideoSummary](https://github.com/oliver-zhang987/AIVideoSummary) 后端**把每个视频各自摘要好，再用一个更强的模型
（DeepSeek 或通义千问）**合成一份带引用的报告**——而且会**根据主题类型自动换排版**：
教程给你带时间戳的步骤条，新闻给你时间线，对比给你表格，概念给你术语表，测评给你结论卡。

把「看几小时视频做调研」压缩成「读一页报告」。

### ✨ 功能亮点 / Features

| | 能力 | 说明 |
|---|---|---|
| 🔎 | **WBI 搜索** | B 站 `wbi/search/type`（WBI 签名 + cookies + UA/Referer），按相关性取候选 |
| 🏅 | **启发式排序** | 透明、确定、零依赖的打分：命中列 + 播放量 + 时长契合 + 新鲜度 + 位置衰减。**实测 `rank_score` 为空，故不依赖它** |
| 🤖 | **可选 LLM 重排** | 对启发式幸存者做一次廉价模型重排（出错则回退启发式顺序）|
| 🚪 | **成本闸门** | 时长/播放量硬过滤 + `max_videos` 上限——**先筛后摘**，不浪费 |
| 🔁 | **fan-out 摘要** | 每个视频复用 AIVideoSummary 后端 `/api/jobs`（并发、限流、字幕优先、缓存复用）|
| 🧠 | **一次强模型合成** | 用所选模型合成总览 / 子主题 / 共识 vs 分歧 / 逐视频亮点 / 推荐观看顺序 |
| 🎨 | **自适应排版** | 按报告类型（how-to / news / comparison / concept / review / general）切换版式 |
| 📎 | **可追溯引用** | 每条论断带 `[n]` 来源标注；可选证据卡从实际送入的摘要生成时间链接 |
| 👤 | **按用户历史** | 每个用户的报告独立持久化，重启不丢；可删除 |
| 📤 | **导出** | 报告可导出 PDF / Markdown / Obsidian 笔记 |

### 🎨 自适应报告类型 / Adaptive report types

主题先被分类（廉价 LLM + 离线关键词启发式兜底），合成与渲染都按类型切换：

| 报告类型 | 触发信号（示例）| 专属版式 |
|---|---|---|
| `how_to` | 怎么、如何、教程、搭建、入门 | 带时间戳的**有序步骤条** |
| `news` | 最新、事件、发布、新闻、时间线 | **时间线** |
| `comparison` | 对比、vs、哪个好、区别 | **对比矩阵表**（维度 × 对象）|
| `concept` | 是什么、原理、科普、为什么 | **术语表** |
| `review` | 测评、评测、值不值、开箱、体验 | **结论卡片**（结论/评分/优缺点）|
| `general` | 以上都不明显 | 默认结构化版式 |

### 🛠️ 工作原理 / How it works

![离线演示，从输入主题、并行摘要到核查共识与分歧的证据卡](docs/demo.gif)

> 演示使用虚构数据（synthetic），进度已加速。在已有 Python 3.9+、Node.js、Playwright、Chromium 和 FFmpeg 的环境中，从仓库根目录运行 `node docs/record-demo.cjs` 即可[离线复录](docs/record-demo.cjs)。可用 `DEMO_CHROMIUM` 指定本机浏览器可执行文件。脚本在无网络的浏览器上下文中回放[灯箱样例](tests/fixtures/cards_research.json)，无需启动服务或配置密钥。字体、浏览器和编码器版本会影响输出字节。

1. **搜索** —— WBI 签名搜全站，可选 LLM 查询扩展。
2. **排序 + 选取** —— 启发式打分 + 硬过滤，可选廉价 LLM 重排，取 top-N。
3. **fan-out 摘要** —— 每个视频调 AIVideoSummary 后端摘要（并发提交、轮询；人工字幕直接用，仅 AI 字幕在开启 ASR 时强制重新转写）。
4. **合成** —— 把所有逐视频要点打包成「证据包」，由合成模型生成报告。
5. **渲染** —— 按报告类型自适应渲染 Markdown（+ JSON），写入按用户历史。

### 🚀 快速开始 / Quickstart

```bash
# 1. 安装（核心仅标准库，零 pip 依赖；server/dev 需 extras）
pip install -e '.[server]'        # + FastAPI/uvicorn（API + Web UI）
# pip install -e '.[dev]'         # + pytest/httpx 跑测试

# 2. 配置
cp .env.example .env
#   关键：EBS_LLM_API_KEY（合成用），EBS_BACKEND_URL 指向运行中的 AIVideoSummary 后端
#        （默认 http://127.0.0.1:8010）；后端若设了 VS_API_KEY 则填 EBS_BACKEND_API_KEY

# 3. CLI（Markdown 打到 stdout）
ebsearch "大语言模型 RAG 检索增强"
ebsearch "向量数据库怎么选" --max 4 --duration 2 --rerank --out report.md

# 4. 起 API + Web UI（默认 0.0.0.0:8020；research() 约 1–2 分钟/主题）
python -m ebsearch.server.app        # 或：ebsearch-server
# 打开 http://localhost:8020/ ，输入主题 → 流式进度 → 渲染报告
```

```bash
# REST：起任务（HTTP 202）→ 轮询
curl -sX POST localhost:8020/api/research \
  -H 'Content-Type: application/json' \
  -d '{"topic":"大语言模型 RAG 检索增强","max_videos":4,"allow_llm_rerank":true}'
curl -s localhost:8020/api/research/<job_id>     # status / progress / markdown / report
```

**导出 Obsidian 笔记 / Obsidian export**

在新报告或历史报告顶部点击「导出 Obsidian」，将下载的 `.obsidian.md` 放入笔记库即可。
导出复用已有报告，不会重新请求摘要或合成。在 CLI 中用 `--obsidian` 可直接生成笔记文件。

```bash
ebsearch "向量数据库怎么选" --obsidian --out "向量数据库.md"
```

省略 `--out` 时输出到终端。YAML 属性包含 `title`、`generated_at`、`report_type`、
`tags` 和按来源顺序去重的 `source_bvids`。正文保留原报告的来源和时间戳链接，
例如点击 `05:00` 跳到原视频的第 300 秒。没有时间戳的报告仅保留已有引用。

**本地 MCP / Local MCP server**

用 Python 3.10+ 执行 `python -m pip install -e '.[mcp]'`，然后将以下 stdio 服务加入 MCP 客户端。
确保客户端能找到安装后的命令，并通过客户端的环境变量配置传入 `EBS_LLM_API_KEY`、
`EBS_BACKEND_URL`、`EBS_BACKEND_API_KEY` 等所需的 `EBS_*`。服务只读取进程环境，不自动读取工作目录的 `.env`。

```json
{
  "mcpServers": {
    "ebsearch": { "command": "ebsearch-mcp", "args": [] }
  }
}
```

调用 `research_bilibili_topic`，示例参数为 `{"topic":"向量数据库怎么选","max_videos":3}`。
工具直接运行本地研究管线，返回带来源和时间戳的 Markdown。可选的 `max_videos` 取值从 1 到
`min(EBS_MAX_VIDEOS, 10)`（默认 4）。仅供可信本地客户端使用，调用会消耗后端和模型额度，不经过 Web
账户计费或历史记录。请为工具调用预留数分钟。客户端取消时应发送 MCP 取消通知，若仅停止等待，
服务端无法感知。可设置 `EBS_MCP_TIMEOUT_SEC` 限制服务端等待时间（默认 600 秒）。

**开放 Agent Skill / Agent Skills**

将 [bilibili-research](skills/bilibili-research/SKILL.md) 所在的整个目录（含 `references/`）复制到目标项目的技能目录，例如 [Codex](https://developers.openai.com/codex/skills/) 的 `.agents/skills/` 或 [Claude Code](https://code.claude.com/docs/en/skills) 的 `.claude/skills/`。保留 `bilibili-research/SKILL.md` 这一层。客户端可按描述加载，也可显式选择技能。

先配置上述 MCP 服务或授权的 [Agent API](docs/AGENT_API.md)。技能只提供调用指引。可试问「综合 B 站多个视频对这个主题的不同看法，最多摘要两条，保留来源和时间点」。需要逐次覆盖证据卡、近期偏好或返回 JSON 时使用 Agent API。

**取消与结算**：网页点击「取消并返回」、新建报告或打开历史时，会请求取消当前任务。
关闭页面时浏览器也会尝试发送请求，无法保证送达。API 调用方可用创建者的令牌请求
`DELETE /api/research/{job_id}`，再用 GET 查询最终状态。取消后停止新摘要、分类和合成请求，
已提交的摘要继续查询结果。合成前取消的任务状态为 `cancelled`，只按完成的摘要条数扣积分，
退回其余预扣积分，历史中仅保存有内容的部分报告。已发出的合成请求若完成则正常结算。
MCP 同样无法撤回已发出的付费请求。

**跨主题复用摘要**：CLI、MCP 和 Web 都将入选视频交给同一个 videoSummary 后端。
每次提交仍会检查创作者屏蔽规则。字幕任务按视频标识、字幕内容、摘要模型和策略等复用，
ASR 路径也有后端缓存。请在**后端**开启 `VS_USE_CACHE`，将 `VS_CACHE_DIR` 指向用户数据目录下
的持久化目录（如 `~/.local/share/videosummary/summary-v1`，请先展开路径）。
`VS_CACHE_TTL_DAYS` 默认 30 天，过期后下次读取时失效。单独更新摘要提示词时请更换缓存目录版本。
同一视频仍须检索、取字幕和提交任务，每个新主题仍需合成。成本栏只统计后端明确返回
`from_cache=true` 的成功摘要。所有命中都带人民币估价时，按原始估价合计节省额。
缺价、外币或后端未报告命中（如部分 ASR 任务）时不推算金额。估算不改变账户积分规则。

**Docker**（生产里与 AIVideoSummary 后端共驻一机，走 `--network host` + nginx 终止 TLS）：

```bash
docker build -t ebsearch:latest .
docker run -d --name ebsearch --restart unless-stopped --network host -m 300m \
  --env-file .env \
  -v /opt/videosummary/cookies.txt:/app/cookies.txt:ro \
  -v /opt/ebsearch/data:/app/data \
  ebsearch:latest
# 容器默认绑定 127.0.0.1:8020（见 Dockerfile）。一键部署脚本见 deploy/deploy.sh
```

### 🔐 账户与额度 / Account & Credits

EBSearch 内置与 [AIVideoSummary](https://github.com/oliver-zhang987/AIVideoSummary) **共享的**、仅标准库的 `account` 包
（SQLite `users.db` + 手写 HS256 JWT + 积分账本 + OTP）：

- **统一登录**：手机号 + 邀请码 + 短信 OTP，**一次登录两边都认**——两个服务指向同一个 `users.db`，并导出相同的 `AUTH_PHONE_SALT` / `AUTH_JWT_SECRET`。
- **报告计费**：起任务时预扣 `base + per_video × N`（pro 合成模型再加价），失败全退，空结果只保留已调用的规划费。
- **价格环境变量可配**：`COST_REPORT_BASE`（默认 10）/ `COST_REPORT_PER_VIDEO`（默认 8）/ `COST_SYNTH_PRO_EXTRA`（默认 10）。

创建邀请码（管理脚本）：

```bash
python -c "from ebsearch.account import create_invite_code as c; print(c('WELCOME2026', 200, 100))"
```

### 🗺️ 关键环境变量

| 变量 | 默认 | 作用 |
|---|---|---|
| `EBS_BACKEND_URL` / `EBS_BACKEND_API_KEY` | `http://127.0.0.1:8010` / — | 复用的 AIVideoSummary 后端地址 + 服务密钥 |
| `EBS_LLM_API_KEY` / `EBS_LLM_BASE_URL` | — / `https://api.deepseek.com` | 合成/重排/扩展用的 LLM |
| `EBS_SYNTH_MODEL` | `deepseek-v4-pro` | 合成模型（那一次强模型调用）|
| `EBS_SYNTH_BASE_URL` / `_API_KEY` / `_PROXY` | — | 合成可换 provider 并经海外 relay（如 Groq gpt-oss-120b）|
| `EBS_RERANK_MODEL` / `EBS_SYNTH_FALLBACK_MODEL` | `deepseek-v4-flash` / 见说明 | 重排·扩展·分类用的便宜模型；合成备用模型（默认 DeepSeek 上为 `deepseek-v4-pro`，否则为 `EBS_RERANK_MODEL`）。`EBS_LLM_BASE_URL` 为阿里云 DashScope 时，未设置的模型默认 `qwen3.7-flash`，且请求体自动带 `enable_thinking: false` |
| `EBS_MAX_VIDEOS` | `4` | 每主题摘要的视频数（成本主闸门之一）|
| `EBS_DURATION_FILTER` | `2` | 时长筛选（0 全部 / 1 <10m / 2 10–30m / 3 30–60m / 4 >60m）|
| `EBS_ALLOW_ASR` | `false` | 仅 AI 字幕的视频是否强制 ASR 重转 |
| `EBS_QUERY_PLAN` | `false` | 一次便宜模型调用规划互补子问题，替代查询扩展 |
| `EBS_COMPRESS_EVIDENCE` | `false` | 合成前按主题抽取片段并合并跨视频重复观点 |
| `COST_QUERY_PLAN` | `0` | 使用规划时额外预扣的积分 |
| `EBS_ALLOW_LLM_RERANK` | `false` | 是否启用廉价 LLM 重排 |
| `EBS_HOST` / `EBS_PORT` | `0.0.0.0` / `8020` | 服务监听 |
| `EBS_SERVER_API_KEY` / `EBS_CORS_ORIGINS` | — / `*` | `/api/*` 服务密钥 / CORS |

**切换到 Qwen** 时，在 [`.env.example`](.env.example) 的副本中把 `EBS_LLM_BASE_URL` 改为
`https://dashscope.aliyuncs.com/compatible-mode/v1`，将对应的 DashScope 密钥填入 `EBS_LLM_API_KEY`。
`EBS_SYNTH_MODEL` 和 `EBS_RERANK_MODEL` 留空即可。若单独配置合成服务，请同时设置其地址、密钥和模型。
**部署升级注意**：直接运行 `./deploy.sh` 会将原来使用 DeepSeek 的部署切换到 Qwen，
覆盖合成、重排、扩展和分类设置。保留 DeepSeek 请显式运行 `LLM_PROVIDER=deepseek ./deploy.sh`。
使用 Qwen 时可设 `QWEN_ENV_FILE=<私有配置文件路径>`，文件权限建议为 0600，单独一行写
`DASHSCOPE_API_KEY=<密钥>`。脚本只读取该项，不执行文件内容。此默认值仅适用于部署脚本。

### 多视角检索与证据压缩

两个开关都默认关闭，可独立设置。下面的命令会运行完整研究流程，需要已配置的搜索、摘要和模型服务。

```bash
EBS_QUERY_PLAN=1 EBS_COMPRESS_EVIDENCE=1 ebsearch "如何搭建 RAG 知识库" --max 4
```

- **检索规划**使用 `EBS_RERANK_MODEL` 调用一次，最多输出 1,024 token。先搜原主题，再给 3–5 个互补子问题各搜一页。同一个 BV 可命中多个问题，去重时保留这些记录。硬过滤和可选重排后，优先选能覆盖最多新问题的视频，同分沿用原排序，仍受 `EBS_MAX_VIDEOS` 限制。覆盖只表示该视频出现在对应搜索结果中。
- 规划开启时取代 `EBS_QUERY_EXPAND`。缺少共享密钥、规划失败或有效问题不足 3 个时沿用常规搜索，不重试。问题列表见 `stages.questions`。成本栏与 `report.cost.planning` 单列规划请求次数、模型和服务商返回的 token 数，`report.cost.calls` 仍只统计合成。服务端有共享密钥且开启规划时预扣 `COST_QUERY_PLAN`，默认 0 积分。任务失败全退。空结果或取消时，若已发起规划请求（`planning.calls > 0`），保留一次规划费，即使规划未返回有效问题。取消时另计已完成的视频，合计不超过预扣额。
- **证据压缩**在本地按子问题匹配摘要中的章节和要点。没有规划时使用关键词和主题。每个视频保留 3–5 章（不足时全留）、最多 4 条要点和每章最多 2 条细节。跨视频文字相同的观点忽略空白差异后合并到 `shared`，`sources` 中的 `[n]` 或 `[n,start_sec]` 保留来源和入选章节时间。合成提示要求引用所有相关编号。数字、否定和措辞有别的观点分开保留。筛选可能遗漏细节，短输入也不保证节省 token。

### 同主题历史对比

在历史记录点「对比报告」，手动指定上次和本次两份同主题报告。网页和接口均去除首尾空白、合并连续空白并转小写，例如 Straße 与 STRAẞE 匹配，与 STRASSE 分开。对比仅在点击「对比所选报告」后执行。接口 `GET /api/history/{before_id}/compare/{after_id}` 仅读取当前登录用户的两份已完成存档，不发起搜索、摘要或模型调用，不扣积分。取消、合成失败、空报告与不同主题不可对比。

历史更正：提交 `841e7a6` 标题中的 casefold 应为 `lower()`，历史报告对比使用小写转换。

「本次新增引用」和「本次未再引用」按来源列表中的 BV 号计算。未再引用不代表视频被删除或观点被推翻。结论仅比较共识与分歧各自内部，先按引用 BV 集合分组，去掉编号和未变化文本，每组剩下唯一一对且 `difflib.SequenceMatcher` 相似度至少为 0.65 时才并列展示两版原文和各自的引用。纯编号重排没有变化。歧义、无效引用和超过 2,000 字的结论跳过。相似度只用于匹配文本。

### 优先近期

网页勾选「优先近期」，或在用户 / Agent 研究请求中传 `"prefer_recent": true`。CLI 可用 `--prefer-recent` 或 `EBS_PREFER_RECENT=1`。默认关闭。

仅在已有候选中预留至多一个席位。要求近 30 天内发布，标题和标签命中至少 60% 的原主题词（英文按完整词，中文含双字组合）。优先命中更多词，再按发布日期和综合分择优。仅该席可放宽播放门槛，仍执行时长限制。常规排序、可选重排和子问题覆盖照常进行，如目标视频未入选，优先使用空位，否则替换末位。日期未知或未来的视频不享受预留，无合格视频则沿用原序。开启后 `stages.selected` 记录每个入选 BV 的 `selection_reason`，成功摘要的来源列表也展示原因。

近期席位在子问题覆盖选完后分配。满额时，末位可能恰好是某个子问题的唯一来源。这里保留用户明确选择的近期优先级，避免悄悄改变原有排序。若更看重子问题覆盖，可关闭「优先近期」。

### 结论证据卡

在网页勾选「结论证据卡」，或在用户 / Agent 研究请求中传 `"evidence_cards": true`。CLI 可用 `--evidence-cards` 或 `EBS_EVIDENCE_CARDS=1`。默认关闭。

一次合成中，模型为共识、分歧各前两条选择支持、反对和仅作背景的片段 ID。默认从本次送入的章节或压缩后仍有时间的共享片段取摘要摘录，按 BV 生成时间链接。保留原有卡片预览长度，正文最多 100 个 Unicode 码点，截断时另加一个省略号，因此最长为 101 个码点。无有效片段时不展示卡片。每条结论同一 BV 计一次，角色冲突时剔除该 BV。无效 ID 和冲突记入 `report.evidence_issues` 并使离线闸门失败。支持者按搜索结果的 `mid` 去重，缺失身份单列。数字只描述本报告样本，角色由模型判断，需回看原视频核实。

用户和 Agent 研究接口省略可选开关时沿用环境配置，显式传 `false` 可关闭对应功能。网页按复选框状态显式提交 `prefer_recent`、`evidence_cards`、`allow_asr`、`query_expand`、`query_suggest`、`allow_llm_rerank`，未勾选时均为 `false`。

### 可选原文摘录

`EBS_VS_EVIDENCE=1` 让 videoSummary 随摘要返回匹配的字幕、语音转写或画面记录。默认关闭。旧后端缺少该视图时沿用摘要。独立开启 `EBS_EVIDENCE_CARDS=1` 后，卡片还能显示所选要点和章节条目的摘录及时间链接。画面记录可能由模型生成，检索匹配不能证明结论或发言人立场。开启后摘录会随合成输入发给模型，入选卡片的摘录也会进入报告、历史和导出。

详见[契约、重试边界和 token 估算](docs/video-evidence.md)。

### 离线引用评测

在仓库根目录使用 Python 3.9+ 即可回放虚构的研究样例，无需密钥、模型权重或联网。

```bash
python -m ebsearch.citation_eval tests/fixtures/rag_research.json --gate
python -m ebsearch.compare tests/fixtures/rag_research.json --plan
python -m pytest -q tests/test_research_golden.py  # 安装 dev extra 后可跑
python -m pytest -qs tests/test_default_bytes.py  # 需要本地含基准提交 6fbb1f8
node --test tests/web_features.test.cjs tests/web_poll.test.cjs  # Node 25 显式指定文件
```

第一条也接受包含 `report`（TopicReport 字典）与 `evidence`（合成提示中的原始证据包）的 JSON 文件。单独的报告没有独立证据，不能用于核验。默认只打印指标和问题明细，加 `--gate` 后缺少正文论断、引用无效、无支撑或合成未完成均返回非零退出码。金标测试对规划、重排、压缩的所有开关组合执行同一闸门。

- **Citation Recall** 为至少有一份有效支撑的论断占比。按中英文句末标点、分号和换行切分，跳过未引证的疑问句及含“可能”等限定词的句子。缺少引用的强断言记入 `uncited_strong_claims`，缺少任何有效支撑的论断记入 `unsupported_claims`。
- **Citation Precision** 为有效引用占全部引用的比例。逐次检查 `[n]`、步骤和视频时间链接，单视频要点、对比单元格和测评也可用所属 BV 作隐式引用。推荐理由和内容缺口只核对显式引用。来源顺序必须与证据的 `n` 和 BV 一致。时间范围采用左闭右开区间，优先用 `end_sec`，否则取下一章开始时间。末章或删减过章节的视频缺少结束时间时只认已知起点。
- **规则层只检查结构**，无法证明事实正确或引用内容能推出结论。需要语义评测时向 `evaluate` 注入返回布尔值的函数。普通引用传入对应视频的证据，带时间的引用只传对应章。以下 `entails` 由调用方实现，可接本地 NLI 或受控的 LLM judge，逐条判断，不足以推出结论时返回 `False`。

```python
from ebsearch.citation_eval import evaluate

def judge(claim, evidence):
    return entails(premise=evidence, hypothesis=claim)

metrics = evaluate(report, evidence_pack, judge=judge)
```

### 用真实模型做一次固定语料对比

`ebsearch.compare` 默认使用虚构样例中的固定回复。加 `--live` 会将示例主题和摘要发给共享模型服务并产生费用。先在环境中设置 `EBS_LLM_API_KEY`、`EBS_LLM_BASE_URL` 及该服务支持的 `EBS_SYNTH_MODEL`、`EBS_RERANK_MODEL`。命令只读进程环境，使用同一服务，不重试或回退。

```bash
unset EBS_SYNTH_BASE_URL EBS_SYNTH_API_KEY EBS_SYNTH_PROXY
python -m ebsearch.compare tests/fixtures/rag_research.json --live --plan
```

两次合成共用同一批视频摘要，分别发送常规和压缩证据包。`--plan` 额外调用一次便宜模型，只用子问题指导压缩。省略它可单测压缩。这里不访问 B 站或摘要后端，也不衡量搜索召回和选片质量。任一报告未通过规则闸门时命令返回非零，输出含两份指标及服务商返回的 `usage`。

按 ASCII 每 4 字符、其他每字符约 1 token 粗估，RAG 样例的两份完整合成输入分别约 1,317 和 1,228 token，减少约 7%。固定回复下两组 Recall、Precision 均为 1，均有 0 条无支撑论断。费用举例按三次调用合计输入 3,000、输出 6,300 token，假设每百万输入 ¥2、输出 ¥8，则约 **¥0.056**。这是假设单价，实际按各模型账单为准。两次合成的输出上限各为 8,000 token，规划另有 1,024 token，节省的合成输入可能低于额外规划开销。

---

## English

### The story

You want to understand a topic — "RAG for LLMs," "which vector database to pick" — but Bilibili
search hands you dozens of videos and you can't watch them all. **EBSearch** does it for you:
it searches the whole site for the most relevant videos, picks the best N, summarizes each one
by **reusing the [AIVideoSummary](https://github.com/oliver-zhang987/AIVideoSummary) backend**, then synthesizes **one cited report**
with a configurable model (DeepSeek or Qwen) — and **adapts the layout to the topic type**: a
timestamped stepper for how-tos, a timeline for news, a comparison table for matchups, a glossary
for concepts, verdict cards for reviews. Hours of watching, compressed into one page.

### ✨ Features

| | Capability | Notes |
|---|---|---|
| 🔎 | **WBI search** | Bilibili `wbi/search/type` (WBI-signed + cookies + UA/Referer), relevance order |
| 🏅 | **Heuristic ranking** | Transparent, deterministic, dependency-free score: hit-columns + play + duration fit + recency + position decay. **`rank_score` is NULL in practice — we don't rely on it** |
| 🤖 | **Optional LLM rerank** | One cheap-model rerank of heuristic survivors (falls back to heuristic order on error) |
| 🚪 | **Cost gates** | Hard duration/play prefilter + `max_videos` cap — filter *before* you summarize |
| 🔁 | **Fan-out summarize** | Each video reuses the AIVideoSummary backend `/api/jobs` (parallel, throttled, subtitle-first, cache reuse) |
| 🧠 | **One strong-model synthesis** | One synthesis call covers overview / themes / consensus vs. disagreement / per-video highlights / ranked watch list |
| 🎨 | **Adaptive presentation** | Layout switches by report type (how-to / news / comparison / concept / review / general) |
| 📎 | **Traceable citations** | Every claim carries an `[n]` source tag; timestamps may only come from the evidence pack, so they can't be invented |
| 👤 | **Per-user history** | Each user's reports persist independently across restarts; deletable |
| 📤 | **Export** | PDF / Markdown / Obsidian notes |

### 🛠️ How it works

1. **Search** — WBI-signed site-wide search, with optional LLM query expansion.
2. **Rank + select** — heuristic score + hard filters, optional cheap-LLM rerank, take top-N.
3. **Fan-out summarize** — call the AIVideoSummary backend per video (concurrent submit + poll; human subtitles used directly, AI-only captions re-transcribed via `force_asr` when ASR is enabled).
4. **Synthesize** — pack all per-video points into an evidence pack; the configured synthesis model produces the report.
5. **Render** — adaptive Markdown (+ JSON) by report type, saved to per-user history.

### 🚀 Quickstart

```bash
pip install -e '.[server]'                         # core is stdlib-only; server adds FastAPI/uvicorn
cp .env.example .env                                # set EBS_LLM_API_KEY + point EBS_BACKEND_URL at AIVideoSummary
ebsearch "大语言模型 RAG 检索增强"                   # CLI: Markdown to stdout
ebsearch "RAG" --obsidian --out RAG.md              # Obsidian note with YAML properties
python -m ebsearch.server.app                       # API + Web UI at http://localhost:8020
```

For Qwen, set `EBS_LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1` and
use the matching DashScope key as `EBS_LLM_API_KEY`. Blank synthesis and rerank models
default to `qwen3.7-flash` on DashScope with `enable_thinking=false`.

Docker: see the run command in the Chinese section above and `deploy/deploy.sh`. Mint an invite code:

```bash
python -c "from ebsearch.account import create_invite_code as c; print(c('WELCOME2026', 200, 100))"
```

### 🔐 Account & Credits

The same stdlib-only `account` package as [AIVideoSummary](https://github.com/oliver-zhang987/AIVideoSummary) (SQLite `users.db` +
hand-rolled HS256 JWT + credits ledger + OTP) gives **one unified login** (phone + invite code +
SMS OTP) across both products — one login works on both because they share the same `users.db`
and the same `AUTH_PHONE_SALT` / `AUTH_JWT_SECRET`. Reports are charged up front
(`base + per_video × N`, plus a pro-synthesis extra) and refunded on failure. Empty or cancelled jobs retain the fee for an attempted plan,
plus completed video charges for cancellations, capped at the preauthorization. All
costs are env-configurable (`COST_REPORT_BASE`, `COST_REPORT_PER_VIDEO`, `COST_SYNTH_PRO_EXTRA`,
and `COST_QUERY_PLAN`, default 0). Optional `EBS_QUERY_PLAN` and `EBS_COMPRESS_EVIDENCE`
are both off by default. See [offline evaluation](#离线引用评测) for replay commands.

---

## 🏗️ 架构 / Architecture

```mermaid
flowchart TD
    USER["👤 用户 / User<br/>(JWT login)"] -->|topic| API
    WEB["🌐 Web UI"] --> API
    API["⚙️ EBSearch FastAPI<br/>/api/research · /api/history · /api/auth"] --> SEARCH

    subgraph PIPE["Pipeline (research)"]
        SEARCH["🔎 Search · WBI<br/>(+opt query expand)"] --> RANK
        RANK["🏅 Rank + Select<br/>heuristic (+opt LLM rerank)<br/>cost gates: duration / play / top-N"] --> FANOUT
        FANOUT["🔁 Fan-out summarize<br/>(parallel, throttled)"] -->|/api/jobs| VS
        VS["⚙️ AIVideoSummary backend<br/>127.0.0.1:8010 · subtitle-first · cache"] --> CLASSIFY
        CLASSIFY["🏷️ Classify topic<br/>how-to / news / comparison /<br/>concept / review / general"] --> SYNTH
        SYNTH["🧠 Synthesize · ONE call<br/>DeepSeek / Qwen<br/>evidence pack → cited report"] --> RENDER
        RENDER["🎨 Adaptive render<br/>stepper / timeline / table /<br/>glossary / verdict cards"]
    end

    ACCT[("🔐 account<br/>shared users.db · JWT · credits")] -.-> API
    HIST[("👤 per-user history<br/>/app/data")] -.-> API
    RENDER --> OUT["✅ Cited Markdown report (+ PDF / MD export)"]
```

---

## 🔭 路线图 / Roadmap

- [x] 录制并附上演示 GIF（`docs/demo.gif`）/ Record & ship a demo GIF
- [ ] 报告内嵌可播放的时间戳跳转 / Inline playable timestamp jumps in the report
- [ ] 更多报告类型与版式（如学术综述 / 榜单）/ More report types & layouts
- [ ] 流式合成（边写边渲染）/ Streaming synthesis (render as it writes)
- [ ] 报告间的主题去重与增量更新 / Topic dedup & incremental report updates

---

## 📦 项目结构 / Layout

```
ebsearch/
  search/       WBI 签名搜索客户端 + 查询计划 + 字幕抓取（仅标准库）
  rank/         启发式打分 + 选取（可选 LLM 重排）
  classify/     主题分类 → 报告类型（LLM + 离线关键词兜底）
  summarize/    fan-out：复用 AIVideoSummary 后端逐视频摘要
  synthesize/   一次强模型合成 → 带引用的 TopicReport
  render/        按报告类型自适应渲染 Markdown、导出 Obsidian 笔记
  account/       与 AIVideoSummary 共享的登录 + JWT + 积分 + OTP（仅标准库）
  server/        FastAPI 应用 (/api/research, /api/history, /api/auth/*)
  mcp_server.py  本地 stdio MCP 主题研究工具
  pipeline.py    端到端编排：topic → report
deploy/         一键部署脚本（Docker + nginx + 共享 cookies/keys）
```

## 📄 License / 许可

MIT

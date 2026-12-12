# Changelog

本项目按 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 记录面向使用者和部署者的重要变化。

## [Unreleased]

### Added

- 网页可以取消研究，保留已完成的摘要。成本栏显示合成模型、服务商返回的 token 用量和确认复用的摘要数。只有所有命中都提供人民币估价时才显示预计节省金额。
- 可用 `EBS_QUERY_PLAN` 以一次模型调用规划 3–5 个子问题，替代查询扩展。选片优先覆盖不同子问题。`EBS_COMPRESS_EVIDENCE` 可在本地筛选片段并合并重复观点。
- `EBS_PREFER_RECENT` 可为近 30 天的高相关视频预留至多一个席位，并显示入选原因。满额时可能挤掉某个子问题的唯一来源。
- `EBS_EVIDENCE_CARDS` 可为共识与分歧标出支持、反对及背景材料，附来源和时间链接。`EBS_VS_EVIDENCE` 可独立请求 videoSummary 摘录。开启后摘录会进入合成请求，入选证据卡的内容也会随报告保存和导出。以上五个开关默认关闭。
- 网页可对比自己的两份同主题历史报告，查看引用来源增减和能明确配对的结论变化。对比仅读取存档，不调用模型、不扣积分。
- 网页可下载当前或历史报告的 Obsidian 笔记。命令行新增 `--obsidian`、`--prefer-recent` 和 `--evidence-cards`。
- 新增本地 stdio MCP 工具 `research_bilibili_topic`（Python 3.10+，可选依赖）和[研究技能](skills/bilibili-research/SKILL.md)，可按所需输出选择 MCP 或 [Agent API](docs/AGENT_API.md)。
- 新增离线引用核验、固定语料压缩对比和[使用虚构素材的网页演示](docs/demo.gif)。核验覆盖来源编号、章节时间和证据归属。

### Changed

- **部署升级**时，部署脚本默认使用 DashScope Qwen。继续使用 DeepSeek 须显式设置 `LLM_PROVIDER=deepseek`。应用直接启动时仍默认使用 DeepSeek。DashScope 请求关闭思考模式，支持单独指定合成回退模型。
- 网页和 Agent 研究接口新增可选的 `prefer_recent`、`evidence_cards`。省略开关时继承服务端设置，显式 `false` 可关闭。网页会提交全部六个复选框的布尔值，未勾选也会覆盖环境设置。
- HTTP 研究任务最多摘要 10 个视频。网页接口在预扣前拒绝超出 1–10 的显式上限。MCP 还受服务端视频上限和超时限制。已发出的请求仍可能计费。
- 网页研究启用规划且有共享模型密钥时，额外预扣 `COST_QUERY_PLAN`（默认 0 积分）。空报告或合成前取消时，按已完成的摘要和已尝试的规划结算，退回其余预扣。

### Fixed

- 取消后停止启动后续付费步骤。网页轮询遇到短暂故障会重试，凭据过期时停止轮询。
- 请求[原文摘录](docs/video-evidence.md)时，创建结果不明的任务不会重复提交。已有任务号时可重读，必要时退回摘要视图。
- 修复证据压缩后回退报告遗漏要点、特殊字符破坏笔记格式及 Python 3.9 收集测试失败的问题。

### Security

- 部署脚本只解析密钥的字面赋值，限制 DashScope 地址，并在容器缺少必要模型设置时报告失败。
- 网页、Markdown 和 Obsidian 中的证据卡按纯文本转义摘录，将控制字符与双向排版标记（包括 U+200E、U+200F 和 U+061C）逐个替换为空格。

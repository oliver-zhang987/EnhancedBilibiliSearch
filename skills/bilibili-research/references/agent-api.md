# Agent API

仅使用部署方指定的受信服务，以下路径从服务根起算。通过已配置的安全凭据发送 `Authorization: Bearer <agent-key>`，正文为 JSON。不要输出密钥或使用网页登录令牌。以下示例均为 synthetic。

仅列候选时用 `POST /agent/v1/search`，读取 `results`。此接口不调用模型，不代表已核查视频内容。

```json
{"query":"虚构灯箱 渐暗","limit":5}
```

生成报告用 `POST /agent/v1/research`。按需选字段，以下是需要核查近期观点且限制为两条摘要的示例。

```json
{"topic":"虚构灯箱是否适合默认开启渐暗","max_videos":2,"evidence_cards":true,"prefer_recent":true,"allow_asr":false,"wait":0,"format":"json"}
```

- `max_videos` 可设 1–10。`allow_asr` 为 false 时复用已有字幕，跳过无字幕视频。省略这些字段或其他研究开关时继承服务环境，显式值优先。
- `prefer_recent` 最多为近 30 天内的相关候选留一个位置。`evidence_cards` 请求结论卡。原文命中还取决于服务端 `EBS_VS_EVIDENCE` 和后端可用数据。报告会存入 Agent 历史。
- `wait` 为 0 时立即返回。`status` 为 `pending` 或 `running` 时保存 `job_id`，仅用 `GET /agent/v1/research/{job_id}?wait=60&format=json` 在调用方时限内轮询。每次都指定 `format`，默认返回 `markdown`。到期交还任务号，遇到 `error` 或 HTTP 429 时停止并说明原因。
- `done` 后读取 `report` 和 `n_summarized`。引用 [n] 对应 `report.sources` 的第 n 项（从 1 起），用其 `url` 标注来源。检查 `report.evidence_issues`，提示无效或冲突的证据。
- 若有 `report.evidence_cards`，按 `section` 和从 1 起的 `index` 对应结论。`support_count` 统计支持视频。`items` 的 `role` 为 `support`、`oppose` 或 `background`。用 `bvid` 和 `start_sec` 定位。有 `hits` 时逐条保留 `source`、`text` 和 `start`，否则将 `excerpt` 标为摘要摘录。

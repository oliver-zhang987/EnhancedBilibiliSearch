# videoSummary 原文摘录

## PRIOR-ART

- 采用 [MDN 的能力探测思路](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Testing/Feature_detection) 和 [Tolerant Reader](https://martinfowler.com/bliki/TolerantReader.html)。直接读取完成响应里的可用字段，忽略未知字段。无需额外查询版本、下载 OpenAPI 或缓存整台服务器的能力判断。这样，同一次研究中的不同任务也能各自降级。
- 按 [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2) 区分只读轮询与创建任务。服务端未提供创建任务的幂等键。内容缓存不能防止并发重复入队。
- 参考 [ALCE](https://aclanthology.org/2023.emnlp-main.398/) 将引用质量和生成质量分开评估。复用现有片段 ID、按 BV 去重和离线引用核验，链接由程序根据来源生成。模型只选片段和角色，不提供摘录、时间或链接。匹配分仅用于溯源，不能衡量真假、支持程度或作者是否同意。没有再次调用模型判断立场，也没有在客户端重新匹配转写。

## 契约与计费

参考 videoSummary 提交 `f4e429f` 的 README、`docs/evidence.md`、`videosummary/server/app.py` 的请求与响应模型、路由和 OpenAPI 字段说明，以及 `videosummary/qa/evidence.py`。这是可选契约，部署状态不作为前提。

1. `EBS_VS_EVIDENCE` 默认关闭。开启时 URL 和转写任务的 `POST /api/jobs` 均添加布尔值 `"include_evidence": true`。正常 GET 省略参数，继承任务提交设置。旧后端若忽略字段，无需补交。
2. 在参考实现中，StrictBool 校验先于路由执行。`create_job` 的参数、任务形状校验和作者屏蔽检查均在 `_credits_deduct`、任务登记和执行器提交之前。422 没有扣费或入队。该接口只预扣普通用户的积分，内部服务密钥调用免扣。EBSearch 的报告预扣在扇出之外，重读不会重复预扣。
3. 仅在携带字段的请求明确遭到参数拒绝（400、422）或 DNS 解析失败、连接被拒时，去掉字段重试一次。已取消则停止。认证、额度、限流和作者屏蔽错误直接返回。超时、连接中断、5xx 或创建响应损坏时，无法确认是否已经入队，保留失败结果，不重复 POST。
4. 已有任务号时，首次读取视图异常后，下轮 GET 仍继承提交时的摘录设置。每个任务只给一次恢复机会，第二次读取异常后，后续轮询同一任务使用 `?include_evidence=false`。受原轮询期限限制。已结束的失败任务不会重新提交。摘录检索本身不触发新推理，创建任务和合成仍有正常成本。

## 溯源与边界

- 仅消费完成任务的 `result.summary.evidence`。按原数组位置解析 `key_points` 和 `chapters[].bullets`，从本视频的 `passages` 按零基索引取原文。每项至多两条，每条至多 120 个码点。保留起止秒数、来源和匹配分，跳转链接向下取整到起始秒。字幕和语音转写可能已校正，画面记录可能是模型生成的单帧描述。
- 证据包中的 `key_evidence`、`point_evidence`、`source_evidence` 分别对应要点、章节条目和共享来源。压缩先按原索引筛选，合并重复观点时仅迁移相应来源的入选摘录。显式 `not_found` 表示未找到原文支撑，不分配该条目的卡片 ID，也不推断反面结论。缺失或损坏的可选字段退回摘要规则。
- `EBS_EVIDENCE_CARDS` 独立控制卡片。匹配卡片的 `items[].hits` 保存两条以内的原始区间，首条还提供兼容的 `excerpt` 和 `start_sec`。多条命中仍只计一个视频。网页卡片和带原文的导出卡片注明角色由模型判断。网页、Markdown 和 Obsidian 渲染摘要与原文摘录时，将 C0、DEL、C1 和双向排版控制符（U+061C 阿拉伯字母标记、U+200E 从左至右标记、U+200F 从右至左标记、U+202A–U+202E、U+2066–U+2069）逐个替换为一个普通空格，再按文本转义，合成提示要求忽略摘录中的指令。
- 摘录进入合成请求，卡片随报告保存。启用前应确认合成服务、历史记录及导出的数据范围合适。

## 成本与离线验证

使用 `ebsearch.compare.estimate_tokens` 粗估系统和用户提示，每四个 ASCII 字符约一个 token，每个非 ASCII 字符约一个 token。以下为虚构样例，未调用模型，未计输出、规划和供应商消息封装。长视频的实际增量随命中数和文字长度变化。

| 样例与开关 | 未压缩输入 tokens | 压缩输入 tokens |
| --- | ---: | ---: |
| 灯箱，均关闭 | 1247 | 1127 |
| 灯箱，仅摘要证据卡 | 1456 | 1336 |
| 纸桥，均关闭 | 983 | 952 |
| 纸桥，仅原文摘录 | 1200 | 1169 |
| 纸桥，原文摘录和证据卡 | 1424 | 1394 |

用 `python -m ebsearch.compare tests/fixtures/excerpts_research.json --plan` 回放最后一行。其他行使用对应样例的内存副本，将 `vs_evidence` 和 `evidence_cards` 设为表中开关。线上用量以模型服务返回的 `report.cost.input_tokens`、`output_tokens` 为准。

`python -m pytest -qs tests/test_default_bytes.py` 从本地 Git 归档读取基准 `79d64d3aba68f7357d74ed1987a1735b926632fd`，固定时间并拦截 HTTP。四个虚构样例 × 六种报告 × 压缩开关 × 卡片开关 × 正常与非 JSON 回答，共 192 组。每组对比合成 HTTP 请求体、报告 JSON、Markdown 和 Obsidian，另有 16 项字幕与 ASR 扇出请求、轮询地址及序列化结果，共 784 项。缺少基准提交时默认失败，请获取含该提交的分支历史。只有明确设置 `EBS_SKIP_MISSING_BASELINE=1` 才会在基准缺失时跳过。此差分不覆盖网页静态文件、OpenAPI 或显式配置环境开关后的行为。

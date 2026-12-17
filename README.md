# LangBot 个人助手

用 LangBot 接入本地调试聊天和个人微信 ClawBot。项目通过 Docker Compose 运行，聊天模型由本机 Ollama 提供，工具以独立的 Python MCP 服务运行。

- **个人待办**：新增、查询和完成待办，使用 SQLite 保存。本人微信私聊与本地调试共用一份待办。
- **城市天气**：通过 Open-Meteo 查询指定城市的当前天气。
- **微信简报**：LangBot 定时拉取黄金、比特币、汇率和微博热搜，发到本人私聊。正文显示北京和纽约当地时间，并提供人民币金价换算。
- **BI 预留单**：只读查询到期及期限超标的预留单，支持本地预览和企业微信群定时提醒。单据较多时发送 Excel 和摘要。

账号授权、聊天记录、数据库和生产定时配置保存在本机。预留单群推送使用独立的 `compose.reservation-group.yaml`，本地群绑定与规则覆盖放在 `.runtime/langbot/`，分别为 `reservation_group_binding.json`（`bot_uuid`、`workflow_uuid`）和 `reservation_term_rules.json`。群绑定指向已有的群推送验证工作流。

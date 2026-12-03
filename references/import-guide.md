# 官方导出与导入指南

部分产品的本地数据库经过加密（通过文件头确认，非标准 SQLite），本工具不会尝试破解。这些产品通过官方“导出”功能拿到数据后，再用内置的可复用导入器读取。

## 哪些来源需要导出

| 产品 | 本地状态 | 处理方式 |
| --- | --- | --- |
| TRAE（含 Trae CN / TRAE SOLO CN） | `database.db` 加密，文件头非 SQLite | 官方导出后导入 |
| 豆包桌面版 | 消息库 SQLCipher 加密，IndexedDB 为浏览器二进制封装 | 官方导出后导入 |
| WorkBuddy | 本地仅会话元数据，完整正文在云端 | 用云端/官方导出补正文；元数据已可读取 |

## 通用导出步骤

具体菜单名称随版本变化，以客户端实际界面为准，常见入口如下：

1. 打开目标客户端，进入“设置 / 偏好设置”。
2. 找到“数据 / 隐私 / 数据管理 / 关于”一类分区。
3. 选择“导出数据 / 导出对话 / 导出聊天记录”，选择时间范围与保存位置。
4. 若客户端支持单条对话导出，也可在对话列表的“更多（⋯）”菜单中选择导出。
5. 保存为 JSON、JSONL 或其打包的 zip；文本编码保持 UTF-8。

导出文件包含个人隐私，请保存在本机非同步目录，不要提交到公开仓库。

## 使用导入器

导入器支持单个 JSON / JSONL、包含这些文件的目录，或 zip 归档（zip 在内存中读取，不会解压落盘）：

```bash
python3 scripts/agent_pulse.py import 路径 --product trae --out trae_snapshot.json
python3 scripts/agent_pulse.py import 路径 --product doubao --out doubao_snapshot.json
```

`--product` 仅用于在结果里标记来源名称，可任意指定。导入器对字段名保持宽松，兼容常见导出结构：

- 一个对象内含 `messages` / `conversations` / `turns` 数组；
- 或每行 / 每个对象是一条消息，含 `role`（或 `author`）与 `content`（或 `text` / `message`），时间字段可为 `timestamp` / `ts` / `time`。

导入结果会经过规范化与理解，输出统一 JSON 快照，可与本地扫描结果对照或后续合并分析。

## 重复导入

导入器按内容生成稳定标识，重复导入同一文件不会产生新的有效会话；子 Agent 上下文与环境注入在规范化阶段过滤，不计入工作内容覆盖率。

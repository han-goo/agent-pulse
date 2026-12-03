# Agent 数据来源与存储位置

发现器不依赖硬编码名称，而是把产品规格表与真实文件头、启发式扫描结合。下表的 `home`、`appdata`、`local` 由 `core.data_dirs()` 按操作系统解析：

- Windows：`home`=用户目录；`appdata`=`%APPDATA%`；`local`=`%LOCALAPPDATA%`。
- macOS：`home`=用户目录；`appdata`/`local`=`~/Library/Application Support`；`config`=`~/.config`。
- Linux：`home`=用户目录；`appdata`/`config`=`$XDG_CONFIG_HOME` 或 `~/.config`；`local`=`$XDG_DATA_HOME` 或 `~/.local/share`。

## 可读来源

| 产品 | 典型存储位置 | 格式与读取深度 |
| --- | --- | --- |
| Codex CLI | `home/.codex/sessions/**/*.jsonl` | JSONL；过滤 `<environment_context>` 注入，读取真实用户/助手/工具消息 |
| Claude Code | `home/.claude/projects/**/*.jsonl` | JSONL；区分文本、工具调用/结果与子 Agent 上下文 |
| Cherry Studio | `appdata/CherryStudio/cherrystudio.sqlite` | SQLite；topic 关联 message，解析 `data.parts`，错误 part 单独标记 |
| WorkBuddy | `home/.workbuddy/workbuddy.db`、`home/.workbuddy/traces/**` | SQLite 元数据 + 追踪 span 助手输出；部分覆盖，完整正文需导出 |
| ZCode | `home/.zcode/v2/tasks-index.sqlite`、`home/.zcode/cli/rollout/**` | SQLite；任务标题、状态、项目根与 prompt |
| Cline / Roo Code | `home/Documents/<Vendor>/tasks/**` | task.md 与 ui_messages.json |
| Gemini CLI | `home/.gemini/**/*.json`、`.jsonl` | 防御式 JSON/JSONL 解析 |
| 编辑器（VS Code/Cursor/Windsurf） | `appdata/<Editor>/User/workspaceStorage/**` | 仅工作区索引，标记为 index-only，不计正文覆盖 |

## 加密来源（导出后读取）

| 产品 | 典型存储位置 | 特征 |
| --- | --- | --- |
| TRAE（含 CN/SOLO） | `appdata/Trae CN/ModularData/ai-agent/database.db` 等 | 文件头非 SQLite，本地加密 |
| 豆包桌面版 | `local/Doubao/User Data/**` | 消息库 SQLCipher，IndexedDB 为浏览器二进制封装 |

读取方式见 `import-guide.md`。

## 启发式与自定义路径

除规格表外，发现器会扫描 `home`、`appdata`、`local` 下未登记但含 JSONL/SQLite 的目录，作为通用来源读取；配置中的 `extra_sources` 可显式加入自定义安装路径。已知产品的父目录不会被重复发现。

## 只读保证

- SQLite 一律以 `?mode=ro` 打开，文件仅读取，不修改原始数据。
- 单个文件损坏在来源内隔离并记录，不影响其余会话。
- 全程不联网；真实数据只留在本机，公开仓库使用合成样本。

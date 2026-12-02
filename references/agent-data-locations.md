# 反躺平证据来源参考（跨平台）

## 目录

- 标准目录约定
- 证据来源与解析深度
- 自定义数据源
- 已知限制

## 标准目录约定

| 平台 | 配置目录 | 应用数据目录 |
|---|---|---|
| Windows | `%APPDATA%` | `%LOCALAPPDATA%` |
| macOS | `~/.config` | `~/Library/Application Support` |
| Linux | `$XDG_CONFIG_HOME`（默认 `~/.config`） | `$XDG_DATA_HOME`（默认 `~/.local/share`） |

## 证据来源与解析深度

| 来源 | 主要路径 | 解析深度 | 提供的证据 |
|---|---|---|---|
| 停滞检测 | 桌面、文档及各 agent 目录 | **深** | 最近推进性活动距今天数，超过阈值生成 stagnation 信号 |
| 个人文档 | 桌面、文档、下载目录 | **中** | 简历、计划、申请、证书、论文、目标、笔记类文件；文件名日期识别逾期/临近截止 |
| Claude Code | `~/.claude/projects/**/*.jsonl` | **深** | 搁置目标、未完成待办、历史 token 活动 |
| Codex CLI | `~/.codex/sessions/**/*.jsonl` | **深** | 搁置目标、历史活动 |
| Gemini CLI | `~/.gemini/**/*.json(.jsonl)` | **中** | 版本间结构有变化，容错提取角色与时间 |
| Cursor / Windsurf / VS Code | `…/<Editor>/User/workspaceStorage` | **中** | 工作区清单、项目路径、最近活跃；vscdb 仅读取键名摘要 |
| Cline / Roo Code | `~/Documents/<Vendor>/tasks/` | **中** | 任务标题、末尾错误/取消标记 |
| Aider | `~/.aider/` | **浅** | 输入历史与最近一条 |
| Continue | `~/.continue/sessions/*.json` | **中** | 会话角色与创建时间 |
| Crush | `~/.config/crush/` 等 | **浅** | 历史文件级活动 |
| OpenCode | `~/.local/share/opencode/` 等 | **浅** | 存储文件清单 |
| Git | 配置 roots + 会话 cwd 动态发现 | **深** | 搁置项目的未收尾改动、未推送成果、stash |

## 自定义数据源

没有专用适配器的工具在配置 `extra_sources` 中声明，通用适配器按 glob 列出文件并附带修改时间，宿主 agent 可自行打开解读：

```json
{
  "name": "my-internal-agent",
  "paths": ["~/.my-agent"],
  "glob": "**/*.jsonl"
}
```

## 已知限制

- 所有读取均为**只读**，不连接网络、不调用平台 API。
- 浏览器历史、游戏时长、手机使用时间通常有独立加密存储或位于其他设备，本地扫描无法可靠获取；不能仅凭电脑数据断言用户的全部时间去向，结论需结合用户自述。
- 编辑器深度状态封存在 SQLite/LevelDB 中，版本间结构不稳定，刻意只做工作区级提取。
- 时间戳缺失时按文件 mtime 兜底；存储格式变化时适配器降级为文件级信号，不会导致整体扫描失败。

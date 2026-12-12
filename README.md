# 个人行动教练 · Agent Pulse

把分散在多个 AI 助手里的对话按目标整理成时间线，找出还没解决的卡点，给出今天可执行的下一步。报告会列出来源和时间范围，证据不足时只列出有依据的建议。

## 在本机运行

使用 Python 3.10 或更高版本，只需标准库。在仓库根目录打开终端。若系统使用 `python3` 命令，请相应替换下文的 `python`。

```bash
python scripts/agent_pulse.py doctor
```

先检查识别到的来源和可读范围。确认可以处理这些对话后，再生成报告与快照。

```bash
python scripts/agent_pulse.py scan --md private/report.md --json private/snapshot.json
```

打开 `private/report.md` 查看建议。若目标已经完成，可以登记更正，下一次扫描会优先采用。

```bash
python scripts/agent_pulse.py correct completed "目标标题或ID"
```

## 只导入一份导出记录

无需运行扫描。将官方导出的文件放入本地 `imports/` 目录，按实际文件名和来源运行。

```bash
python scripts/agent_pulse.py import imports/chat.zip --product doubao --out private/imported_snapshot.json
```

支持 JSON、JSONL、目录和 ZIP。此命令单独生成会话快照，不会自动把它加入扫描报告。详见[导入指南](references/import-guide.md)。

## 隐私与数据范围

- 对话来源按只读方式访问。报告、快照和用户更正会写入本机。扫描会读取多个应用的历史记录，请只处理有权使用的内容。
- 快照与证据包可能包含对话原文和本机路径。请勿上传或加入同步目录。仓库已忽略上述示例目录和默认输出，自定义路径需要另行检查。
- 只有索引或加密数据时，工具无法还原完整对话。请核对报告末尾的覆盖情况。

## 开发与验证

用合成数据运行回归测试，无需提供个人记录。

```bash
python -B -m unittest discover -s tests -v
```

更多操作见[技能说明](SKILL.md)、[来源说明](references/agent-data-locations.md)和[优先级规则](references/priority-rubric.md)。

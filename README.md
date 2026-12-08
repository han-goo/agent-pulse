# 多智能体个人行动教练

**Agent Pulse** 只读扫描本机多个 AI Agent 的历史会话，把同一目标跨工具串成时间线，区分事实与推断，并生成带证据的下一步行动建议。

## 核心能力

- 发现 Codex、Claude Code、Cherry Studio、WorkBuddy、ZCode、TRAE、豆包、Cline、Gemini 等本机来源。
- 还原每个会话的意图、强调、尝试、产出、卡点与未决事项。
- 跨 Agent 聚合同一目标，过滤系统注入、重复上下文、一次性问答和已取消工作。
- 用户标记“已完成”“不重要”“无关”后，下一次扫描不再重复推荐。
- 仅使用 Python 标准库；真实会话和报告保留在本机。

## 快速开始

```bash
python3 scripts/agent_pulse.py doctor
python3 scripts/agent_pulse.py scan --md report.md --json snapshot.json
```

Windows 也可将 `python3` 换成 `py`。

## 用户画像配置

默认画像为 `medium` 并行工作量。可通过 JSON 配置覆盖一次性问答的陈旧天数和权重：

```json
{
  "parallel_workload": "high",
  "one_shot_stale_days": 21,
  "one_shot_weight": 0.25
}
```

在扫描配置中通过 `profile_path` 指向该文件：

```json
{
  "profile_path": "./profile.json"
}
```

然后运行：

```bash
python3 scripts/agent_pulse.py scan --config config.json
```

## 测试

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

测试使用临时目录和合成数据，不读取或修改真实个人会话。完整使用约束见 [`SKILL.md`](./SKILL.md)。

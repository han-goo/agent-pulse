#!/usr/bin/env bash
# Generate a fixture HOME simulating a stalled user with abandoned goals,
# personal documents (resume, plans, applications) and an idle git project.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)/fixtures"
rm -rf "$ROOT"
mkdir -p "$ROOT/.claude/projects/-home-user-project-alpha"
mkdir -p "$ROOT/.codex/sessions/2026/11"
mkdir -p "$ROOT/.gemini"
mkdir -p "$ROOT/Documents"
mkdir -p "$ROOT/Desktop"
mkdir -p "$ROOT/projects"

# --- Claude Code: abandoned goal with todos ---------------------------------
cat > "$ROOT/.claude/projects/-home-user-project-alpha/session-abc.jsonl" <<'EOF'
{"type":"user","message":{"role":"user","content":"做一个个人作品集网站"},"timestamp":"2026-11-18T09:00:00.000Z","cwd":"/home/user/portfolio","sessionId":"session-abc","isSidechain":false}
{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"我先搭页面骨架。"},{"type":"tool_use","name":"TodoWrite","input":{"todos":[{"content":"搭页面骨架","status":"completed"},{"content":"实现项目展示","status":"in_progress"},{"content":"部署上线","status":"pending"}]}}],"usage":{"input_tokens":1200,"output_tokens":300,"cache_read_input_tokens":4000,"cache_creation_input_tokens":800}},"timestamp":"2026-11-18T09:01:00.000Z","cwd":"/home/user/portfolio"}
{"type":"user","message":{"role":"user","content":"继续"},"timestamp":"2026-11-18T09:10:00.000Z","cwd":"/home/user/portfolio","isSidechain":false}
EOF

# --- Codex: idle rollout -----------------------------------------------------
cat > "$ROOT/.codex/sessions/2026/11/rollout-codex1.jsonl" <<'EOF'
{"type":"session_meta","payload":{"id":"codex1","cwd":"/home/user/study-notes","timestamp":"2026-11-16T14:00:00.000Z"}}
{"type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"整理数据结构笔记"}]}}
{"type":"event_msg","payload":{"type":"agent_message","message":"开始整理。"},"timestamp":"2026-11-16T14:02:00.000Z"}
{"type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{"input_tokens":2500,"output_tokens":900,"cached_tokens":3000}}},"timestamp":"2026-11-16T14:10:00.000Z"}
EOF

# --- Gemini: old history -----------------------------------------------------
cat > "$ROOT/.gemini/history.json" <<'EOF'
[{"role":"user","content":"写一个排序脚本","timestamp":"2026-11-15T10:00:00Z","cwd":"/home/user/practice"},{"role":"model","content":"已完成。","timestamp":"2026-11-15T10:05:00Z"}]
EOF

# --- Personal documents: resume, plan with near deadline, overdue application
echo "resume content" > "$ROOT/Documents/简历-2026版.docx"
echo "exam plan" > "$ROOT/Documents/六级备考计划-2026-12-19.docx"
echo "application" > "$ROOT/Documents/实习申请-2026-11-20.docx"
echo "todo" > "$ROOT/Desktop/寒假规划-2027-01-15.txt"

# --- Git repository: idle project with unfinished work -----------------------
git init -q "$ROOT/projects/alpha-service"
git -C "$ROOT/projects/alpha-service" config user.email t@t.t
git -C "$ROOT/projects/alpha-service" config user.name test
echo "print('hello')" > "$ROOT/projects/alpha-service/main.py"
git -C "$ROOT/projects/alpha-service" add main.py
git -C "$ROOT/projects/alpha-service" commit -q -m "initial"
echo "temp" > "$ROOT/projects/alpha-service/tmp.txt"
git -C "$ROOT/projects/alpha-service" add tmp.txt
git -C "$ROOT/projects/alpha-service" stash push -q -- tmp.txt
echo "print('work in progress')" >> "$ROOT/projects/alpha-service/main.py"

# Backdate the watched locations so the stagnation check fires (~10 days idle).
find "$ROOT/.claude" "$ROOT/.codex" "$ROOT/.gemini" "$ROOT/Documents" "$ROOT/Desktop" \
  -exec touch -d "10 days ago" {} +

echo "Fixtures created at $ROOT"

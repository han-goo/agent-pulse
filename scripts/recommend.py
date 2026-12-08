"""Recommendation engine: a prioritised, evidence-backed action list.

There are no domain quotas. Each goal contributes the action that best moves it
forward, ranked by impact on the user's stated goals, whether it unblocks other
work, distance to delivery and the cost of a single 5-30 minute step. If the
evidence supports fewer than twenty distinct actions, we report the real number
instead of padding it. User corrections suppress actions they have rejected.
"""
from __future__ import annotations

from models import (WORK_DURABLE, Conversation, Correction, GoalThread,
                    Recommendation)
from infer import Assessment

TARGET = 20


def build(assessments: list[Assessment],
          conversations: list[Conversation],
          corrections: list[Correction] | None = None) -> list[Recommendation]:
    corrections = corrections or []
    by_id = {c.id: c for c in conversations}
    candidates: list[Recommendation] = []
    for assessment in assessments:
        if _suppressed(assessment.thread, corrections):
            continue
        convs = [by_id[cid] for cid in assessment.thread.conversation_ids
                 if cid in by_id]
        if assessment.thread.work_kind != WORK_DURABLE:
            continue  # main list keeps only compounding, reusable work
        rec = _recommendation(assessment, convs)
        if rec:
            candidates.append(rec)
    candidates = _dedupe_actions(candidates)
    candidates.sort(key=lambda r: r.score, reverse=True)
    for rank, rec in enumerate(candidates, start=1):
        rec.rank = rank
    return candidates[:TARGET]


def _recommendation(assessment: Assessment, convs: list[Conversation]
                    ) -> Recommendation | None:
    thread = assessment.thread
    if assessment.stage == "abandoned":
        return None
    refs = _evidence_refs(thread, convs)
    if assessment.stage == "blocked":
        blocker = thread.repeated_blocker or "最后一个未解决的问题"
        action = f"针对「{thread.title}」的卡点做一次最小验证，确认它是否仍成立"
        rationale = (f"该目标重要性 {assessment.importance}，且卡点「{blocker[:50]}」"
                     "正在阻碍后续；一次验证比再收集方案更能解除阻塞")
        first_step = "用 5–30 分钟复现卡点，记录确切报错或当前现状"
        done_when = "定位卡点原因，或确认它已恢复并据此更新结论"
    elif assessment.stage == "deciding":
        action = f"为「{thread.title}」定下选择标准并在候选间拍板一次"
        rationale = f"重要性 {assessment.importance}；多轮方案未决，缺的是一次决定而非更多选项"
        first_step = "列出候选与你最看重的一条标准，限时做出选择"
        done_when = "形成一个明确选择并记录理由，后续工作可据此推进"
    elif assessment.stage == "near_delivery":
        action = f"完成「{thread.title}」的最后验证并交付现有成果"
        rationale = f"重要性 {assessment.importance}；已有产出，低成本收尾的回报高于重新开工"
        first_step = "跑一次验证或检查清单，列出交付前剩余项"
        done_when = "验证通过且成果处于可交付/可提交状态"
    else:
        action = f"为「{thread.title}」定义一个本周可完成的最小交付物并启动"
        rationale = f"重要性 {assessment.importance}；先锁定最小交付物避免发散"
        first_step = "写出最小交付物的一句话定义和第一个动作"
        done_when = "最小交付物明确且第一步已开始"
    score = assessment.importance + _stage_bonus(assessment.stage)
    return Recommendation(
        rank=0, action=action, evidence=refs, rationale=rationale,
        first_step=first_step, done_when=done_when,
        is_inference=assessment.stage in ("exploring",), score=round(score, 1))


def _stage_bonus(stage: str) -> float:
    return {"blocked": 12, "near_delivery": 10, "deciding": 6}.get(stage, 0)


def _evidence_refs(thread: GoalThread, convs: list[Conversation]) -> list[str]:
    refs = []
    for conv in sorted(convs, key=lambda c: c.last_active or ""):
        date = (conv.last_active or conv.started_at or "")[:10]
        clue = conv.title
        refs.append(f"[{conv.source} {date}] {clue}")
    return refs[:4]


def _dedupe_actions(recs: list[Recommendation]) -> list[Recommendation]:
    seen = set()
    out = []
    for rec in recs:
        key = rec.action[:24]
        if key in seen:
            continue
        seen.add(key)
        out.append(rec)
    return out


def _suppressed(thread: GoalThread, corrections: list[Correction]) -> bool:
    targets = {thread.id, thread.title}
    for correction in corrections:
        if correction.target in targets and correction.type in (
                "completed", "not_important", "unrelated"):
            return True
    return False

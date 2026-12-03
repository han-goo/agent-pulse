'''Build self-contained evidence briefs for agent semantic assessment.

The deterministic pipeline only records facts and rule signals. This module
packages every durable goal with the full body evidence (real user turns,
outputs, open decisions, blockers and timeline) so the calling agent can read
the actual conversation, reconstruct the goal in plain language and propose a
concrete next step. Nothing here is inferred: briefs carry verifiable evidence.
'''
from __future__ import annotations

from models import WORK_DURABLE, Conversation, GoalThread


def _conv_brief(conv: Conversation) -> dict:
    ins = conv.insight
    user_turns = [
        m.text for m in (conv.messages or [])
        if m.role == 'user' and not m.is_injected and m.text.strip()
    ]
    return {
        'id': conv.id,
        'source': conv.source,
        'cwd': conv.cwd,
        'started_at': conv.started_at,
        'last_active': conv.last_active,
        'status': conv.status,
        'user_turns': user_turns,
        'emphasis': [e.text for e in ins.emphasis],
        'outputs': [e.text for e in ins.outputs],
        'blockers': [e.text for e in ins.blocker],
        'open_decisions': [e.text for e in ins.open_decisions],
    }


def build_brief(threads: list[GoalThread],
                conversations: list[Conversation],
                only_durable: bool = True) -> list[dict]:
    by_id = {c.id: c for c in conversations}
    briefs = []
    for thread in threads:
        if only_durable and thread.work_kind != WORK_DURABLE:
            continue
        members = [by_id[i] for i in thread.conversation_ids if i in by_id]
        briefs.append({
            'thread_id': thread.id,
            'title': thread.title,
            'topic': thread.topic,
            'work_kind': thread.work_kind,
            'status': thread.status,
            'confidence': thread.confidence,
            'artifacts': thread.artifacts,
            'repeated_blocker': thread.repeated_blocker,
            'facts': thread.facts,
            'inferences': thread.inferences,
            'timeline': [
                {'date': e.date, 'source': e.source, 'event': e.event}
                for e in thread.timeline
            ],
            'conversations': [_conv_brief(c) for c in members],
        })
    return briefs

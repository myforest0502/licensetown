"""Opt-in 120-question PT study plan for one learner, no persistence mutation.

Daily study target: 60 foundation (35 physiology, 25 anatomy) + 60 other.
Question selection uses the bank and historical attempts; old wrong answers
are preferred when not too recent. Existing grading and tracking stay intact.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone


FOUNDATION_PLAN = {2: 35, 1: 25}
OTHER_COUNT = 60
SESSION_COUNT = 120


def _time(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime(1970, 1, 1, tzinfo=timezone.utc)


def select_personal_120_question_ids(attempts, *, question_ids=None, category_of=None,
                                     as_of=None):
    """Select exactly 120 distinct questions: physiology 35, anatomy 25, others 60.

    Re-attempts less than three days old are used only when there is no
    alternative supply within the same quota. The latest *correct* answer
    clears repair priority, but doesn't remove a question permanently.
    """
    from question_bank import question_ids as all_question_ids, get_category_small, get_question_tag, QuestionBankError
    bank_ids = list(question_ids if question_ids is not None else all_question_ids())
    cat = category_of or get_category_small
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    latest = {}
    for a in attempts:
        qid = str(a.get("question_id") or "").strip()
        if not qid:
            continue
        stamp = _time(a.get("answered_at") or a.get("attempted_at"))
        if qid not in latest or stamp >= latest[qid][0]:
            latest[qid] = (stamp, a.get("is_correct") is True)

    by_category = defaultdict(list)
    for qid in bank_ids:
        by_category[int(cat(qid))].append(qid)

    used = set()
    def ranked(qids):
        def score(q):
            record = latest.get(q)
            try:
                provisional = get_question_tag(q).get("tag_status") == "provisional_bulk"
            except (QuestionBankError, KeyError, ValueError, TypeError):
                provisional = False
            if record is None:
                return (0, 1 if provisional else 0, 1, datetime.min.replace(tzinfo=timezone.utc), q)
            when, correct = record
            recently_seen = when > now - timedelta(days=3)
            return (1 if recently_seen else 0, 1 if provisional else 0,
                    0 if not correct else 2, when, q)
        return sorted((q for q in qids if q not in used), key=score)

    selection = []
    for field, required in FOUNDATION_PLAN.items():
        options = ranked(by_category[field])
        if len(options) < required:
            raise ValueError("Not enough foundation questions for personal 120 plan")
        chosen = options[:required]
        selection.extend(chosen)
        used.update(chosen)

    # Fairly distribute other subjects, rather than only drawing from the
    # biggest bank field. Prefer stale wrong or unseen evidence in each field.
    other_fields = sorted(f for f in by_category if f not in FOUNDATION_PLAN)
    queues = {f: ranked(by_category[f]) for f in other_fields}
    others = []
    while len(others) < OTHER_COUNT:
        progressed = False
        for field in other_fields:
            queue = queues[field]
            if queue and len(others) < OTHER_COUNT:
                qid = queue.pop(0)
                if qid not in used:
                    others.append(qid)
                    used.add(qid)
                    progressed = True
        if not progressed:
            raise ValueError("Not enough other-subject questions for personal 120 plan")
    selection.extend(others)
    assert len(selection) == SESSION_COUNT and len(set(selection)) == SESSION_COUNT
    return selection

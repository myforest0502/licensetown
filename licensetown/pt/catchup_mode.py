"""Catch-up mode for the PT learner dashboard.

The existing strict Knowledge Node finish score and dated pace curve remain the
single progress authority. This module NEVER changes formal answers or mastery.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any

PACE_ANCHORS = (
    (365, 0.0), (240, 2.0), (180, 5.0), (150, 15.0),
    (120, 30.0), (90, 50.0), (60, 70.0),
    (30, 88.0), (14, 96.0), (0, 100.0),
)
ENTER_AT_LAG_DAYS = 10
GOAL_HORIZON_DAYS = 14


def progress_at_days(days: int | float | None) -> float | None:
    if days is None:
        return None
    days = float(days)
    if not math.isfinite(days):
        return None
    if days >= PACE_ANCHORS[0][0]:
        return PACE_ANCHORS[0][1]
    if days <= 0:
        return 100.0
    for (first_day, first_progress), (last_day, last_progress) in zip(
        PACE_ANCHORS, PACE_ANCHORS[1:]
    ):
        if last_day <= days <= first_day:
            t = (first_day - days) / (first_day - last_day)
            return first_progress + (last_progress - first_progress) * t
    return None


def equivalent_days(progress: float | None) -> float | None:
    if progress is None or not math.isfinite(float(progress)):
        return None
    p = max(0.0, min(100.0, float(progress)))
    if p <= PACE_ANCHORS[0][1]:
        return float(PACE_ANCHORS[0][0])
    if p >= 100:
        return 0.0
    for (first_day, first_progress), (last_day, last_progress) in zip(
        PACE_ANCHORS, PACE_ANCHORS[1:]
    ):
        if first_progress <= p <= last_progress:
            width = last_progress - first_progress
            t = (p - first_progress) / width if width else 0.0
            return first_day - (first_day - last_day) * t
    return None


def pace_lag(days_to_exam: int | None, finish_ratio: float | None) -> int | None:
    if days_to_exam is None or finish_ratio is None:
        return None
    days = equivalent_days(float(finish_ratio) * 100)
    if days is None:
        return None
    # JS Math.round(x) is floor(x + 0.5), not Python bankers rounding.
    return max(0, -math.floor(float(days_to_exam) - days + 0.5))


def daily_repair_goal(days_to_exam: int, finish_ratio: float, node_count: int) -> int:
    """A bounded workload suggestion, not a promise of day-zero recovery.

    Assumes a 'repairing -> repaired' +0.60 formal Node score as an optimistic
    unit of progress. Actual Qs may fail, be ineligible or require spaced proof.
    """
    horizon = min(GOAL_HORIZON_DAYS, max(1, int(days_to_exam)))
    target = progress_at_days(max(int(days_to_exam) - horizon, 0))
    now_percent = float(finish_ratio) * 100
    if not node_count or target is None:
        return 10
    needed_nodes = max(0, target - now_percent) * int(node_count) / 60.0
    per_day = max(10, math.ceil(needed_nodes / horizon / 10) * 10)
    return min(60, per_day)


def unresolved_wrong_question_ids(attempts) -> tuple[str, ...]:
    """Review queue: one question, one outstanding flag based on LAST attempt.

    Correct clears the question, incorrect or unknown keeps it. This is a
    short-term retry queue, NOT an override of formal Knowledge Node mastery.
    Attempts from superseded question-bank versions must be filtered by the
    caller before reaching this function.
    """
    def chronology(row):
        stamp = row.get("answered_at") or row.get("attempted_at")
        return (
            stamp.isoformat() if hasattr(stamp, "isoformat") else str(stamp or ""),
            str(row.get("event_key") or ""),
            int(row.get("attempt_position") or 0),
        )

    latest: dict[str, bool] = {}
    for item in sorted(attempts, key=chronology):
        question_id = str(item.get("question_id") or "").strip().upper()
        if question_id:
            latest[question_id] = (
                item.get("is_correct") is not True
                or item.get("answer_status") == "unknown"
            )
    # Retired/missing question IDs are not re-answerable. Do not imprison the
    # learner in catch-up with a question that the current bank cannot serve.
    from question_bank import question_ids
    playable = set(question_ids())
    return tuple(q for q, pending in latest.items() if pending and q in playable)


def prioritize_foundation_repair_ids(outstanding, question_count, category_getter=None):
    """Balance a learner's pending repair Qs: physiology 40%, anatomy 20%, others 40%.

    This changes selection order only, never the backlog, scoring, answer
    evidence, or the requirement to clear every last incorrect question.
    Quotas are best effort: missing categories are filled by other pending Qs.
    """
    from question_bank import get_category_small

    get_category = category_getter or get_category_small
    count = max(0, int(question_count))
    physiology, anatomy, other = [], [], []
    for question_id in outstanding:
        category = get_category(question_id)
        (physiology if category == 2 else anatomy if category == 1 else other).append(question_id)

    physiology_goal = (count * 4 + 5) // 10
    anatomy_goal = (count * 2 + 5) // 10
    anatomy_goal = min(anatomy_goal, count - physiology_goal)
    picked = physiology[:physiology_goal] + anatomy[:anatomy_goal]
    picked += other[:max(0, count - len(picked))]
    chosen = set(picked)
    # Fill any unused quota without repeating Qs. The remaining pool must
    # retain the learner's previous order; no question becomes inaccessible.
    picked += [q for q in outstanding if q not in chosen][:max(0, count - len(picked))]
    return picked[:count]


def select_wrong_question_session(
    attempts, question_count=10, *, audit_out=None, foundation_priority=False,
):
    """Only outstanding previously-wrong Qs; NO novel or Node-proxy questions.

    A last block may contain fewer than 10. Do not strand a learner because a
    strict spaced or repeat guard prevents answering their own wrong Q.
    """
    from question_bank import QuestionAvailabilityError, get_quiz_question, question_ids

    available = set(question_ids())
    outstanding = [
        q for q in unresolved_wrong_question_ids(attempts)
        if q in available
    ]
    picked = (
        prioritize_foundation_repair_ids(outstanding, question_count)
        if foundation_priority
        else outstanding[:max(0, int(question_count))]
    )
    if not picked:
        raise QuestionAvailabilityError("No pending wrong question remains")
    if audit_out is not None:
        audit_out.update({
            q: {
                "selection_reason": "last_answer_incorrect",
                "selection_group": "wrong_question_retry",
                "repair_evidence_quality": "same_question_retry",
            } for q in picked
        })
    return [get_quiz_question(q) for q in picked]


def _latest_transition(user_id: str):
    """Read latest phase and recovery baseline without querying all attempts.

    Return mapping with mode and lag_days. Older callers/test stubs that return
    just a mode string remain supported by get_catchup_status().
    """
    import database
    if database.database_is_available():
        with database.get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT mode, question_results FROM learning_events
                    WHERE user_id = %s AND qualification_id = 'pt'
                      AND mode IN ('catchup_started', 'catchup_recovered')
                    ORDER BY answered_at DESC, event_key DESC LIMIT 1
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                metadata = row[1] if isinstance(row[1], dict) else {}
                return {"mode": str(row[0]), "lag_days": metadata.get("lag_days")}
    events = database.get_learning_events(user_id)
    matches = [row for row in events if row.get("mode") in {
        "catchup_started", "catchup_recovered"
    }]
    matches.sort(key=lambda row: str(row.get("answered_at") or ""))
    if not matches:
        return None
    latest = matches[-1]
    metadata = latest.get("question_results") or {}
    if isinstance(metadata, str):
        import json
        try:
            metadata = json.loads(metadata)
        except (TypeError, ValueError):
            metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    return {"mode": str(latest["mode"]), "lag_days": metadata.get("lag_days")}


def calculate_catchup_status(
    days_to_exam: int | None,
    overall: dict[str, Any] | None,
    *,
    was_active: bool = False,
    wrong_question_ids=None,
    recovered_and_held: bool = False,
) -> dict[str, Any]:
    if not overall or days_to_exam is None:
        return {"active": False, "lag_days": None, "daily_goal": 0, "pending_nodes": 0}
    finish = overall.get("progress_raw")
    if finish is None:
        return {"active": False, "lag_days": None, "daily_goal": 0, "pending_nodes": 0}
    lag = pace_lag(days_to_exam, float(finish))
    if lag is None:
        return {"active": False, "lag_days": None, "daily_goal": 0, "pending_nodes": 0}
    states = overall.get("state_counts") or {}
    pending = int(states.get("repairing", 0)) + int(states.get("recheck_due", 0))
    # A one-question beginner cannot safely be treated as 200 days behind.
    # The exclusive mode requires enough real learner evidence to evaluate pace.
    insufficient_evidence = (
        overall.get("answer_count") is not None
        and int(overall["answer_count"]) < 100
    )
    if wrong_question_ids is not None:
        # User-requested retry contract: each correct LAST answer clears one
        # problem from the backlog; a wrong answer keeps it. Zero unlocks the
        # normal routes even if the separate conservative pace model lags.
        remaining = len(set(wrong_question_ids))
        active = bool(
            not insufficient_evidence and remaining > 0
            and not recovered_and_held
            and (lag >= ENTER_AT_LAG_DAYS or was_active)
        )
        # A 14-day planning horizon, recalculated as the retry backlog shrinks.
        # This target is a number of Qs to ATTEMPT, not an artificial score.
        goal = (
            min(200, max(1, math.ceil(remaining / GOAL_HORIZON_DAYS / 10) * 10))
            if active else 0
        )
        return {
            "active": active, "lag_days": lag, "daily_goal": goal,
            "pending_questions": remaining, "pending_nodes": pending,
            "finish_ratio": float(finish), "goal_is_estimate": True,
            "retry_queue_complete": remaining == 0,
        }
    # Legacy pure callers keep historical formal-state behavior.
    active = bool(
        not insufficient_evidence
        and (lag >= ENTER_AT_LAG_DAYS or (was_active and lag > 0))
        and pending > 0
    )
    node_count = int(overall.get("total_unique_canonical_nodes") or sum(
        int(value) for value in states.values()
    ))
    goal = daily_repair_goal(days_to_exam, float(finish), node_count) if active else 0
    return {
        "active": active, "lag_days": lag, "daily_goal": goal,
        "pending_nodes": pending, "finish_ratio": float(finish),
        "goal_is_estimate": True,
    }


def get_catchup_status(
    user_id: str,
    days_to_exam: int | None,
    overall: dict[str, Any] | None,
    *,
    record_transition: bool = False,
    wrong_question_ids=None,
) -> dict[str, Any]:
    """Compute once with the existing formal dashboard progress, optionally persist.

    Fail-open on unavailable transition history: never trap a learner in a
    locked study UI without a reliable way to recover.
    """
    initial = calculate_catchup_status(
        days_to_exam, overall, wrong_question_ids=wrong_question_ids,
    )
    lag = initial.get("lag_days")
    latest_transition = None
    recovery_lag = None
    if user_id and lag is not None:
        try:
            record = _latest_transition(user_id)
            if isinstance(record, dict):
                latest_transition = record.get("mode")
                recovery_lag = record.get("lag_days")
            else:
                latest_transition = record
        except Exception:
            latest_transition = None
    was_active = latest_transition == "catchup_started"
    # A completed wrong-answer queue is a real milestone. Re-entering merely
    # because the independent conservative finish curve still says 12 days
    # behind would invalidate that achievement. Start another lock only if
    # the formal lag has worsened by TEN ADDITIONAL days since recovery.
    # Historical recovery events without a baseline stay unlocked (safe).
    recovered_and_held = False
    if wrong_question_ids is not None and latest_transition == "catchup_recovered":
        try:
            baseline = int(recovery_lag) if recovery_lag is not None else None
        except (TypeError, ValueError):
            baseline = None
        recovered_and_held = (
            baseline is None or lag < baseline + ENTER_AT_LAG_DAYS
        )
    status = calculate_catchup_status(
        days_to_exam, overall, was_active=was_active,
        wrong_question_ids=wrong_question_ids,
        recovered_and_held=recovered_and_held,
    )
    status["just_recovered"] = bool(
        was_active and wrong_question_ids is not None
        and status.get("pending_questions") == 0 and not status["active"]
    )
    # Keep the earned 'wrong-question retry completed' signal visible on later
    # visits. It is separate from the conservative long-term mastery score.
    status["recovery_complete"] = bool(
        wrong_question_ids is not None and status.get("pending_questions") == 0
        and (was_active or latest_transition == "catchup_recovered")
    )
    status["recovered_normal_mode"] = bool(
        latest_transition == "catchup_recovered" and recovered_and_held
    )
    # Not a change to formal pace: this zero refers ONLY to the repair backlog.
    status["repair_backlog_delay_days"] = (
        0 if status["recovery_complete"] else None
    )
    if record_transition and user_id:
        completed_queue = (
            wrong_question_ids is not None and status.get("pending_questions") == 0
        )
        event_type = (
            "catchup_started" if status["active"] and not was_active
            else "catchup_recovered" if (
                (completed_queue if wrong_question_ids is not None else lag == 0)
                and was_active
            )
            else None
        )
        if event_type:
            try:
                from database import record_activity_event
                record_activity_event(user_id, event_type, {
                    "lag_days": lag, "goal": status["daily_goal"],
                })
            except Exception:
                # The dashboard must remain accessible if activity logging fails.
                pass
    return status

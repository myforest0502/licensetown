"""Focused checks for the private 120-question foundation course."""
from datetime import datetime, timezone, timedelta

from licensetown.pt.personal_daily_120 import select_personal_120_question_ids


def test_exact_sixty_sixty_and_no_duplicates():
    bank = [f"P{i}" for i in range(55)] + [f"A{i}" for i in range(40)]
    bank += [f"O{i}" for i in range(100)]
    cat = lambda q: 2 if q.startswith("P") else 1 if q.startswith("A") else 18
    selected = select_personal_120_question_ids([], question_ids=bank, category_of=cat)
    assert len(selected) == len(set(selected)) == 120
    assert sum(cat(q) == 2 for q in selected) == 35
    assert sum(cat(q) == 1 for q in selected) == 25
    assert sum(cat(q) not in (1, 2) for q in selected) == 60


def test_recent_repeats_deferred_if_other_supply_exists():
    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    bank = [f"P{i}" for i in range(40)] + [f"A{i}" for i in range(30)]
    bank += [f"O{i}" for i in range(75)]
    cat = lambda q: 2 if q.startswith("P") else 1 if q.startswith("A") else 18
    attempts = [
        {"question_id": "P0", "answered_at": now - timedelta(hours=1), "is_correct": False},
        {"question_id": "A0", "answered_at": now - timedelta(hours=1), "is_correct": False},
        {"question_id": "O0", "answered_at": now - timedelta(hours=1), "is_correct": False},
    ]
    selected = select_personal_120_question_ids(
        attempts, question_ids=bank, category_of=cat, as_of=now,
    )
    assert not any(q in selected for q in ("P0", "A0", "O0"))


def test_bank_supply_failure_is_explicit():
    import pytest
    bank = [f"P{i}" for i in range(35)] + [f"A{i}" for i in range(24)]
    bank += [f"O{i}" for i in range(100)]
    cat = lambda q: 2 if q.startswith("P") else 1 if q.startswith("A") else 18
    with pytest.raises(ValueError, match="foundation"):
        select_personal_120_question_ids([], question_ids=bank, category_of=cat)


def test_live_bank_has_sufficient_supply():
    from question_bank import get_category_small
    selected = select_personal_120_question_ids([])
    assert len(selected) == 120
    assert sum(get_category_small(q) == 2 for q in selected) == 35
    assert sum(get_category_small(q) == 1 for q in selected) == 25
    assert sum(get_category_small(q) not in (1, 2) for q in selected) == 60


def test_opted_in_recommendation_uses_full_120_even_during_catchup(monkeypatch):
    import hashlib
    import app as app_module
    user_id = "local-course-test-learner"
    monkeypatch.setenv(
        "LT_PT_PERSONAL_120_USER_HASHES",
        hashlib.sha256(user_id.encode("utf-8")).hexdigest(),
    )
    monkeypatch.setattr(app_module, "get_question_attempts", lambda _user: [])
    monkeypatch.setattr(app_module, "current_user_catchup", lambda *_a, **_k: {"active": True})
    app_module.user_modes[user_id] = "study"
    messages = app_module.start_quiz(user_id, session_kind="adaptive_daily", question_count=30)
    session = app_module.study_sessions.pop(user_id)
    assert messages
    assert session["session_kind"] == "personal_daily_120"
    assert session["question_count"] == 120
    assert session["total_sets"] == 24
    from question_bank import get_category_small
    categories = [get_category_small(item["id"]) for item in session["all_questions"]]
    assert sum(c == 2 for c in categories) == 35
    assert sum(c == 1 for c in categories) == 25
    assert sum(c not in (1, 2) for c in categories) == 60

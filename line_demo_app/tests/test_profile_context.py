"""測試 profile_context.build_user_profile_context()。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from profile_context import build_user_profile_context


def _completed_profile(**overrides) -> dict:
    profile = {
        "line_user_id": "U1",
        "onboarding_status": "completed",
        "onboarding_step": None,
        "draft_profile": {},
        "current_supplements": ["紅麴"],
        "chronic_conditions": ["高血壓"],
        "allergies": ["魚類"],
        "special_conditions": [],
        "medication_or_diet_notes": ["低鈉飲食"],
        "consent_personalization": True,
        "consent_at": "2026-08-01T00:00:00+00:00",
        "last_reviewed_at": "2026-08-01T00:00:00+00:00",
        "deleted_at": None,
    }
    profile.update(overrides)
    return profile


def test_completed_and_consented_profile_is_available():
    context = build_user_profile_context(_completed_profile())
    assert context["profile_available"] is True
    assert context["profile_source"] == "line_self_reported"
    assert context["current_supplements"] == ["紅麴"]
    assert context["allergies"] == ["魚類"]
    assert context["profile_last_reviewed_at"] == "2026-08-01T00:00:00+00:00"


def test_none_profile_is_not_available():
    context = build_user_profile_context(None)
    assert context["profile_available"] is False
    for field in ("current_supplements", "chronic_conditions", "allergies", "special_conditions", "medication_or_diet_notes"):
        assert context[field] == []


def test_not_consented_profile_is_not_available():
    context = build_user_profile_context(_completed_profile(consent_personalization=False))
    assert context["profile_available"] is False


def test_incomplete_onboarding_is_not_available():
    context = build_user_profile_context(_completed_profile(onboarding_status="in_progress"))
    assert context["profile_available"] is False


def test_deleted_profile_is_not_available():
    context = build_user_profile_context(_completed_profile(deleted_at="2026-08-02T00:00:00+00:00"))
    assert context["profile_available"] is False


def test_fetch_failed_status_is_carried_through():
    context = build_user_profile_context(None, fetch_status="failed")
    assert context["profile_available"] is False
    assert context["profile_fetch_status"] == "failed"

"""Fairness rules and the per-booking fairness ledger. No AWS calls.

Run from backend/api:  python -m pytest tests
"""
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from src.core.fairness import FairnessEngine
from src.handlers.api import meetings

engine = FairnessEngine()


@pytest.mark.parametrize("offset, local_hour, utc_hour, day_shift", [
    (5.5, 10, 4, 0),    # India: 10:00 local = 04:30 UTC same day
    (-5, 21, 2, 1),     # New York: 21:00 local = 02:00 UTC next day
])
def test_candidate_slots_convert_local_hours_to_utc(offset, local_hour, utc_hour, day_shift):
    start = datetime.utcnow() + timedelta(days=2)
    slots = engine.generate_candidate_slots(
        start, start + timedelta(days=1), tz_offset_hours=offset, working_hours=[local_hour],
    )
    assert len(slots) == 1
    assert slots[0].hour == utc_hour
    assert slots[0].date() == (start + timedelta(days=day_shift)).date()


@pytest.mark.parametrize("impact, delta", [(-6.0, 15), (-5.0, 15), (-3.5, 8), (-1.5, -4), (0.0, -10)])
def test_impact_to_balance_delta(impact, delta):
    assert engine._impact_to_balance_delta(impact) == delta


def test_booking_keeps_the_fade():
    month_ago = (datetime.now() - timedelta(days=30)).isoformat()
    state = {"meetingLoadMetrics": {"fairness_balance": 30.0}, "lastUpdatedAt": month_ago}
    # 30 faded by 30% = 21, then a prime-time booking costs 10 → 11 (not 30 - 10 = 20).
    updated = engine.update_score_after_booking(state, 0.0)
    assert updated["meetingLoadMetrics"]["fairness_balance"] == 11.0
    assert updated["fairnessScore"] == 61.0


def test_meeting_confirms_only_when_every_invitee_accepted():
    m = {"participantUserIds": ["a", "b"], "acceptedBy": ["a"]}
    assert meetings._status_after_responses(m) == "awaiting"
    assert meetings._status_after_responses({**m, "acceptedBy": ["a", "b"]}) == "confirmed"
    assert meetings._status_after_responses({"participantUserIds": [], "acceptedBy": []}) == "confirmed"


@pytest.fixture
def ledger(monkeypatch):
    """Stub the DB: record fairness charges/refunds instead of writing them."""
    calls = {"charged": [], "refunded": [], "fail_write": False}

    def charge(uid, slot_utc, duration):
        assert slot_utc.tzinfo is None  # calendar + gap checks compare naive UTC
        calls["charged"].append(uid)
        return -10

    def write(request_id, meeting):
        if calls["fail_write"]:
            raise HTTPException(status_code=409, detail="raced")

    monkeypatch.setattr(meetings, "_apply_personal_fairness", charge)
    monkeypatch.setattr(meetings._meeting_repo, "update_meta", write)
    monkeypatch.setattr(meetings._user_repo, "reverse_fairness_delta",
                        lambda uid, d: calls["refunded"].append((uid, d)))
    return calls


def test_fairness_is_charged_once_per_booking(ledger):
    meeting = {"selectedSlotStart": "2026-12-17T09:00:00+00:00", "durationMinutes": 60}
    meetings._save_and_charge("m1", meeting, ["org", "bob"])
    meetings._save_and_charge("m1", meeting, ["bob"])  # double-click / re-accept after edit
    assert ledger["charged"] == ["org", "bob"]
    assert meeting["fairnessDeltas"] == {"org": -10, "bob": -10}


def test_lost_race_refunds_the_new_charges(ledger):
    ledger["fail_write"] = True
    meeting = {"selectedSlotStart": "2026-12-17T09:00:00Z", "fairnessDeltas": {"org": -10}}
    with pytest.raises(HTTPException):
        meetings._save_and_charge("m1", meeting, ["org", "bob"])
    assert ledger["refunded"] == [("bob", -10)]  # org's earlier charge stays


def test_unbooked_meeting_charges_nobody(ledger):
    meetings._save_and_charge("m1", {"selectedSlotStart": None}, ["bob"])
    assert ledger["charged"] == []

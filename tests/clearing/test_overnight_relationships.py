"""Synthetic firm-reference ownership, independent day and night eligibility."""

import json
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from atreides import reference_data
from atreides.clearing import trade_capture as module


def _register() -> reference_data.OvernightRelationshipRegister:
    assert hasattr(reference_data, "OvernightRelationshipRegister"), (
        "OVERNIGHT_RELATIONSHIP_REGISTER must own effective, separate reference rows"
    )
    return reference_data.OvernightRelationshipRegister.load()


def test_relationships_have_owner_and_independent_day_night_rows() -> None:
    register = _register()
    assert register.owner == "SYNTHETIC_CLEARING_REFERENCE_OPERATIONS"
    assert register.lookup("SYNTHETIC-QSR", "SYNTHETIC-MEMBER", "QSR", "REGULAR", date(2026, 12, 7))
    night = register.lookup(
        "SYNTHETIC-QSR", "SYNTHETIC-MEMBER", "QSR", "OVERNIGHT", date(2026, 12, 7)
    )
    assert night and night.session == "OVERNIGHT", "OVERNIGHT_RELATIONSHIP_SEPARATE"
    assert night.confirmed_by and register.sha256


def test_day_relationship_cannot_satisfy_overnight() -> None:
    register = _register()
    assert register.lookup(
        "SYNTHETIC-DAY-QSR", "SYNTHETIC-MEMBER", "QSR", "REGULAR", date(2026, 12, 7)
    )
    assert (
        register.lookup(
            "SYNTHETIC-DAY-QSR", "SYNTHETIC-MEMBER", "QSR", "OVERNIGHT", date(2026, 12, 7)
        )
        is None
    ), "OVERNIGHT_RELATIONSHIP_ABSENT: no day fallback"


def test_future_relationship_is_not_effective() -> None:
    register = _register()
    assert (
        register.lookup("SYNTHETIC-QSR", "SYNTHETIC-MEMBER", "QSR", "OVERNIGHT", date(2026, 12, 3))
        is None
    ), "OVERNIGHT_RELATIONSHIP_EFFECTIVE_DATE"


def test_unknown_kind_or_session_is_refused() -> None:
    register = _register()
    for kind, session in (("9A", "OVERNIGHT"), ("QSR", "NIGHT")):
        with pytest.raises(ValueError, match="RELATIONSHIP_LOOKUP_VOCABULARY"):
            register.lookup("SYNTHETIC-QSR", "SYNTHETIC-MEMBER", kind, session, date(2026, 12, 7))


def test_relationship_source_pin_is_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = reference_data._RELATIONSHIP_PUBLICATION
    document = json.loads(original.read_bytes())
    document["source_sha256"] = "0" * 64
    changed = tmp_path / "relationships.json"
    changed.write_text(json.dumps(document))
    monkeypatch.setattr(reference_data, "_RELATIONSHIP_PUBLICATION", changed)
    with pytest.raises(ValueError, match="RELATIONSHIP_SOURCE"):
        _register()


def test_missing_overnight_relationship_keeps_report_accepted_and_opens_owned_break() -> None:
    capture = _capture("SYNTHETIC-DAY-QSR", "QSR")
    report = capture.reporting.submit("SYNTHETIC-TRADE")
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert report.accepted and not result.accepted and not result.guaranteed, (
        "OVERNIGHT_RELATIONSHIP_DETECTIVE"
    )
    assert result.reason == "OVERNIGHT_RELATIONSHIP_ABSENT"
    assert len(capture.relationship_breaks) == 1, "UNGUARANTEED_BREAK must be recorded once"
    broken = capture.relationship_breaks[0]
    assert broken.reported and broken.executed and not broken.guaranteed
    assert broken.counterparty == "SYNTHETIC-MEMBER" and broken.exposure == Decimal("1000")
    assert broken.owner and broken.escalation_at > broken.opened_at
    assert broken.resolution == "OPEN" and broken.synthetic
    capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT")
    assert len(capture.relationship_breaks) == 1, "UNGUARANTEED_BREAK duplicate retry"


def test_agu_skips_overnight_validation_with_pinned_guidance() -> None:
    capture = _capture("SYNTHETIC-AGU", "AGU")
    capture.reporting.submit("SYNTHETIC-TRADE")
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert result.accepted and result.guaranteed and not capture.relationship_breaks, (
        "AGU_EXCLUSION"
    )
    assert (
        result.relationship_source_sha256
        == "688c9bb5bbd5ecd578947bc1a07f597405494f600fadfa2ef3dbbdc5854bb063"
    )


def _capture(member: str, kind: str) -> module.TradeCaptureEmulator:

    assert "route" in module.StatedExecution.__dataclass_fields__, (
        "OVERNIGHT_RELATIONSHIP_DETECTIVE needs an independent execution route"
    )
    route = module.ClearingRoute(member, "SYNTHETIC-MEMBER", kind)
    trade = module.StatedExecution(
        "SYNTHETIC-TRADE",
        date(2026, 12, 7),
        "OVERNIGHT",
        "NASDAQ-OVERNIGHT-21",
        route=route,
        quantity=Decimal(10),
        price=Decimal(100),
        preventive_register_sha256=_register().sha256,
    )
    capture = module.TradeCaptureEmulator(
        venue_tape=SimpleNamespace(read=lambda trade_id: trade),
        opening_processing_dates={"SYNTHETIC-SENDER": date(2026, 12, 4)},
        now=datetime.fromisoformat("2026-12-06T21:05:00-05:00"),
    )
    capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    return capture


def test_stale_preventive_register_breaks_then_relationship_resubmission_resolves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = _capture("SYNTHETIC-QSR", "QSR")
    original = reference_data._RELATIONSHIP_PUBLICATION.read_bytes()
    document = json.loads(original)
    document["relationships"] = [
        row
        for row in document["relationships"]
        if not (row["member"] == "SYNTHETIC-QSR" and row["session"] == "OVERNIGHT")
    ]
    owned = tmp_path / "firm-owned-register.json"
    owned.write_text(json.dumps(document))
    monkeypatch.setattr(reference_data, "_RELATIONSHIP_PUBLICATION", owned)
    capture.reporting.submit("SYNTHETIC-TRADE")
    refused = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert refused.reason == "OVERNIGHT_RELATIONSHIP_ABSENT", "STALE_PREVENTIVE_REGISTER"
    broken = capture.relationship_breaks[0]
    assert broken.register_sha256 != broken.preventive_register_sha256, (
        "STALE_PREVENTIVE_REGISTER must preserve both copies"
    )
    owned.write_bytes(original)
    accepted = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert accepted.accepted and accepted.guaranteed, "RELATIONSHIP_RESUBMISSION"
    assert len(capture.relationship_breaks) == 1
    assert (
        capture.relationship_breaks[0].resolution == "RELATIONSHIP_ESTABLISHED_AND_RESUBMITTED"
    ), "UNGUARANTEED_BREAK_RESOLUTION"


def test_missing_independent_route_cannot_claim_a_guarantee() -> None:
    capture = _capture("", "QSR")
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert result.reason == "CLEARING_ROUTE_NOT_STATED" and not result.guaranteed, (
        "CLEARING_ROUTE_AUTHORITY"
    )


def test_cancellation_requires_an_independent_venue_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture("SYNTHETIC-DAY-QSR", "QSR")
    capture.reporting.submit("SYNTHETIC-TRADE")
    capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT")
    with pytest.raises(ValueError, match="OVERNIGHT_BREAK_CANCELLATION_NOT_ESTABLISHED"):
        capture.resolve_cancelled("SYNTHETIC-TRADE")
    trade = capture._venue_tape.read("SYNTHETIC-TRADE")
    monkeypatch.setattr(
        capture._venue_tape, "read", lambda trade_id: replace(trade, cancelled=True)
    )
    resolved = capture.resolve_cancelled("SYNTHETIC-TRADE")
    assert resolved.resolution == "TRADE_CANCELLED" and not resolved.guaranteed, (
        "VENUE_CANCELLATION_RESOLUTION"
    )
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert result.reason == "VENUE_EXECUTION_CANCELLED" and not result.guaranteed, (
        "CANCELLED_EXECUTION_GUARANTEE"
    )

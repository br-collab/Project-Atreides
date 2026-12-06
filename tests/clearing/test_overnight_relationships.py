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


@pytest.mark.parametrize("defect", ["unknown_source", "duplicate", "retired", "overlap"])
def test_owned_register_rejects_invalid_or_ambiguous_reference_rows(
    defect: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = json.loads(reference_data._RELATIONSHIP_PUBLICATION.read_bytes())
    expected = {
        "unknown_source": "RELATIONSHIP_SOURCE",
        "duplicate": "RELATIONSHIP_DUPLICATE",
        "retired": "RELATIONSHIP_EFFECTIVE_INTERVAL",
        "overlap": "RELATIONSHIP_AMBIGUOUS",
    }[defect]
    if defect == "unknown_source":
        document["source_file"] = "unknown.txt"
    elif defect == "duplicate":
        document["relationships"].append(document["relationships"][1])
    elif defect == "retired":
        document["relationships"][1]["retired_date"] = "2026-12-03"
    else:
        document["relationships"].append(
            {**document["relationships"][1], "effective_date": "2026-12-05"}
        )
    owned = tmp_path / "firm-owned-register.json"
    owned.write_text(json.dumps(document))
    monkeypatch.setattr(reference_data, "_RELATIONSHIP_PUBLICATION", owned)
    if defect == "unknown_source":
        read_bytes = Path.read_bytes
        primary = (
            Path(reference_data.__file__).parent
            / "customer_protection/rules/sources/sec-34-105565.txt"
        ).read_bytes()
        monkeypatch.setattr(
            Path,
            "read_bytes",
            lambda path: primary if path.name == "unknown.txt" else read_bytes(path),
        )
    with pytest.raises(ValueError, match=expected):
        register = _register()
        if defect != "overlap":
            return
        register.lookup("SYNTHETIC-QSR", "SYNTHETIC-MEMBER", "QSR", "OVERNIGHT", date(2026, 12, 7))


def test_agu_exception_refuses_modified_guidance(monkeypatch: pytest.MonkeyPatch) -> None:
    capture = _capture("SYNTHETIC-AGU", "AGU")
    original = Path.read_bytes

    def changed(path: Path) -> bytes:
        return b"tampered guidance" if path.name == "finra-24x5-reminder.html" else original(path)

    monkeypatch.setattr(Path, "read_bytes", changed)
    with pytest.raises(ValueError, match="AGU_EXCLUSION_SOURCE"):
        capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT")


def test_regular_session_does_not_require_an_overnight_relationship(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture("SYNTHETIC-DAY-QSR", "QSR")
    original = capture._venue_tape.read("SYNTHETIC-TRADE")
    monkeypatch.setattr(
        capture._venue_tape,
        "read",
        lambda trade_id: replace(original, session="REGULAR", session_row="NASDAQ-REGULAR-09"),
    )
    invalid = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert invalid.reason == "INVALID_SESSION_IDENTIFIER", "REGULAR_SESSION_IDENTIFIER"
    accepted = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="REGULAR"
    )
    assert accepted.accepted and not accepted.guaranteed and not capture.relationship_breaks, (
        "DAY_RELATIONSHIP_SEPARATE"
    )


def test_rejected_trade_cannot_change_venue_economics_on_resend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _capture("SYNTHETIC-DAY-QSR", "QSR")
    capture.reporting.submit("SYNTHETIC-TRADE")
    capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT")
    original = capture._venue_tape.read("SYNTHETIC-TRADE")
    monkeypatch.setattr(
        capture._venue_tape, "read", lambda trade_id: replace(original, quantity=Decimal(999))
    )
    with pytest.raises(ValueError, match="VENUE_TAPE_CONFLICT"):
        capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT")
    assert capture.relationship_breaks[0].exposure == Decimal(1000), "IMMUTABLE_EXECUTION_EXPOSURE"


def test_good_night_resend_resolves_current_date_break_before_guarantee() -> None:
    prepared = _capture("SYNTHETIC-QSR", "QSR")
    capture = module.TradeCaptureEmulator(
        venue_tape=prepared._venue_tape,
        opening_processing_dates={"SYNTHETIC-SENDER": date(2026, 12, 4)},
        now=datetime.fromisoformat("2026-12-06T21:05:00-05:00"),
    )
    refused = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert refused.date_break is not None and not refused.guaranteed
    capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    accepted = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert accepted.guaranteed
    assert hasattr(capture, "date_breaks"), (
        "DATE_BREAK_RESOLUTION requires owned current break state"
    )
    assert len(capture.date_breaks) == 1
    assert capture.date_breaks[0].resolution == "GOOD_NIGHT_MESSAGE_AND_RESUBMISSION", (
        "DATE_BREAK_RESOLUTION must precede a guarantee"
    )


def test_unguaranteed_break_is_live_workbench_priority_above_cost_only() -> None:
    from uuid import UUID

    from atreides.cockpit.clearing_cockpit import (
        BreakLeg,
        BreakTicket,
        ClearingCockpit,
        PortalRegime,
    )

    capture = _capture("SYNTHETIC-DAY-QSR", "QSR")
    capture.reporting.submit("SYNTHETIC-TRADE")
    capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT")
    assert "night_capture" in __import__("inspect").signature(ClearingCockpit).parameters, (
        "UNGUARANTEED_WORKBENCH"
    )
    cockpit = ClearingCockpit(night_capture=capture)
    cockpit._workbench.append(
        BreakTicket(
            break_id="SYNTHETIC-COST-ONLY",
            operation_id=UUID(int=1),
            regime=PortalRegime.CCP,
            leg=BreakLeg.FUNDING,
            detail="synthetic cost-only investigation",
            dsor_record_id=None,
            raised_at=datetime.fromisoformat("2026-12-06T20:00:00-05:00"),
        )
    )
    tickets = cockpit.workbench
    assert len(tickets) == 2 and tickets[0].break_id == capture.relationship_breaks[0].break_id, (
        "UNGUARANTEED_WORKBENCH_PRIORITY"
    )
    detail = json.loads(tickets[0].detail)
    assert (
        detail["owner"]
        and detail["exposure"] == "1000"
        and detail["reported"]
        and not detail["guaranteed"]
    ), "UNGUARANTEED_WORKBENCH_LINEAGE"
    # Resolution belongs to the clearing engine; the Workbench reads current state.
    trade = capture._venue_tape.read("SYNTHETIC-TRADE")
    capture._venue_tape = SimpleNamespace(read=lambda trade_id: replace(trade, cancelled=True))
    capture.resolve_cancelled("SYNTHETIC-TRADE")
    assert [ticket.break_id for ticket in cockpit.workbench] == ["SYNTHETIC-COST-ONLY"], (
        "WORKBENCH_RESOLUTION_READ_THROUGH"
    )


def test_owned_reference_publisher_changes_between_validation_and_resend(tmp_path: Path) -> None:
    original = reference_data._RELATIONSHIP_PUBLICATION.read_bytes()
    owned = tmp_path / "owned-relationships.json"
    owned.write_bytes(original)
    base = _capture("SYNTHETIC-QSR", "QSR")
    capture = module.TradeCaptureEmulator(
        venue_tape=base._venue_tape,
        opening_processing_dates={"SYNTHETIC-SENDER": date(2026, 12, 4)},
        now=datetime.fromisoformat("2026-12-06T21:05:00-05:00"),
        relationship_reader=lambda: reference_data.OvernightRelationshipRegister(
            publication_path=owned
        ),
    )
    capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    document = json.loads(original)
    document["relationships"] = [
        row
        for row in document["relationships"]
        if not (row["member"] == "SYNTHETIC-QSR" and row["session"] == "OVERNIGHT")
    ]
    owned.write_text(json.dumps(document))
    capture.reporting.submit("SYNTHETIC-TRADE")
    rejected = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert not rejected.accepted and len(capture.relationship_breaks) == 1, "OWNED_REFERENCE_RELOAD"
    owned.write_bytes(original)
    accepted = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert accepted.guaranteed and capture.relationship_breaks[0].resolution != "OPEN", (
        "OWNED_REFERENCE_RESUBMISSION"
    )

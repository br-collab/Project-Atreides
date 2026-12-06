"""NIGHT-1 clearing authority and sender-message controls, all synthetic."""

from datetime import date, datetime
from decimal import Decimal
from importlib.util import find_spec
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest


def api():
    assert find_spec("atreides.clearing.trade_capture"), (
        "CLEARING_AUTHORITY requires the trade-capture emulator"
    )
    from atreides.clearing import trade_capture

    return trade_capture


def engine(trade_date=date(2026, 12, 7)):
    m = api()
    trade = m.StatedExecution(
        "SYNTHETIC-TRADE",
        trade_date,
        "OVERNIGHT",
        "NASDAQ-OVERNIGHT-21",
        route=m.ClearingRoute("SYNTHETIC-QSR", "SYNTHETIC-MEMBER", "QSR"),
        quantity=Decimal(10),
        price=Decimal(100),
    )
    tape = SimpleNamespace(read=lambda trade_id: trade)
    return m.TradeCaptureEmulator(
        venue_tape=tape,
        opening_processing_dates={"SYNTHETIC-SENDER": date(2026, 12, 4)},
        now=datetime(2026, 12, 6, 21, 5, tzinfo=ZoneInfo("America/New_York")),
    )


def test_good_night_message_is_required_before_next_date_and_resend_passes():
    capture = engine()
    first = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert first.reason == "INVALID_TRADE_DATE" and not first.accepted, (
        "GOOD_NIGHT_MESSAGE must reject next-date input before sender closure"
    )
    message = capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    second = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert message.closed_processing_date == date(2026, 12, 4)
    assert second.accepted and second.clearing_business_date == date(2026, 12, 7), (
        "CLEARING_DATE must come from the sender message state"
    )
    assert second.source_row == "NSCC-GOOD-NIGHT-MESSAGE" and second.source_sha256
    assert not second.as_of


@pytest.mark.parametrize("identifier", [None, "", "NOT_A_SESSION", "REGULAR"])
def test_overnight_session_identifier_is_required_and_valid(identifier):
    capture = engine()
    capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier=identifier
    )
    assert result.reason == "INVALID_SESSION_IDENTIFIER" and not result.accepted, (
        "SESSION_IDENTIFIER must reject absent or invalid overnight tag 336 role"
    )


def test_prior_date_after_message_is_visibly_as_of_and_silent_sender_is_recorded():
    capture = engine(date(2026, 12, 4))
    message = capture.close_sender(
        "SYNTHETIC-SENDER", processing_date=date(2026, 12, 4), on_behalf=True
    )
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert result.accepted and result.as_of, "AS_OF must remain visible after sender closure"
    assert result.stated_trade_date == date(2026, 12, 4) and result.clearing_business_date == date(
        2026, 12, 7
    )
    assert message.issued_by == "SYNTHETIC_CLEARING_EMULATOR", (
        "SILENT_SENDER message must identify its issuer"
    )
    assert capture.messages == (message,)


def test_disagreeing_dates_open_an_owned_break_without_correction():
    capture = engine(date(2026, 12, 8))
    capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert result.date_break is not None, "DATE_DISAGREEMENT must open an owned break"
    assert result.date_break.owner == "SYNTHETIC_CLEARING_OPERATIONS"
    assert result.stated_trade_date == date(2026, 12, 8) and result.clearing_business_date == date(
        2026, 12, 7
    )
    assert not result.accepted and not result.as_of


def test_us_equities_profile_uses_message_authority():
    from atreides.equities import scenario

    assert hasattr(scenario, "US_EQUITIES_MARKET_PROFILE"), (
        "PROCESSING_DATE_PROFILE must name its message authority"
    )
    profile = scenario.US_EQUITIES_MARKET_PROFILE
    assert profile.processing_date_rule.value == "session_closure_message", (
        "PROCESSING_DATE_PROFILE must use SESSION_CLOSURE_MESSAGE"
    )
    assert profile.session_closure_message == "Good Night Message"


def test_duplicate_message_does_not_advance_twice_or_rewrite_issuer():
    capture = engine()
    first = capture.close_sender(
        "SYNTHETIC-SENDER", processing_date=date(2026, 12, 4), on_behalf=True
    )
    again = capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    assert first == again and len(capture.messages) == 1, (
        "GOOD_NIGHT_MESSAGE duplicate must be idempotent"
    )
    with pytest.raises(ValueError, match="GOOD_NIGHT_MESSAGE"):
        capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 10))


def test_accepted_trade_resend_is_idempotent_and_conflict_refuses():
    capture = engine()
    capture.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
    first = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    again = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert first == again and len(capture.results) == 1, (
        "TRADE_CAPTURE duplicate must not create a second trade"
    )
    with pytest.raises(ValueError, match="DUPLICATE_TRADE_CONFLICT"):
        capture.submit("SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="REGULAR")


def test_clock_and_sender_authority_cannot_be_overridden_by_submission():
    capture = engine()
    with pytest.raises(ValueError, match="SENDER_NOT_REGISTERED"):
        capture.submit("SYNTHETIC-TRADE", sender="UNKNOWN", session_identifier="OVERNIGHT")
    with pytest.raises(ValueError, match="CLEARING_CLOCK"):
        capture.advance_clock(datetime(2026, 12, 6))
    with pytest.raises(ValueError, match="CLEARING_CLOCK"):
        capture.advance_clock(datetime(2026, 12, 5, tzinfo=ZoneInfo("UTC")))
    with pytest.raises(TypeError):
        capture.submit(
            "SYNTHETIC-TRADE",
            sender="SYNTHETIC-SENDER",
            session_identifier="OVERNIGHT",
            clearing_business_date=date(2026, 12, 7),
        )


@pytest.mark.parametrize(
    "at,trade_day,expected",
    [
        (
            datetime(2026, 12, 7, 19, 59, tzinfo=ZoneInfo("America/New_York")),
            date(2026, 12, 8),
            False,
        ),
        (
            datetime(2026, 12, 7, 20, 0, tzinfo=ZoneInfo("America/New_York")),
            date(2026, 12, 8),
            True,
        ),
        (
            datetime(2026, 12, 24, 21, 0, tzinfo=ZoneInfo("America/New_York")),
            date(2026, 12, 28),
            False,
        ),
    ],
)
def test_next_date_opening_boundary_and_holiday(at, trade_day, expected):
    m = api()
    trade = m.StatedExecution(
        "SYNTHETIC-TRADE",
        trade_day,
        "OVERNIGHT",
        "NASDAQ-OVERNIGHT-21",
        route=m.ClearingRoute("SYNTHETIC-QSR", "SYNTHETIC-MEMBER", "QSR"),
        quantity=Decimal(10),
        price=Decimal(100),
    )
    opening = date(2026, 12, 24) if trade_day == date(2026, 12, 28) else date(2026, 12, 7)
    capture = m.TradeCaptureEmulator(
        venue_tape=SimpleNamespace(read=lambda trade_id: trade),
        opening_processing_dates={"SYNTHETIC-SENDER": opening},
        now=at,
    )
    capture.close_sender("SYNTHETIC-SENDER", processing_date=opening)
    result = capture.submit(
        "SYNTHETIC-TRADE", sender="SYNTHETIC-SENDER", session_identifier="OVERNIGHT"
    )
    assert result.accepted is expected, "NEXT_DATE_OPENING must respect 20:00 and holiday exclusion"


def test_opening_state_cannot_preassign_a_future_processing_date_without_message():
    m = api()
    with pytest.raises(ValueError, match="CLEARING_OPENING_STATE"):
        m.TradeCaptureEmulator(
            venue_tape=SimpleNamespace(read=lambda trade_id: None),
            opening_processing_dates={"SYNTHETIC-SENDER": date(2026, 12, 7)},
            now=datetime(2026, 12, 6, 21, 5, tzinfo=ZoneInfo("America/New_York")),
        )

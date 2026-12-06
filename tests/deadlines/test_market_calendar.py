from datetime import date

import pytest

from atreides.deadlines.calendar import CalendarIndeterminateError, Market, MarketCalendar


def test_government_calendar_crosses_year_end_without_failing_open() -> None:
    calendar = MarketCalendar.load(Market.US_GOVERNMENT_SECURITIES)
    assert calendar.add_business_days(date(2026, 12, 31), 1) == date(2027, 1, 4)


def test_unloaded_year_is_indeterminate_with_reason() -> None:
    calendar = MarketCalendar.load(Market.US_EQUITIES)
    with pytest.raises(CalendarIndeterminateError, match="no loaded data for 2029"):
        calendar.is_business_day(date(2029, 1, 2))


def test_close1_stress_years_are_sourced_and_observe_good_friday() -> None:
    government = MarketCalendar.load(Market.US_GOVERNMENT_SECURITIES)
    equities = MarketCalendar.load(Market.US_EQUITIES)
    for calendar in (government, equities):
        assert {2020, 2023} <= set(calendar.loaded_years)
        assert calendar.year_sources[2020]
        assert calendar.year_sources[2023]
        assert not calendar.is_business_day(date(2020, 4, 10))
        assert not calendar.is_business_day(date(2023, 4, 7))

    assert len(government.year_sources[2020]) == 2
    assert len(government.year_sources[2023]) == 2


def test_session_close_reads_nyse_early_closes() -> None:
    from datetime import time

    calendar = MarketCalendar.load(Market.US_EQUITIES)
    assert calendar.session_close(date(2026, 11, 27)) == time(13, 0)
    assert calendar.session_close(date(2026, 12, 24)) == time(13, 0)
    assert calendar.session_close(date(2027, 11, 26)) == time(13, 0)
    assert calendar.session_close(date(2026, 11, 25)) == time(16, 0)


def test_session_close_fails_closed_without_data_or_on_a_holiday() -> None:
    import pytest

    from atreides.deadlines.calendar import CalendarIndeterminateError

    calendar = MarketCalendar.load(Market.US_EQUITIES)
    with pytest.raises(CalendarIndeterminateError):
        calendar.session_close(date(2023, 11, 24))
    with pytest.raises(ValueError, match="closed"):
        calendar.session_close(date(2026, 11, 26))
    with pytest.raises(CalendarIndeterminateError):
        MarketCalendar.load(Market.US_GOVERNMENT_SECURITIES).session_close(date(2026, 11, 27))


def test_nyse_2028_calendar_from_the_exchange_announcement() -> None:
    """F3: 2028 as NYSE Group announced it on 23 Dec 2025.

    1 Jan 2028 is a Saturday, so no New Year's Day holiday is observed and 3 Jan is open.
    """

    from datetime import time

    calendar = MarketCalendar.load(Market.US_EQUITIES)
    holidays_2028 = [
        date(2028, 1, 17),
        date(2028, 2, 21),
        date(2028, 4, 14),
        date(2028, 5, 29),
        date(2028, 6, 19),
        date(2028, 7, 4),
        date(2028, 9, 4),
        date(2028, 11, 23),
        date(2028, 12, 25),
    ]
    for day in holidays_2028:
        assert not calendar.is_business_day(day), day
    assert calendar.is_business_day(date(2028, 1, 3))
    assert calendar.is_business_day(date(2028, 12, 22))
    assert calendar.session_close(date(2028, 7, 3)) == time(13, 0)
    assert calendar.session_close(date(2028, 11, 24)) == time(13, 0)
    assert calendar.session_close(date(2028, 12, 22)) == time(16, 0)
    assert calendar.add_business_days(date(2027, 12, 31), 1) == date(2028, 1, 3)


def test_night_session_rows_are_pinned_and_calendar_v1_is_preserved() -> None:
    import hashlib
    from pathlib import Path

    from atreides.deadlines import calendar as module

    assert hasattr(module, "SessionTable"), "SESSION_TABLE requires a verified version 2 reader"
    table = module.SessionTable.load()
    assert {row.venue_family for row in table.rows} == {"NASDAQ", "NYSE_ARCA", "CBOE_EDGX"}
    assert {row.session for row in table.rows} == {
        "PRE_MARKET",
        "REGULAR",
        "POST_MARKET",
        "OVERNIGHT",
    }
    assert all(row.sources for row in table.rows), (
        "SESSION_SOURCE every row needs pinned primary text"
    )
    assert table.calendar.is_business_day(date(2026, 12, 7))
    assert not table.calendar.is_business_day(date(2026, 12, 25))
    assert all(row.order_types == ("LIMIT",) for row in table.rows if row.session == "OVERNIGHT")
    assert all(
        row.band_rule_ref == "LULD_OVERNIGHT_PHASE_1"
        for row in table.rows
        if row.session == "OVERNIGHT"
    )
    old = Path(module.__file__).with_name("calendars") / "us_equities.json"
    assert (
        hashlib.sha256(old.read_bytes()).hexdigest()
        == "915505a3abb8324e7e959b8ab04b153920a30179a506d0de7e114d3fd14c5241"
    ), "CALENDAR_V1_IMMUTABLE"


def test_session_source_cannot_omit_checksum() -> None:
    from atreides.deadlines import calendar as module

    assert hasattr(module, "PinnedSessionSource"), "SESSION_SOURCE requires checksum validation"
    with pytest.raises(ValueError, match="sha256"):
        module.PinnedSessionSource(source_id="sec-34-105565", quote="overnight trading sessions.")


def test_session_loader_refuses_changed_primary_bytes(monkeypatch) -> None:
    from pathlib import Path

    from atreides.deadlines.calendar import SessionTable

    original = Path.read_bytes

    def corrupt_source(path: Path) -> bytes:
        data = original(path)
        return data + b"\n" if path.name == "sec-34-105199.txt" else data

    monkeypatch.setattr(Path, "read_bytes", corrupt_source)
    try:
        SessionTable.load()
    except ValueError as error:
        assert "SESSION_SOURCE checksum mismatch" in str(error)
    else:
        pytest.fail("SESSION_SOURCE accepted bytes that disagree with their pinned checksum")


def test_overnight_band_parameters_follow_the_dual_reference_primary_text() -> None:
    from datetime import time

    from atreides.deadlines.calendar import SessionTable

    rule = SessionTable.load().band_rules[0]
    assert rule.percentage == "0.20", "OVERNIGHT_BAND must use the pinned percentage"
    assert rule.last_round_lot_reference_time == time(19, 45), (
        "OVERNIGHT_BAND must use 19:45, not the provisional 19:30"
    )
    assert (rule.low_close_minimum_offset, rule.other_minimum_offset) == ("1.00", "3.00")
    assert rule.leverage_adjusted and not rule.automatic_pause_at_band
    assert rule.reject_during_regulatory_halt
    quote = " ".join(rule.sources[0].quote.split())
    assert "two reference prices" in quote and "7:45 p.m." in quote


def test_edgx_early_close_rows_use_the_pinned_approval_hours() -> None:
    from datetime import time

    from atreides.deadlines.calendar import SessionTable

    rows = [row for row in SessionTable.load().rows if getattr(row, "early_close_only", False)]
    assert [(row.venue_family, row.session, row.open, row.close) for row in rows] == [
        ("CBOE_EDGX", "REGULAR", time(9, 30), time(13)),
        ("CBOE_EDGX", "POST_MARKET", time(13), time(17)),
    ], "EDGX_PINNED_EARLY_CLOSE"


def test_edgx_unknown_calendar_row_is_only_the_common_regular_interval() -> None:
    from datetime import time

    from atreides.deadlines.calendar import SessionTable

    rows = [
        row
        for row in SessionTable.load().rows
        if getattr(row, "early_calendar_unknown_only", False)
    ]
    assert len(rows) == 1, "EDGX_COMMON_INTERVAL_AUTHORITY"
    row = rows[0]
    assert (row.venue_family, row.session, row.open, row.close) == (
        "CBOE_EDGX",
        "REGULAR",
        time(9, 30),
        time(13),
    ), "EDGX_COMMON_REGULAR_INTERVAL"
    assert not row.early_close_only and row.sources, "EDGX_COMMON_INTERVAL_PROVENANCE"

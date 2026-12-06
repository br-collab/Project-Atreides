"""NIGHT-1 acceptance evidence from the independent real-engine scenario set."""

import copy
import json
from typing import Any

import pytest

from simulator.night import run_night_scenarios, verify_night_invariants


@pytest.fixture(scope="module")
def night() -> dict[str, Any]:
    return json.loads(json.dumps(run_night_scenarios(), default=str))


def test_dates_books_and_weekend_settlement(night: dict[str, Any]) -> None:
    rows = night["rows"]
    assert (rows["a"]["trade_date"], rows["a"]["settlement_date"]) == (
        "2026-12-07",
        "2026-12-08",
    ), "NIGHT_SUNDAY_STATED_DATE"
    assert rows["a"]["books"][0]["effective_date"] == "2026-12-07", "NIGHT_BOOKING_DATE"
    assert (rows["f"]["trade_date"], rows["f"]["settlement_date"]) == (
        "2026-12-11",
        "2026-12-14",
    ), "NIGHT_THURSDAY_T_PLUS_ONE"
    assert rows["a"]["venue_prints"][0]["session"] == "OVERNIGHT", "NIGHT_SESSION_STATED"


@pytest.mark.parametrize(
    ("row", "code"),
    [
        ("b", "ORDER_TYPE_NOT_ACCEPTED_IN_SESSION"),
        ("c", "OVERNIGHT_PRICE_BAND"),
        ("d_preventive", "OVERNIGHT_RELATIONSHIP_ABSENT"),
        ("g", "VENUE_SESSION"),
    ],
)
def test_refusals_precede_the_venue(night: dict[str, Any], row: str, code: str) -> None:
    result = night["rows"][row]
    assert not result["venue_prints"] and not result["books"] and not result["clearing"], (
        "NIGHT_PREVENTIVE_NO_EXECUTION"
    )
    assert any(
        item["code"] == code and not item["passed"] for item in result["market_access"]["checks"]
    ), "NIGHT_NAMED_REFUSAL"


def test_live_relationship_break_has_one_trace_to_resolution(night: dict[str, Any]) -> None:
    row = night["rows"]["d_detective"]
    assert [item["reason"] for item in row["clearing"]] == [
        "OVERNIGHT_RELATIONSHIP_ABSENT",
        "ACCEPTED",
    ], "NIGHT_DETECTIVE_THEN_RESUBMISSION"
    assert len(row["breaks_before_resolution"]) == len(row["breaks"]) == 1, "NIGHT_ONE_OWNED_BREAK"
    broken = row["breaks_before_resolution"][0]
    assert (
        broken["trade_id"] == row["venue_prints"][0]["execution_id"]
        and broken["reported"]
        and not broken["guaranteed"]
    ), "NIGHT_BREAK_LINEAGE"
    assert broken["owner"] and broken["exposure"] == "1000" and broken["escalation_at"], (
        "NIGHT_BREAK_ACCOUNTABILITY"
    )
    assert broken["register_sha256"] != broken["preventive_register_sha256"], (
        "NIGHT_REFERENCE_DRIFT"
    )
    assert len(row["workbench_before_resolution"]) == 1 and not row["workbench_after_resolution"], (
        "NIGHT_WORKBENCH_RESOLUTION"
    )
    assert row["breaks"][0]["resolution"] == "RELATIONSHIP_ESTABLISHED_AND_RESUBMITTED", (
        "NIGHT_RESOLVED_BY_OWNER"
    )


def test_good_night_message_changes_owned_date_state(night: dict[str, Any]) -> None:
    row = night["rows"]["e"]
    assert [item["reason"] for item in row["clearing"]] == ["INVALID_TRADE_DATE", "ACCEPTED"], (
        "NIGHT_MESSAGE_BEFORE_ACCEPTANCE"
    )
    assert row["date_breaks"][0]["resolution"] != "OPEN" and row["messages"], (
        "NIGHT_DATE_BREAK_RESOLVED"
    )


def test_margin_position_comes_from_books_without_inventing_quantum(night: dict[str, Any]) -> None:
    row = night["rows"]["h"]
    assert row["margin"]["disposition"] == "indeterminate", "NIGHT_UNMONITORED_MARGIN"
    assert row["equity"]["positions"] == {"000000000": "25"}, "NIGHT_MARGIN_BOOK_POSITION"
    assert (
        row["start_of_day_margin"]["amount"] is None
        and row["start_of_day_margin"]["status"] == "TO_VERIFY_AGAINST_PRIMARY_TEXT"
    ), "NIGHT_NO_INVENTED_MARGIN"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("quantity", "NIGHT_VENUE_BOOKS_CONSERVATION"),
        ("money", "NIGHT_VENUE_BOOKS_CONSERVATION"),
        ("date", "NIGHT_ONE_TRADE_DATE"),
        ("clearing", "NIGHT_ONE_CLEARING_DATE"),
        ("break", "NIGHT_NO_GUARANTEE_WITH_OPEN_BREAK"),
    ],
)
def test_close_invariants_detect_independent_corruption(
    night: dict[str, Any], change: str, reason: str
) -> None:
    rows = copy.deepcopy(night["rows"])
    row = rows["a"]
    if change == "quantity":
        row["books"][0]["lines"][0]["quantity"] = "11"
    elif change == "money":
        row["books"][0]["lines"][2]["money"] = "-999.99"
    elif change == "date":
        row["books"][0]["effective_date"] = "2026-12-06"
    elif change == "clearing":
        row["clearing"][-1]["clearing_business_date"] = "2026-12-06"
    else:
        row["breaks"] = [{"resolution": "OPEN"}]
    with pytest.raises(ValueError, match=reason):
        verify_night_invariants(rows)


def test_seeded_night_figures_replay(night: dict[str, Any]) -> None:
    assert json.loads(json.dumps(run_night_scenarios(), default=str)) == night, (
        "NIGHT_DETERMINISTIC_REPLAY"
    )

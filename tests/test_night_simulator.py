"""NIGHT-1 acceptance evidence from the independent real-engine scenario set."""

import copy
import json
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st
from lc.events import OrderType

from simulator.night import _trade, run_night_scenarios, verify_night_invariants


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
def test_refusals_precede_the_venue(
    row: str, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Catch an attempted venue call directly, before any downstream guard can mask it.
    def forbidden_venue_execution(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("NIGHT_PREVENTIVE_NO_EXECUTION")

    monkeypatch.setattr("simulator.night.VenueEmulator.execute", forbidden_venue_execution)
    # Each refusal runs alone, so an unrelated later refusal cannot mask a bypass.
    result = _trade(
        20,
        instant="2026-12-24T21:05:00-05:00" if row == "g" else "2026-12-06T21:05:00-05:00",
        kind=OrderType.MARKET if row == "b" else OrderType.LIMIT,
        price=Decimal(121) if row == "c" else Decimal(100),
        account="SYN-NIGHT-DAY-QSR" if row == "d_preventive" else "SYN-NIGHT-QSR",
    ).trace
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
    assert row["start_of_day_margin"].get("positions_basis") == (
        "CURRENT_BOOK_POSITION_NOT_VALIDATED_SOD_MARGIN_BASE"
    ), "NIGHT_MARGIN_CUTOFF_NOT_ESTABLISHED"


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


def test_trade_date_projection_counts_actual_engine_prints(night: dict[str, Any]) -> None:
    assert night["trade_dates"]["2026-12-07"]["trades_by_session"] == {"OVERNIGHT": 5}, (
        "NIGHT_SESSION_COUNT"
    )
    assert night["trade_dates"]["2026-12-11"]["trades_by_session"] == {"OVERNIGHT": 1}, (
        "NIGHT_THURSDAY_COUNT"
    )
    assert night["trade_dates"]["2026-12-07"]["resolved_overnight_break_count"] == 1, (
        "NIGHT_RESOLUTION_COUNT"
    )
    assert {
        message.get("scenario")
        for message in night["trade_dates"]["2026-12-07"]["messages"]
    } == {"a", "d_detective", "e", "h_2300", "h_0330"}, "NIGHT_MESSAGE_SCENARIO_LINEAGE"


def test_night_publication_cannot_overwrite_existing_version(tmp_path, monkeypatch) -> None:
    import sys

    import simulator.night as runner

    output = tmp_path / "night-2026-12-06-v1.json"
    original = b'{"synthetic": true, "published": "original"}\n'
    output.write_bytes(original)
    monkeypatch.setattr(sys, "argv", ["simulator.night", "--output", str(output)])
    monkeypatch.setattr(runner, "run_night_scenarios", lambda: {"synthetic": True})
    with pytest.raises(ValueError, match="NIGHT_PUBLICATION_IMMUTABLE"):
        runner.main()
    assert output.read_bytes() == original, "NIGHT_PUBLISHED_BYTES_UNCHANGED"


@seed(20261206)
@settings(max_examples=200, deadline=None)
@given(quantity=st.integers(min_value=1, max_value=100), cents=st.integers(8000, 12000))
def test_night_money_path_conserves_generated_execution_and_break_exposure(
    quantity: int, cents: int,
) -> None:
    price = Decimal(cents) / 100
    run = _trade(
        500,
        instant="2026-12-06T21:05:00-05:00",
        quantity=Decimal(quantity),
        price=price,
        withdraw=True,
    )
    row = json.loads(json.dumps(run.trace, default=str))
    assert len(row["venue_prints"]) == 1, "NIGHT_GENERATED_EXECUTION_REQUIRED"
    printed = row["venue_prints"][0]
    expected = (Decimal(printed["quantity"]) * Decimal(printed["price"])).quantize(Decimal("0.01"))
    assert Decimal(row["allocation"]["executed_quantity"]) == Decimal(quantity), (
        "NIGHT_GENERATED_ALLOCATION_QUANTITY"
    )
    assert Decimal(row["allocation"]["executed_consideration"]) == expected, (
        "NIGHT_GENERATED_ALLOCATION_MONEY"
    )
    lines = row["books"][0]["lines"]
    assert sum(Decimal(line["money"]) for line in lines) == 0, "NIGHT_GENERATED_BALANCED_MONEY"
    assert sum(Decimal(line["quantity"]) for line in lines) == 0, (
        "NIGHT_GENERATED_BALANCED_QUANTITY"
    )
    customer_cash = sum(
        Decimal(line["money"]) for line in lines if line["account_type"] == "CUSTOMER_CASH"
    )
    assert customer_cash == -expected, "NIGHT_GENERATED_BOOKS_MONEY"
    assert Decimal(row["breaks_before_resolution"][0]["exposure"]) == expected, (
        "NIGHT_GENERATED_BREAK_EXPOSURE"
    )
    verify_night_invariants({"generated": row})


def test_open_break_projection_reads_unresolved_engine_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from atreides.clearing.trade_capture import TradeCaptureEmulator

    original_submit = TradeCaptureEmulator.submit

    def withhold_resubmission(engine: TradeCaptureEmulator, *args: Any, **kwargs: Any) -> Any:
        # Preserve the actual first rejection and its open break instead of resolving it.
        if engine.relationship_breaks:
            return engine.results[-1]
        return original_submit(engine, *args, **kwargs)

    monkeypatch.setattr(TradeCaptureEmulator, "submit", withhold_resubmission)
    pack = run_night_scenarios()
    broken = pack["rows"]["d_detective"]["breaks"][0]
    assert broken["resolution"] == "OPEN", "NIGHT_OPEN_BREAK_FROM_ENGINE"
    assert not pack["rows"]["d_detective"]["clearing"][-1]["guaranteed"], (
        "NIGHT_OPEN_BREAK_NOT_GUARANTEED"
    )
    day = pack["trade_dates"]["2026-12-07"]
    assert day["open_overnight_break_count"] == 1, "NIGHT_OPEN_BREAK_COUNT"
    assert Decimal(day["open_overnight_exposure"]) == broken["exposure"] == Decimal(1000), (
        "NIGHT_OPEN_BREAK_EXPOSURE"
    )
    assert day["resolved_overnight_break_count"] == 0, "NIGHT_OPEN_BREAK_NOT_RESOLVED"


def test_published_night_pack_matches_fresh_engine_output(night: dict[str, Any]) -> None:
    from pathlib import Path

    day, version = night["pack_version"].rsplit(".", 1)
    path = (
        Path(__file__).parents[1]
        / "simulator/publication"
        / f"night-{day}-v{version}"
        / "evidence-pack.json"
    )
    assert path.is_file(), "NIGHT_PUBLISHED_ENGINE_REPLAY: dated pack is absent"
    assert json.loads(path.read_bytes()) == night, "NIGHT_PUBLISHED_ENGINE_REPLAY"


def test_night_pack_confirmation_reads_real_execution_and_books(night: dict[str, Any]) -> None:
    row = night["rows"]["a"]
    assert "confirmation" in row, "NIGHT_CONFIRMATION_FROM_ENGINE"
    confirmation = row["confirmation"]
    fields = {field["name"]: field["value"] for field in confirmation["fields"]}
    assert fields["transaction_date"] == "2026-12-07", "NIGHT_CONFIRMATION_STATED_DATE"
    assert fields["transaction_time"] == (
        "2026-12-06T21:05:00-05:00 [America/New_York]"
    ), "NIGHT_CONFIRMATION_EXECUTION_ZONE"
    assert fields["transaction_date_status"] == "TO_VERIFY_AGAINST_PRIMARY_TEXT", (
        "NIGHT_CONFIRMATION_UNRESOLVED_INTERPRETATION"
    )
    assert confirmation["trade_id"] == row["venue_prints"][0]["execution_id"], (
        "NIGHT_CONFIRMATION_EXECUTION_LINEAGE"
    )
    assert confirmation["book_entry_id"] == row["books"][0]["entry_id"], (
        "NIGHT_CONFIRMATION_BOOK_LINEAGE"
    )


def test_night_modules_have_no_network_imports() -> None:
    import ast
    import importlib.util
    from pathlib import Path

    modules = (
        "simulator.night",
        "atreides.clearing.trade_capture",
        "atreides.reference_data",
        "atreides.client_reporting",
        "lc.session_access",
        "lc.market_access",
        "lc.obligation",
        "emulators.market_data",
        "emulators.venue",
    )
    forbidden = {"urllib", "http", "socket", "requests", "httpx", "aiohttp", "smtplib"}
    for name in modules:
        spec = importlib.util.find_spec(name)
        assert spec is not None and spec.origin, f"NIGHT_OFFLINE_MODULE_PRESENT: {name}"
        tree = ast.parse(Path(spec.origin).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imports = [node.module or ""]
            else:
                continue
            assert not any(item.split(".")[0] in forbidden for item in imports), (
                f"NIGHT_OFFLINE_BOUNDARY: {name}:{node.lineno} imports {imports}"
            )

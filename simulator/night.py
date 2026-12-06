"""NIGHT-1 seeded, offline execution and clearing scenarios. All figures synthetic."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from cannae_kernel.absence import Recorded
from cannae_kernel.account import AccountStatus
from cannae_kernel.canonical import canonical_bytes, digest, digest_bytes
from cannae_kernel.ids import AllocationId, IntentId, LifecycleId, OrderId
from cannae_kernel.provenance import Provenance
from cannae_kernel.signed_attestation import sign_attestation
from emulators.market_data import SyntheticMarketData  # type: ignore[import-untyped]
from emulators.venue import VenueEmulator, VenueOrder, VenueOutcome  # type: ignore[import-untyped]
from lc.events import (
    LifecycleState,
    OrderEventPayload,
    OrderTerms,
    OrderType,
    TimeInForce,
    seal_order_event,
)
from lc.lifecycle import (
    ApprovedIntentPayload,
    AuthorityManifest,
    LifecycleRegister,
    OrderSide,
    PolicyManifest,
)
from lc.market_access import (
    AttestedInput,
    CapacityAccount,
    CapacityDocument,
    ChildRelease,
    LimitsManifest,
    MarketAccessGate,
    record_decision,
)
from lc.policy import ExecutionReport, apply_execution
from lc.recommendation_profile import AccountType as LifecycleAccountType
from lc.recommendation_profile import AccountTypeStatusDocument, AccountTypeStatusEntry
from lc.trade import AllocationPlan, AllocationRule, AllocationTarget, allocate, capture

from atreides.books.ledger import (
    AccountType,
    EquitiesBooks,
    JournalEntry,
    LedgerLine,
    PostingSource,
    RecordSide,
)
from atreides.clearing.trade_capture import ClearingRoute, StatedExecution, TradeCaptureEmulator
from atreides.client_reporting import generate_trade_confirmation
from atreides.cockpit.clearing_cockpit import ClearingCockpit
from atreides.contracts.margin_impact import (
    MarginDisposition,
    MarginImpact,
    margin_impact_outside_monitoring_window,
    margin_priority_rank,
)
from atreides.contracts.margin_profile import (
    CollectionModel,
    DeterminabilityRegime,
    MonitoringModel,
    ProfileStatus,
    VenueMarginProfile,
)
from atreides.deadlines.calendar import Market, MarketCalendar
from atreides.dsor.books import BooksPosting
from atreides.reference_data import OvernightRelationshipRegister
from simulator.estate import _actor, _event, _identifier
from simulator.synthetic_attestation_fixture import (
    LC_STATUS_KEY_ID,
    LC_STATUS_PRIVATE_KEY,
    ensure_synthetic_trust,
)

D = Decimal


def _margin(trace: dict[str, object], impact: MarginImpact) -> None:
    trace["margin"] = {
        "disposition": impact.disposition.value,
        "direction": impact.direction.value,
        "observability": impact.observability.value,
        "delta_amount": str(impact.delta_amount) if impact.delta_amount else None,
        "escalates": impact.escalates,
        "priority_rank": margin_priority_rank(impact),
        "basis": impact.basis,
    }


def scenario_extended_hours_night_position(
    *,
    books: EquitiesBooks | None = None,
) -> dict[str, object]:
    """Moved from pipeline_probe: classify the unmonitored book position.

    Securities and Exchange Commission Release 34-105565 states monitoring of
    "exposures on a 15-minute basis between 6:00 a.m. and 11:00 p.m. each business day."
    Pinned SHA-256: 7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0.
    It specifies timing, but does not supply a complete morning quantum model.
    """
    if books is None:
        return cast(dict[str, object], run_night_scenarios()["rows"]["h"])
    venue = VenueMarginProfile(
        venue_id="SYNTHETIC-NSCC",
        status=ProfileStatus.POPULATED,
        model_type="Portfolio VaR with discretionary add-ons",
        determinability=DeterminabilityRegime.DISCRETIONARY,
        collection_model=CollectionModel.TRADITIONAL_HOURS_ONLY,
        monitoring_model=MonitoringModel.BOUNDED_WINDOW,
        monitoring_window="15-minute cycle, 06:00-23:00 America/New_York",
        provenance=(
            "SEC 34-105565 sha256:7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0"
        ),
    )
    positions = {
        issue: str(sides.get(RecordSide.OWNERSHIP, D(0)))
        for issue, sides in books.quantities().items()
    }
    impact = margin_impact_outside_monitoring_window(
        profile=venue,
        exposure_note=f"Synthetic position from journal {books.digest()}: {positions}",
    )
    trace: dict[str, object] = {
        "synthetic": True,
        "venue_monitoring": {
            "monitoring_model": venue.monitoring_model.value,
            "monitoring_window": venue.monitoring_window,
            "collection_model": venue.collection_model.value,
            "resolved_to_call_window_closed": impact.disposition
            is MarginDisposition.CALL_WINDOW_CLOSED,
        },
        "equity": {"positions": positions, "books_digest": books.digest()},
        "start_of_day_margin": {
            "status": "TO_VERIFY_AGAINST_PRIMARY_TEXT",
            "amount": None,
            "owner": "SYNTHETIC_CLEARING_RISK",
            "reason": (
                "A complete NSCC clearing-fund quantum methodology is not in the pinned sources."
            ),
            "books_digest": books.digest(),
            "positions": positions,
            "positions_basis": "CURRENT_BOOK_POSITION_NOT_VALIDATED_SOD_MARGIN_BASE",
            "cutoff_status": "FINAL_SYSTEM_MESSAGE_NOT_MODELED",
            "cutoff_reason": (
                "This scenario does not model the final system Good Night Message. "
                "The current book position is not asserted to be the start-of-day margin base."
            ),
            "cutoff_rule_quote": (
                "Any overnight trades received after UTC has closed "
                "the current Trade Processing Date would be included in NSCC\u2019s intraday "
                "monitoring and margin process"
            ),
            "cutoff_source_sha256": (
                "7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0"
            ),
            "cycle_at": "2026-12-07T06:00:00-05:00",
        },
    }
    _margin(trace, impact)
    return trace


@dataclass
class _VenueTape:
    records: dict[str, StatedExecution] = field(default_factory=dict)

    def read(self, trade_id: str) -> StatedExecution:
        return self.records[trade_id]


@dataclass
class _Run:
    trace: dict[str, Any]
    books: EquitiesBooks
    capture: TradeCaptureEmulator | None = None
    trade_id: str | None = None


def _trade(  # noqa: PLR0915 - explicit end-to-end scenario composition
    number: int,
    *,
    instant: str,
    kind: OrderType = OrderType.LIMIT,
    price: Decimal = Decimal(100),
    quantity: Decimal = Decimal(10),
    account: str = "SYN-NIGHT-QSR",
    withdraw: bool = False,
    before_message: bool = False,
    books: EquitiesBooks | None = None,
) -> _Run:
    """Composition root: real market access, venue, sealed fills, allocation and books.

    This scenario starts at stage 5 with a synthetic active order. It does not
    claim onboarding, human approval or settlement completion. Clearing validation
    is a separate independent reader of the venue print, not a side effect of booking.
    """
    ensure_synthetic_trust()
    at = datetime.fromisoformat(instant).astimezone(UTC)
    venue = VenueEmulator(seed=1000 + number)
    market_data = SyntheticMarketData()
    actor = _actor()
    issue = "000000000"
    order_id = OrderId(_identifier("ord_", 8000 + number))
    intent_id = IntentId(_identifier("int_", 8000 + number))
    lifecycle_id = LifecycleId(_identifier("lif_", 8000 + number))
    policy = PolicyManifest(
        policy_id="SYNTHETIC-NIGHT", version="1", bounds_digest="sha256:" + "1" * 64, enabled=True
    )
    intent = ApprovedIntentPayload(
        intent_id=intent_id,
        instrument_id=issue,
        side=OrderSide.BUY,
        quantity=quantity,
        policy_manifest=policy,
        authority_manifest=AuthorityManifest(
            authority_id=actor.actor_id, policy_manifest_digest=digest(policy), authorized=True
        ),
        allocation_accounts=(account,),
    )
    terms = OrderTerms(
        account_id=account,
        strategy_id="SYNTHETIC-NIGHT",
        issue=issue,
        side="BUY",
        order_type=kind,
        time_in_force=TimeInForce.DAY,
        control_price=price,
        limit_price=price if kind is OrderType.LIMIT else None,
        approved_intent_digest=digest(intent),
        policy_expires_at=at + timedelta(hours=12),
        recommended=False,
    )
    source = _event(8000 + number, at)
    order = seal_order_event(
        event_id=source.event_id,
        lifecycle_id=lifecycle_id,
        parent_ids=(),
        rule_version="NIGHT-1/1",
        times=source.times,
        actor=actor,
        idempotency_key=source.idempotency_key,
        payload=OrderEventPayload(
            order_id=order_id,
            parent_order_id=None,
            intent_id=intent_id,
            state=LifecycleState.PARENT_ACTIVE,
            reason="synthetic stage-5 opening order",
            quantity=Recorded(value=quantity),
            terms=terms,
        ),
        prior_event_digest=None,
    )
    journal = LifecycleRegister(lifecycle_id=lifecycle_id).append(order)
    books = books if books is not None else EquitiesBooks(break_owner="SYNTHETIC_BOOKS_OPERATIONS")
    # Cash-only capacity is independently projected from the shared books.
    from simulator.estate import _customer_cash_capacity, seed_customer_cash

    seed_customer_cash(
        books,
        run_number=number,
        business_date=date(2026, 12, 4),
        accounts=(account,),
        account_weights=(1,),
        balance=D(100000),
    )
    cash_capacity = _customer_cash_capacity(books, account)
    capacity = CapacityDocument(
        schema_version="atreides.equities_account_capacity/3",
        as_of=at,
        maximum_age_seconds=300,
        synthetic=True,
        journal_digest=books.digest(),
        firm_participant_id="SYNTHETIC-FIRM",
        accounts=(
            CapacityAccount(
                account_id=account,
                capacity="CUSTOMER",
                buying_power=cash_capacity,
                margin_excess=cash_capacity,
                margin_result_digest=digest_bytes(str(cash_capacity).encode()),
                positions=(),
            ),
        ),
    )
    capacity_bytes = canonical_bytes(capacity)
    status = AccountTypeStatusDocument(
        schema_version="atreides.account_type_status/1",
        as_of=at,
        maximum_age_seconds=300,
        accounts=(
            AccountTypeStatusEntry(
                account_id=account,
                account_type=LifecycleAccountType.INSTITUTIONAL,
                status=AccountStatus.ACTIVE,
                last_event_id=str(order.event_id),
            ),
        ),
    )
    status_wire = sign_attestation(
        canonical_bytes(status),
        producer="atreides",
        key_id=LC_STATUS_KEY_ID,
        private_key=LC_STATUS_PRIVATE_KEY,
    )
    decision = MarketAccessGate(
        clock=lambda: at, session_authority=venue, market_data=market_data
    ).evaluate(
        ChildRelease(
            order_event=order, lifecycle_register=journal, reference_price=price, submitted_at=at
        ),
        limits=LimitsManifest(
            version="SYNTHETIC-NIGHT-1",
            authority="SYNTHETIC_RISK",
            account_credit_limits={account: D(100000)},
            firm_aggregate_threshold=D(100000),
            price_collar_percent=D("0.10"),
            maximum_quantity=D(1000),
            maximum_notional=D(100000),
            duplicate_window_seconds=60,
        ),
        capacity_input=AttestedInput(
            payload=capacity_bytes, payload_digest=digest_bytes(capacity_bytes)
        ),
        locates_input=None,
        account_status_input=status_wire,
    )
    trace: dict[str, Any] = {
        "synthetic": True,
        "market_access": decision.model_dump(mode="json"),
        "venue_prints": [],
        "books": [],
        "clearing": [],
        "breaks": [],
    }
    journal = record_decision(journal, decision, actor=actor, event=_event(18000 + number, at))
    if decision.terminal:
        return _Run(trace, books)
    assert decision.session_context is not None
    result = venue.execute(
        VenueOrder(
            lifecycle_id=lifecycle_id,
            order_id=order_id,
            intent_id=intent_id,
            intent_digest=digest(intent),
            quantity=quantity,
            limit_price=price,
            policy_expires_at=at + timedelta(hours=12),
            session=decision.session_context,
        ),
        outcome=VenueOutcome.FILL,
        event_time=at,
    )
    assert isinstance(result.event, Recorded) and isinstance(result.report, Recorded)
    event, report = result.event.value, result.report.value
    wire_report = ExecutionReport.model_validate(report.model_dump(mode="python"))
    applied = apply_execution(
        journal, event, wire_report, actor=actor, event=_event(28000 + number, at)
    )
    if applied.disposition.value != "PASS":
        raise ValueError(f"NIGHT_EXECUTION_REFUSED: {applied}")
    journal, captured = capture(
        applied.journal, wire_report, intent, actor=actor, event=_event(38000 + number, at)
    )
    journal, allocation = allocate(
        journal,
        captured,
        intent,
        allocation_id=AllocationId(_identifier("alc_", 8000 + number)),
        actor=actor,
        event=_event(48000 + number, at),
        plan=AllocationPlan(
            targets=(AllocationTarget(account=account, target_quantity=quantity),),
            rule=AllocationRule.PRO_RATA,
            rounding_method="LARGEST_REMAINDER",
        ),
    )
    trade_date = event.session.business_date.value
    # 17 CFR 240.15c6-1(a): "later than the first business day after the date
    # of the contract unless otherwise expressly agreed to by the parties".
    # L.C. pinned sec-rule-15c6-1.txt SHA-256:
    # f3234583fab2ecc5deff81a07d971fe9269fd3a646997b9ec00a457708b7a780.
    settlement_date = MarketCalendar.load(Market.US_EQUITIES).add_business_days(trade_date, 1)
    entry = JournalEntry(
        entry_id="SYNTHETIC-NIGHT-" + str(number),
        source_event_id=str(event.event_id),
        source=PostingSource.ALLOCATION,
        effective_date=trade_date,
        effective_date_basis="TRADE_DATE",
        authority="SYNTHETIC_VENUE_STATED_DATE",
        lines=(
            LedgerLine(
                account_id=account,
                account_type=AccountType.CUSTOMER_CASH,
                record_side=RecordSide.OWNERSHIP,
                issue=issue,
                quantity=allocation.executed_quantity,
            ),
            LedgerLine(
                account_id="SYNTHETIC-PENDING",
                account_type=AccountType.PENDING_SETTLEMENT,
                record_side=RecordSide.LOCATION,
                issue=issue,
                quantity=-allocation.executed_quantity,
            ),
            LedgerLine(
                account_id=account,
                account_type=AccountType.CUSTOMER_CASH,
                record_side=RecordSide.MONEY,
                currency="USD",
                money=-allocation.executed_consideration,
            ),
            LedgerLine(
                account_id="SYNTHETIC-PAYABLE",
                account_type=AccountType.CLEARING_PAYABLE,
                record_side=RecordSide.MONEY,
                currency="USD",
                money=allocation.executed_consideration,
            ),
        ),
        posting=BooksPosting(
            posted_record_id="SYNTHETIC-NIGHT-" + str(number),
            posting_authority=actor,
            effective_time=at,
            source_event_id=event.event_id,
            provenance=Provenance.FACT_SYNTHETIC,
        ),
        synthetic=True,
    )
    books.post(entry)
    trace["confirmation"] = generate_trade_confirmation(
        account_id=account, book_entry=entry, execution_event=event, execution_report=report
    ).model_dump(mode="json")
    route = market_data.route(account)
    tape = _VenueTape(
        {
            report.execution_id: StatedExecution(
                report.execution_id,
                trade_date,
                event.session.session.value,
                report.session_row or "",
                route=ClearingRoute(route.member, route.counterparty, route.kind),
                quantity=report.quantity,
                price=report.price,
                preventive_register_sha256=decision.relationship_register_sha256,
            )
        }
    )
    original = (
        Path(__file__).parents[1].joinpath("atreides/clearing_relationships.json").read_bytes()
    )
    with TemporaryDirectory(prefix="night-1-owned-reference-") as directory:
        owned = Path(directory) / "relationships.json"
        owned.write_bytes(original)
        capture_engine = TradeCaptureEmulator(
            venue_tape=tape,
            opening_processing_dates={
                "SYNTHETIC-SENDER": date(2026, 12, 4)
                if trade_date == date(2026, 12, 7)
                else date(2026, 12, 10)
            },
            now=at,
            relationship_reader=lambda: OvernightRelationshipRegister(publication_path=owned),
        )
        if not before_message:
            capture_engine.close_sender(
                "SYNTHETIC-SENDER",
                processing_date=date(2026, 12, 4)
                if trade_date == date(2026, 12, 7)
                else date(2026, 12, 10),
            )
        if withdraw:
            document = json.loads(original)
            document["relationships"] = [
                row
                for row in document["relationships"]
                if not (row["member"] == route.member and row["session"] == "OVERNIGHT")
            ]
            owned.write_text(json.dumps(document))
        capture_engine.reporting.submit(report.execution_id)
        clearing = capture_engine.submit(
            report.execution_id,
            sender="SYNTHETIC-SENDER",
            session_identifier=event.session.session.value,
        )
        trace["clearing"].append(asdict(clearing))
        cockpit = ClearingCockpit(night_capture=capture_engine)
        trace["workbench_before_resolution"] = [
            ticket.model_dump(mode="json") for ticket in cockpit.workbench
        ]
        trace["breaks_before_resolution"] = [
            asdict(item) for item in capture_engine.relationship_breaks
        ]
        if before_message:
            capture_engine.close_sender("SYNTHETIC-SENDER", processing_date=date(2026, 12, 4))
        if withdraw:
            owned.write_bytes(original)
        if withdraw or before_message:
            trace["clearing"].append(
                asdict(
                    capture_engine.submit(
                        report.execution_id,
                        sender="SYNTHETIC-SENDER",
                        session_identifier=event.session.session.value,
                    )
                )
            )
        trace["workbench_after_resolution"] = [
            ticket.model_dump(mode="json") for ticket in cockpit.workbench
        ]
    trace.update(
        venue_prints=[report.model_dump(mode="json")],
        execution=event.model_dump(mode="json"),
        trade_date=trade_date.isoformat(),
        settlement_date=settlement_date.isoformat(),
        books=[entry.model_dump(mode="json")],
        allocation=allocation.model_dump(mode="json"),
        books_digest=books.digest(),
        messages=[asdict(item) for item in capture_engine.messages],
        breaks=[asdict(item) for item in capture_engine.relationship_breaks],
        date_breaks=[asdict(item) for item in capture_engine.date_breaks],
    )
    return _Run(trace, books, capture_engine, report.execution_id)


def verify_night_invariants(rows: dict[str, Any]) -> None:
    """Compare independent venue, clearing and book outputs, never a copy to itself."""
    for name, row in rows.items():
        if name == "h":
            continue
        prints = row["venue_prints"]
        entries = row["books"]
        if not prints:
            if entries or row["clearing"]:
                raise ValueError("NIGHT_REFUSAL_HAS_NO_EXECUTION")
            continue
        if len(prints) != 1 or len(entries) != 1:
            raise ValueError("NIGHT_ONE_TRADE_DATE")
        report, entry = prints[0], entries[0]
        quantity = sum(
            (D(line["quantity"]) for line in entry["lines"] if line["record_side"] == "OWNERSHIP"),
            D(0),
        )
        money = -sum(
            (
                D(line["money"])
                for line in entry["lines"]
                if line["account_type"] == "CUSTOMER_CASH" and line["record_side"] == "MONEY"
            ),
            D(0),
        )
        if quantity != D(report["quantity"]) or money != (
            D(report["quantity"]) * D(report["price"])
        ).quantize(D("0.01")):
            raise ValueError("NIGHT_VENUE_BOOKS_CONSERVATION")
        if (
            entry["effective_date"] != report["trade_date"]
            or row["trade_date"] != report["trade_date"]
        ):
            raise ValueError("NIGHT_ONE_TRADE_DATE")
        current = row["clearing"][-1]
        if (
            current["accepted"]
            and str(current["clearing_business_date"]) != report["trade_date"]
            and not current["as_of"]
        ):
            raise ValueError("NIGHT_ONE_CLEARING_DATE")
        if current["guaranteed"] and any(
            item["resolution"] == "OPEN" for item in [*row["breaks"], *row["date_breaks"]]
        ):
            raise ValueError("NIGHT_NO_GUARANTEE_WITH_OPEN_BREAK")


def run_night_scenarios() -> dict[str, Any]:
    """One command runs rows a-h, with both preventive and stale-reference paths."""
    sunday = "2026-12-06T21:05:00-05:00"
    runs = {
        "a": _trade(1, instant=sunday),
        "b": _trade(2, instant=sunday, kind=OrderType.MARKET),
        "c": _trade(3, instant=sunday, price=D(121)),
        "d_preventive": _trade(4, instant=sunday, account="SYN-NIGHT-DAY-QSR"),
        "d_detective": _trade(5, instant=sunday, withdraw=True),
        "e": _trade(6, instant=sunday, before_message=True),
        "f": _trade(7, instant="2026-12-10T23:00:00-05:00"),
        "g": _trade(8, instant="2026-12-24T21:05:00-05:00"),
    }
    h_books = EquitiesBooks(break_owner="SYNTHETIC_BOOKS_OPERATIONS")
    runs["h_2300"] = _trade(9, instant="2026-12-06T23:00:00-05:00", books=h_books)
    runs["h_0330"] = _trade(10, instant="2026-12-07T03:30:00-05:00", quantity=D(15), books=h_books)
    rows = {name: run.trace for name, run in runs.items()}
    rows["h"] = scenario_extended_hours_night_position(books=h_books)
    verify_night_invariants(rows)
    dates: dict[str, Any] = {}
    for name, run in runs.items():
        row = run.trace
        if not row["venue_prints"]:
            continue
        day = dates.setdefault(
            row["trade_date"],
            {
                "trades_by_session": {},
                "open_overnight_break_count": 0,
                "open_overnight_exposure": "0.00",
                "resolved_overnight_break_count": 0,
                "messages": [],
            },
        )
        session = row["venue_prints"][0]["session"]
        day["trades_by_session"][session] = day["trades_by_session"].get(session, 0) + len(
            row["venue_prints"]
        )
        for broken in row["breaks"]:
            if broken["resolution"] == "OPEN":
                day["open_overnight_break_count"] += 1
                day["open_overnight_exposure"] = str(
                    D(day["open_overnight_exposure"]) + broken["exposure"]
                )
            else:
                day["resolved_overnight_break_count"] += 1
        day["messages"].extend(
            {**message, "scenario": name} for message in row.get("messages", [])
        )
    dates["2026-12-07"]["start_of_day_margin"] = rows["h"]["start_of_day_margin"]
    return {
        "schema_version": "atreides.night/1",
        "pack_version": "2026-12-06.2",
        "synthetic": True,
        "seed": 1000,
        "rows": rows,
        "trade_dates": dates,
        "blocked": [
            "Row h morning margin quantum: TO_VERIFY_AGAINST_PRIMARY_TEXT; "
            "no complete pinned NSCC methodology."
        ],
        "publication_change": {
            "old_figure": "Night pack 2026-12-06.1: no confirmation fields",
            "new_figure": "Night pack 2026-12-06.2: stated date and zoned execution time",
            "reason": "NIGHT-1 Part 6; engine counts and accepted golden path unchanged",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(run_night_scenarios(), default=str, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.exists() and args.output.read_text() != result:
            raise ValueError("NIGHT_PUBLICATION_IMMUTABLE: choose a new dated version")
        args.output.write_text(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()

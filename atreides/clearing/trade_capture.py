"""Synthetic trade capture: clearing dates belong to this authority, not a gate.

Securities and Exchange Commission (SEC) Release 34-105565, page 9:
"SROs and QSRs shall not submit locked-in trade data for the next trade date prior
 to (i) NSCC processing a Good Night Message to close out the current Trade
 Processing Date for such submitter".
SRO means self-regulatory organization; QSR means Qualified Special Representative;
NSCC means National Securities Clearing Corporation.
The same page permits NSCC "to issue a Good Night Message on behalf of such SRO
or QSR". Source sec-34-105565.txt, SHA-256:
7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0.

The pinned DTCC trade-capture FAQ, question 13:
"UTC assigns the Clearing Business Date".
UTC here means Universal Trade Capture. Questions 16-18 cover date handling;
question 20 requires the session identifier.
Its SHA-256 is bfd441a8e5ba864d225e3f2b9f7dc47ee8a98680aaf8e04b1c301c85104eed15.
DTCC means Depository Trust and Clearing Corporation. All identifiers, rejects
and messages here are synthetic; none is an actual NSCC reject code or message.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from atreides.deadlines.calendar import SessionTable
from atreides.reference_data import OvernightRelationshipRegister

SOURCE_SHA256 = "7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0"
SOURCE_ROW = "NSCC-GOOD-NIGHT-MESSAGE"


@dataclass(frozen=True)
class ClearingRoute:
    """Route stated on the independent execution tape, not on submit()."""

    member: str
    counterparty: str
    kind: str


@dataclass(frozen=True)
class StatedExecution:
    """Read from the independent venue tape, never supplied to submit()."""

    trade_id: str
    trade_date: date
    session: str
    session_row: str
    route: ClearingRoute | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    preventive_register_sha256: str | None = None
    cancelled: bool = False


class VenueTape(Protocol):
    def read(self, trade_id: str) -> StatedExecution: ...


@dataclass(frozen=True)
class ReportingResult:
    trade_id: str
    accepted: bool
    synthetic: bool = True


class ReportingEmulator:
    """Independent synthetic reporting acceptance; it makes no guarantee claim."""

    def __init__(self, tape: VenueTape) -> None:
        self._tape = tape
        self._accepted: dict[str, ReportingResult] = {}

    def submit(self, trade_id: str) -> ReportingResult:
        trade = self._tape.read(trade_id)
        if trade.trade_id != trade_id or trade.cancelled:
            raise ValueError("REPORTING_EXECUTION_NOT_AVAILABLE")
        result = ReportingResult(trade_id, True)
        self._accepted[trade_id] = result
        return result

    def accepted(self, trade_id: str) -> bool:
        return trade_id in self._accepted


@dataclass(frozen=True)
class OvernightRelationshipBreak:
    break_id: str
    trade_id: str
    counterparty: str
    exposure: Decimal
    opened_at: datetime
    escalation_at: datetime
    reported: bool
    register_sha256: str
    preventive_register_sha256: str | None
    owner: str = "SYNTHETIC_CLEARING_OPERATIONS"
    resolution: str = "OPEN"
    executed: bool = True
    guaranteed: bool = False
    synthetic: bool = True


@dataclass(frozen=True)
class GoodNightMessage:
    sender: str
    closed_processing_date: date
    next_processing_date: date
    issued_at: datetime
    issued_by: str
    synthetic: bool = True
    source_sha256: str = SOURCE_SHA256


@dataclass(frozen=True)
class ClearingDateBreak:
    trade_id: str
    stated_trade_date: date
    assigned_clearing_date: date
    owner: str = "SYNTHETIC_CLEARING_OPERATIONS"
    resolution: str = "OPEN"
    synthetic: bool = True


@dataclass(frozen=True)
class TradeCaptureResult:
    trade_id: str
    sender: str
    accepted: bool
    reason: str
    stated_trade_date: date
    clearing_business_date: date
    session: str
    as_of: bool = False
    date_break: ClearingDateBreak | None = None
    guaranteed: bool = False
    relationship_source_sha256: str | None = None
    relationship_break_id: str | None = None
    source_row: str = SOURCE_ROW
    source_sha256: str = SOURCE_SHA256
    synthetic: bool = True


class TradeCaptureEmulator:
    """Message state and an independent venue tape determine clearing outcomes.

    The simulation composition root supplies opening authority state and the
    venue reader once. submit() accepts only a trade reference, sender and the
    reporting system's session identifier. It cannot override dates or sessions.
    The clock is injected into this authority, never read from the system clock.
    """

    def __init__(
        self,
        *,
        venue_tape: VenueTape,
        opening_processing_dates: dict[str, date],
        now: datetime,
        relationship_reader: Callable[[], OvernightRelationshipRegister] | None = None,
    ) -> None:
        self._table = SessionTable.load()
        self._calendar = self._table.calendar
        self._now = self._aware(now)
        opening_calendar_date = self._now.astimezone(ZoneInfo(self._table.timezone)).date()
        if not opening_processing_dates or any(
            not sender or not self._calendar.is_business_day(day) or day > opening_calendar_date
            for sender, day in opening_processing_dates.items()
        ):
            raise ValueError("CLEARING_OPENING_STATE requires named senders and business dates")
        self._processing_dates = dict(opening_processing_dates)
        self._venue_tape = venue_tape
        self._relationship_reader = relationship_reader or OvernightRelationshipRegister.load
        self.reporting = ReportingEmulator(venue_tape)
        self._relationship_breaks: dict[str, OvernightRelationshipBreak] = {}
        self._date_breaks: dict[str, ClearingDateBreak] = {}
        self._seen_executions: dict[str, StatedExecution] = {}
        self._messages: list[GoodNightMessage] = []
        self._results: list[TradeCaptureResult] = []
        self._accepted: dict[str, tuple[str, str | None, TradeCaptureResult]] = {}

    @staticmethod
    def _aware(now: datetime) -> datetime:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("CLEARING_CLOCK must identify its timezone")
        return now

    def advance_clock(self, now: datetime) -> None:
        now = self._aware(now)
        if now < self._now:
            raise ValueError("CLEARING_CLOCK cannot run backwards")
        self._now = now

    @property
    def messages(self) -> tuple[GoodNightMessage, ...]:
        return tuple(self._messages)

    @property
    def results(self) -> tuple[TradeCaptureResult, ...]:
        """Immutable submission snapshots; date_breaks exposes current resolution."""
        return tuple(self._results)

    @property
    def date_breaks(self) -> tuple[ClearingDateBreak, ...]:
        """Current owned date breaks, including explicit resolved history."""
        return tuple(self._date_breaks.values())

    @property
    def relationship_breaks(self) -> tuple[OvernightRelationshipBreak, ...]:
        return tuple(self._relationship_breaks.values())

    def _relationship(self, trade: StatedExecution) -> tuple[str, str | None, str | None]:
        """Read live owned reference data, never eligibility supplied to submit().

        SEC 34-105565: "maintain separate Special Representative and Qualified
        Special Representative relationships for overnight trading sessions."
        The register verifies source
        7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0.
        FINRA's reminder: "Trading Relationship validations do not apply to AGU
        clearing trades." AGU means Automated Give-Up. Guidance checksum below
        is verified before allowing this exception; 9A/9B are not decoded here.
        """
        if trade.session != "OVERNIGHT":
            return "ACCEPTED", None, None
        route = trade.route
        if (
            route is None
            or not route.member
            or not route.counterparty
            or trade.quantity is None
            or trade.price is None
            or trade.quantity <= 0
            or trade.price <= 0
        ):
            return "CLEARING_ROUTE_NOT_STATED", None, None
        if route.kind == "AGU":
            source = (
                Path(__file__).parents[1]
                / "customer_protection/rules/sources/finra-24x5-reminder.html"
            )
            expected = "688c9bb5bbd5ecd578947bc1a07f597405494f600fadfa2ef3dbbdc5854bb063"
            raw = source.read_bytes()
            if (
                hashlib.sha256(raw).hexdigest() != expected
                or b"Trading Relationship validations do not apply to AGU clearing trades."
                not in raw
            ):
                raise ValueError("AGU_EXCLUSION_SOURCE")
            return "ACCEPTED", expected, None
        register = self._relationship_reader()
        row = register.lookup(
            route.member, route.counterparty, route.kind, trade.session, trade.trade_date
        )
        if row is not None:
            return "ACCEPTED", SOURCE_SHA256, None
        break_id = "SYNTHETIC-OVERNIGHT-" + trade.trade_id
        if trade.trade_id not in self._relationship_breaks:
            self._relationship_breaks[trade.trade_id] = OvernightRelationshipBreak(
                break_id,
                trade.trade_id,
                route.counterparty,
                trade.quantity * trade.price,
                self._now,
                # Synthetic firm escalation policy, not an NSCC deadline.
                self._now + timedelta(minutes=15),
                self.reporting.accepted(trade.trade_id),
                register.sha256,
                trade.preventive_register_sha256,
            )
        return (
            "OVERNIGHT_RELATIONSHIP_ABSENT",
            SOURCE_SHA256,
            break_id,
        )

    def resolve_cancelled(self, trade_id: str) -> OvernightRelationshipBreak:
        """Resolve only on independently recorded venue cancellation evidence."""
        if not self._venue_tape.read(trade_id).cancelled:
            raise ValueError("OVERNIGHT_BREAK_CANCELLATION_NOT_ESTABLISHED")
        broken = self._relationship_breaks[trade_id]
        resolved = replace(broken, resolution="TRADE_CANCELLED")
        self._relationship_breaks[trade_id] = resolved
        return resolved

    def close_sender(
        self, sender: str, *, processing_date: date, on_behalf: bool = False
    ) -> GoodNightMessage:
        for existing in self._messages:
            if existing.sender == sender and existing.closed_processing_date == processing_date:
                return existing
        current = self._processing_dates[sender]
        if processing_date != current:
            raise ValueError("GOOD_NIGHT_MESSAGE must close the sender's current processing date")
        following = self._calendar.add_business_days(current, 1)
        message = GoodNightMessage(
            sender,
            current,
            following,
            self._now,
            "SYNTHETIC_CLEARING_EMULATOR" if on_behalf else sender,
        )
        self._messages.append(message)
        self._processing_dates[sender] = following
        return message

    def _date_status(
        self, trade: StatedExecution, sender: str
    ) -> tuple[str, bool, ClearingDateBreak | None]:
        current = self._processing_dates[sender]
        reason = "ACCEPTED"
        as_of = False
        mismatch = None
        closed = [m.closed_processing_date for m in self._messages if m.sender == sender]
        if trade.trade_date < current and closed and trade.trade_date <= max(closed):
            as_of = True
        elif trade.trade_date != current:
            reason = "INVALID_TRADE_DATE"
            mismatch = ClearingDateBreak(trade.trade_id, trade.trade_date, current)
        # DTCC schedule: "8:00 PM" next-date acceptance, excluding the
        # night before a non-US trading day. This is the clearing authority.
        local = self._now.astimezone(ZoneInfo(self._table.timezone))
        if reason == "ACCEPTED" and current > local.date():
            tomorrow = local.date() + timedelta(days=1)
            if local.time() < time(20) or not self._calendar.is_business_day(tomorrow):
                reason = "NEXT_DATE_NOT_OPEN"

        if mismatch is not None:
            self._date_breaks[trade.trade_id] = mismatch
        elif reason == "ACCEPTED" and trade.trade_id in self._date_breaks:
            self._date_breaks[trade.trade_id] = replace(
                self._date_breaks[trade.trade_id],
                resolution="GOOD_NIGHT_MESSAGE_AND_RESUBMISSION",
            )
        return reason, as_of, mismatch

    def submit(
        self, trade_id: str, *, sender: str, session_identifier: str | None
    ) -> TradeCaptureResult:
        if trade_id in self._accepted:
            previous_sender, previous_identifier, previous_result = self._accepted[trade_id]
            if (sender, session_identifier) != (previous_sender, previous_identifier):
                raise ValueError("DUPLICATE_TRADE_CONFLICT")
            return previous_result
        if sender not in self._processing_dates:
            raise ValueError("SENDER_NOT_REGISTERED")
        trade = self._venue_tape.read(trade_id)
        if not isinstance(trade.trade_date, date) or isinstance(trade.trade_date, datetime):
            raise ValueError("TRADE_DATE_NOT_STATED")
        if trade.trade_id != trade_id:
            raise ValueError("TRADE_SOURCE_ID_MISMATCH")
        immutable = replace(trade, cancelled=False)
        previous = self._seen_executions.get(trade_id)
        if previous is not None and previous != immutable:
            raise ValueError("VENUE_TAPE_CONFLICT: resubmission changed immutable execution facts")
        self._seen_executions[trade_id] = immutable
        current = self._processing_dates[sender]
        row = next((row for row in self._table.rows if row.row_id == trade.session_row), None)
        reason = "ACCEPTED"
        as_of = False
        mismatch = None
        if trade.cancelled:
            reason = "VENUE_EXECUTION_CANCELLED"
        elif row is None or row.status != "VERIFIED" or row.session != trade.session:
            reason = "VENUE_SESSION_NOT_ESTABLISHED"
        elif trade.session == "OVERNIGHT" and session_identifier != "OVERNIGHT":
            reason = "INVALID_SESSION_IDENTIFIER"
        elif session_identifier is not None and session_identifier != trade.session:
            reason = "INVALID_SESSION_IDENTIFIER"
        else:
            reason, as_of, mismatch = self._date_status(trade, sender)
        relationship_source = relationship_break_id = None
        if reason == "ACCEPTED":
            reason, relationship_source, relationship_break_id = self._relationship(trade)
        if reason == "ACCEPTED" and trade_id in self._relationship_breaks:
            self._relationship_breaks[trade_id] = replace(
                self._relationship_breaks[trade_id],
                resolution="RELATIONSHIP_ESTABLISHED_AND_RESUBMITTED",
                guaranteed=True,
            )
        result = TradeCaptureResult(
            trade_id,
            sender,
            reason == "ACCEPTED",
            reason,
            trade.trade_date,
            current,
            trade.session,
            as_of,
            mismatch,
            # This order implements overnight guarantees only. Day acceptance
            # here validates date/session, not a complete day guarantee model.
            guaranteed=reason == "ACCEPTED" and trade.session == "OVERNIGHT",
            relationship_source_sha256=relationship_source,
            relationship_break_id=relationship_break_id,
        )
        self._results.append(result)
        if result.accepted:
            self._accepted[trade_id] = (sender, session_identifier, result)
        return result

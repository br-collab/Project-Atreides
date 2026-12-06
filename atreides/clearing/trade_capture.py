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

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from atreides.deadlines.calendar import SessionTable

SOURCE_SHA256 = "7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0"
SOURCE_ROW = "NSCC-GOOD-NIGHT-MESSAGE"


@dataclass(frozen=True)
class StatedExecution:
    """Read from the independent venue tape, never supplied to submit()."""

    trade_id: str
    trade_date: date
    session: str
    session_row: str


class VenueTape(Protocol):
    def read(self, trade_id: str) -> StatedExecution: ...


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
        self, *, venue_tape: VenueTape, opening_processing_dates: dict[str, date], now: datetime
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
        return tuple(self._results)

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
        current = self._processing_dates[sender]
        row = next((row for row in self._table.rows if row.row_id == trade.session_row), None)
        reason = "ACCEPTED"
        as_of = False
        mismatch = None
        if row is None or row.status != "VERIFIED" or row.session != trade.session:
            reason = "VENUE_SESSION_NOT_ESTABLISHED"
        elif trade.session == "OVERNIGHT" and session_identifier != "OVERNIGHT":
            reason = "INVALID_SESSION_IDENTIFIER"
        elif session_identifier is not None and session_identifier != trade.session:
            reason = "INVALID_SESSION_IDENTIFIER"
        else:
            closed = [m.closed_processing_date for m in self._messages if m.sender == sender]
            if trade.trade_date < current and closed and trade.trade_date <= max(closed):
                as_of = True
            elif trade.trade_date != current:
                reason = "INVALID_TRADE_DATE"
                mismatch = ClearingDateBreak(trade_id, trade.trade_date, current)
            # DTCC schedule: "8:00 PM" next-date acceptance, excluding the
            # night before a non-US trading day. This is the clearing authority.
            local = self._now.astimezone(ZoneInfo(self._table.timezone))
            if reason == "ACCEPTED" and current > local.date():
                tomorrow = local.date() + timedelta(days=1)
                if local.time() < time(20) or not self._calendar.is_business_day(tomorrow):
                    reason = "NEXT_DATE_NOT_OPEN"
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
        )
        self._results.append(result)
        if result.accepted:
            self._accepted[trade_id] = (sender, session_identifier, result)
        return result

"""Dated, source-labelled business-day calendars for deadline engines."""

from __future__ import annotations

from datetime import date, time, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DeadlineCalendar(Protocol):
    """Calendar decisions are inputs; Atreides embeds no holiday list."""

    def add_business_days(self, start: date, days: int) -> date: ...

    def add_settlement_days(self, start: date, days: int) -> date: ...


class Market(StrEnum):
    US_GOVERNMENT_SECURITIES = "US_GOVERNMENT_SECURITIES"
    US_EQUITIES = "US_EQUITIES"


class CalendarIndeterminateError(ValueError):
    """The calendar cannot decide because the requested year is not loaded."""


class _CalendarSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    url: str = Field(min_length=1)
    license_class: str = Field(min_length=1)


class _CalendarFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str
    market: Market
    source: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    confidence: str = Field(min_length=1)
    holidays: dict[int, tuple[date, ...]]
    year_sources: dict[int, tuple[_CalendarSource, ...]] = Field(default_factory=dict)
    regular_close: time | None = None
    early_close: time | None = None
    early_closes: dict[int, tuple[date, ...]] = Field(default_factory=dict)
    session_sources: tuple[_CalendarSource, ...] = ()

    @model_validator(mode="after")
    def _dates_match_years(self) -> Self:
        for year, dates in self.holidays.items():
            if any(day.year != year for day in dates):
                raise ValueError(f"holiday is outside declared year {year}")
        for year, dates in self.early_closes.items():
            if year not in self.holidays:
                raise ValueError(f"early closes name year {year} without holiday data")
            if any(day.year != year for day in dates):
                raise ValueError(f"early close is outside declared year {year}")
            if any(day in self.holidays[year] for day in dates):
                raise ValueError(f"early close in {year} is also a holiday")
        if self.early_closes and (self.regular_close is None or self.early_close is None):
            raise ValueError("early closes need both a regular and an early close time")
        if self.early_closes and not self.session_sources:
            raise ValueError("session close data needs a source")
        if any(year not in self.holidays for year in self.year_sources):
            raise ValueError("calendar year source names a year without holiday data")
        return self


class MarketCalendar:
    """Business-day decisions from committed, dated market calendar data."""

    def __init__(self, document: _CalendarFile) -> None:
        self.market = document.market
        self.source = document.source
        self.source_url = document.source_url
        self.confidence = document.confidence
        self.year_sources = document.year_sources
        self._holidays = {year: frozenset(days) for year, days in document.holidays.items()}
        self._regular_close = document.regular_close
        self._early_close = document.early_close
        self._early_closes = {year: frozenset(days) for year, days in document.early_closes.items()}
        self.session_sources = document.session_sources

    @classmethod
    def load(cls, market: Market) -> MarketCalendar:
        path = Path(__file__).with_name("calendars") / f"{market.value.lower()}.json"
        return cls(_CalendarFile.model_validate_json(path.read_bytes()))

    @property
    def loaded_years(self) -> tuple[int, ...]:
        return tuple(sorted(self._holidays))

    def is_business_day(self, value: date) -> bool:
        if value.year not in self._holidays:
            raise CalendarIndeterminateError(
                f"{self.market.value} calendar has no loaded data for {value.year}"
            )
        return value.weekday() < 5 and value not in self._holidays[value.year]

    def session_close(self, value: date) -> time:
        """Local close time of the regular session on a business day.

        Raises ``CalendarIndeterminateError`` when the year has no session-close data, and
        ``ValueError`` when the market is closed that day. A missing early-close list is never
        read as "no early closes".
        """

        if not self.is_business_day(value):
            raise ValueError(f"{self.market.value} is closed on {value.isoformat()}")
        if value.year not in self._early_closes or self._regular_close is None:
            raise CalendarIndeterminateError(
                f"{self.market.value} calendar has no session-close data for {value.year}"
            )
        if value in self._early_closes[value.year]:
            if self._early_close is None:
                raise CalendarIndeterminateError(f"{self.market.value} has no early close time")
            return self._early_close
        return self._regular_close

    def add_business_days(self, start: date, days: int) -> date:
        if days < 0:
            raise ValueError("business-day count cannot be negative")
        cursor = start
        remaining = days
        while remaining:
            cursor += timedelta(days=1)
            if self.is_business_day(cursor):
                remaining -= 1
        return cursor

    def add_settlement_days(self, start: date, days: int) -> date:
        return self.add_business_days(start, days)

    def business_days_after(self, start: date, close: date) -> int:
        if close <= start:
            return 0
        cursor = start
        total = 0
        while cursor < close:
            cursor += timedelta(days=1)
            if self.is_business_day(cursor):
                total += 1
        return total


class PinnedSessionSource(BaseModel):
    """A primary-text citation, verified before a session table can be used."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    source_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]+$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    quote: str = Field(min_length=1)


class SessionRow(BaseModel):
    """One half-open local-time interval; only venue authorities apply it to a clock.

    Overnight is split at midnight so each row states one calendar-day offset.
    No downstream gate is allowed to reconstruct a date from this interval.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    row_id: str = Field(min_length=1)
    venue_family: Literal["NASDAQ", "NYSE_ARCA", "CBOE_EDGX"]
    session: Literal["PRE_MARKET", "REGULAR", "POST_MARKET", "OVERNIGHT"]
    open: time
    close: time
    close_next_day: bool = False
    early_close_only: bool = False
    early_calendar_unknown_only: bool = False
    trade_date_offset: Literal[0, 1]
    order_types: tuple[Literal["LIMIT", "MARKET"], ...] = Field(min_length=1)
    band_rule_ref: str | None
    requires_business_trade_date: Literal[True]
    sources: tuple[PinnedSessionSource, ...] = Field(min_length=1)
    status: Literal["VERIFIED", "TO_VERIFY_AGAINST_PRIMARY_TEXT"]
    note: str = ""


class OvernightBandRule(BaseModel):
    """Parameters read from SEC Release 34-106042, pages 4-5.

    The text requires two reference prices, 20 percent, dollar minimum offsets,
    leverage adjustments, no automatic pause at a band, and respect for halts.
    Calculations belong to market access, not this calendar-data reader.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    rule_id: Literal["LULD_OVERNIGHT_PHASE_1"]
    percentage: str
    last_round_lot_reference_time: time
    low_close_threshold: str
    low_close_minimum_offset: str
    other_minimum_offset: str
    leverage_adjusted: Literal[True]
    protected_open: time
    protected_close: time
    automatic_pause_at_band: Literal[False]
    reject_during_regulatory_halt: Literal[True]
    sources: tuple[PinnedSessionSource, ...] = Field(min_length=1)


class SessionTable(_CalendarFile):
    """Version 2 calendar data with source-verified venue session rows.

    The old version 1 file remains the default for existing publications. This
    explicit loader is the source of truth for new night-session consumers.
    """

    schema_version: Literal["atreides.market_calendar/2"]
    timezone: Literal["America/New_York"]
    rows: tuple[SessionRow, ...] = Field(min_length=1)
    band_rules: tuple[OvernightBandRule, ...] = Field(min_length=1)
    unverified: tuple[str, ...] = ()

    @property
    def calendar(self) -> MarketCalendar:
        return MarketCalendar(self)

    @classmethod
    def load(cls) -> Self:
        import hashlib
        import json

        path = Path(__file__).with_name("calendars") / "us_equities_v2.json"
        table = cls.model_validate_json(path.read_bytes())
        source_root = Path(__file__).parents[1] / "customer_protection/rules/sources"
        citations = [source for row in table.rows for source in row.sources]
        citations.extend(source for rule in table.band_rules for source in rule.sources)
        for citation in citations:
            source = source_root / f"{citation.source_id}.txt"
            data = source.read_bytes()
            metadata = json.loads(source.with_suffix(".txt.meta.json").read_bytes())
            actual = hashlib.sha256(data).hexdigest()
            sidecar = source.with_suffix(".txt.sha256").read_text().split()[0]
            if actual != citation.sha256 or actual != metadata["sha256"] or actual != sidecar:
                raise ValueError(f"SESSION_SOURCE checksum mismatch: {citation.source_id}")
            if " ".join(citation.quote.split()) not in " ".join(data.decode().split()):
                raise ValueError(f"SESSION_SOURCE quotation absent: {citation.source_id}")
        row_ids = [row.row_id for row in table.rows]
        if len(set(row_ids)) != len(row_ids):
            raise ValueError("SESSION_TABLE duplicate row identifier")
        rule_ids = {rule.rule_id for rule in table.band_rules}
        if any(row.band_rule_ref and row.band_rule_ref not in rule_ids for row in table.rows):
            raise ValueError("SESSION_TABLE missing band rule")
        return table

"""Effective-dated reference data used by the GR-1 Treasury slice."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Literal

from cannae_kernel.account import AccountStatus
from pydantic import BaseModel, ConfigDict, Field


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    provenance: str = Field(min_length=1)
    effective_date: date


class InstrumentRecord(_Record):
    cusip: str = Field(pattern=r"^[0-9A-Z*@#]{9}$")
    figi: str = Field(pattern=r"^BBG[0-9A-Z]{9}$")
    description: str = Field(min_length=1)


class LegalEntityRecord(_Record):
    lei: str = Field(pattern=r"^[0-9A-Z]{20}$")
    entity_id: str = Field(min_length=1)
    parent_lei: str | None = Field(default=None, pattern=r"^[0-9A-Z]{20}$")


class AccountRecord(_Record):
    account_id: str = Field(min_length=1)
    owner_lei: str = Field(pattern=r"^[0-9A-Z]{20}$")
    account_type: str = Field(min_length=1)
    status: AccountStatus = AccountStatus.APPLIED


class SettlementInstructionRecord(_Record):
    ssi_id: str = Field(min_length=1)
    account_id: str = Field(min_length=1)
    settlement_location: str = Field(min_length=1)
    cash_account_id: str = Field(min_length=1)
    securities_account_id: str = Field(min_length=1)


class ClearingRelationship(BaseModel):
    """A confirmed synthetic bilateral relationship, separate for day and night."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    member: str = Field(min_length=1)
    counterparty: str = Field(min_length=1)
    kind: Literal["CORRESPONDENT_CLEARING", "QSR", "AGU"]
    session: Literal["DAY", "OVERNIGHT"]
    effective_date: date
    retired_date: date | None = None
    confirmed_by: str = Field(min_length=1)


class _RelationshipPublication(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal["atreides.clearing_relationships/1"]
    synthetic: Literal[True]
    owner: str = Field(min_length=1)
    source_file: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_quote: str
    relationships: tuple[ClearingRelationship, ...]


_RELATIONSHIP_PUBLICATION = Path(__file__).with_name("clearing_relationships.json")


class OvernightRelationshipRegister:
    """Firm-owned reference data, loaded independently of a gate's caller.

    Securities and Exchange Commission Release 34-105565:
    "maintain separate Special Representative and Qualified Special Representative
    relationships for overnight trading sessions."
    The source checksum and exact excerpt are verified on every load. The gate
    receives member identifiers from its independent execution source; it cannot
    provide relationship rows, confirmation claims or an alternative file path.
    """

    def __init__(self, *, publication_path: Path | None = None) -> None:
        # Selected once by the simulation composition root, never by submit().
        raw = (publication_path or _RELATIONSHIP_PUBLICATION).read_bytes()
        self._publication = _RelationshipPublication.model_validate_json(raw)
        self.sha256 = hashlib.sha256(raw).hexdigest()
        folder = Path(__file__).parent / "customer_protection/rules/sources"
        if self._publication.source_file != "sec-34-105565.txt":
            raise ValueError("RELATIONSHIP_SOURCE unknown rule source")
        source = (folder / self._publication.source_file).read_bytes()
        expected = "7f2153672fb98afc40287d374d6e72bb4f69026e713a0836d99fceba3b976da0"
        if (
            self._publication.source_sha256 != expected
            or hashlib.sha256(source).hexdigest() != expected
            or self._publication.source_quote not in source.decode()
        ):
            raise ValueError("RELATIONSHIP_SOURCE checksum or primary excerpt mismatch")
        identities = [
            (row.member, row.counterparty, row.kind, row.session, row.effective_date)
            for row in self._publication.relationships
        ]
        if len(identities) != len(set(identities)):
            raise ValueError("RELATIONSHIP_DUPLICATE")
        if any(
            row.retired_date is not None and row.retired_date <= row.effective_date
            for row in self._publication.relationships
        ):
            raise ValueError("RELATIONSHIP_EFFECTIVE_INTERVAL")

    @classmethod
    def load(cls) -> OvernightRelationshipRegister:
        return cls()

    @property
    def owner(self) -> str:
        return self._publication.owner

    @property
    def rows(self) -> tuple[ClearingRelationship, ...]:
        return self._publication.relationships

    def lookup(
        self, member: str, counterparty: str, kind: str, session: str, trade_date: date
    ) -> ClearingRelationship | None:
        if kind not in {"CORRESPONDENT_CLEARING", "QSR", "AGU"} or session not in {
            "PRE_MARKET",
            "REGULAR",
            "POST_MARKET",
            "CLOSING_PERIOD",
            "OVERNIGHT",
        }:
            raise ValueError("RELATIONSHIP_LOOKUP_VOCABULARY")
        segment = "OVERNIGHT" if session == "OVERNIGHT" else "DAY"
        eligible = [
            row
            for row in self.rows
            if row.member == member
            and row.counterparty == counterparty
            and row.kind == kind
            and row.session == segment
            and row.effective_date <= trade_date
            and (row.retired_date is None or trade_date < row.retired_date)
        ]
        if len(eligible) > 1:
            raise ValueError("RELATIONSHIP_AMBIGUOUS")
        return eligible[0] if eligible else None

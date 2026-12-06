"""Synthetic firm-reference ownership, independent day and night eligibility."""

import json
from datetime import date
from pathlib import Path

import pytest

from atreides import reference_data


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

"""Private-use assessment and transient, verified monthly inputs."""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from moneylab.domain.values import Revision, distinct_ids
from moneylab.economics.paths import EconomicObservation
from moneylab.historical._records import CanonicalRecord, digest, require_digest
from moneylab.historical.provenance import DataUse, PermissionStatus
from moneylab.historical.research_catalog import CollectionDefinition, Universe
from moneylab.historical.research_collections import ResolvedCollection, resolve_all
from moneylab import _codec


# Deliberately independent of changes to the default research catalog. See HISTORICAL_SOURCE_USE.
_REVIEWED = frozenset({
    "59bbada41f0b3b05c9ee4a36e1070bea73be5d41b11113b1018def96964da110",
    "9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65",
    "831f029fc731630c090c9eea0205286cc850cb0aa695f764b78c47da6423009f",
    "61ced0fd99828a718ac96e85fd7d5d0393f464bc7bb3d1774712b388002227c7",
    "a53c136ea77cbb5242b887286652970790342c9b01645c0b104a370a34260013",
    "65d5574fc3a352ef0f614eb1b92d550dc57112374767d89ae1807caad67e4974",
    "74543a68e799bc0bc57e4e1a9f6dd9e96c673f6c58c2e5f6ae87a3850b1e44d5",
})


@dataclass(frozen=True, slots=True)
class Usage:
    review: Revision
    calibration: PermissionStatus = PermissionStatus.PERMITTED
    retain_parameters: PermissionStatus = PermissionStatus.PERMITTED
    private_simulation: PermissionStatus = PermissionStatus.PERMITTED
    distribute_parameters: PermissionStatus = PermissionStatus.UNKNOWN
    public_deployment: PermissionStatus = PermissionStatus.UNKNOWN
    commercial_use: PermissionStatus = PermissionStatus.UNKNOWN


PRIVATE = Usage(Revision("personal-calibration-2026-12-18", "1"))
FIXTURE = Usage(Revision("synthetic-validation-only", "1"))


def _roles(definition):
    if not isinstance(definition, CollectionDefinition):
        raise ValueError("expected an exact collection definition")
    for member in definition.members:
        if member.release.content_id not in _REVIEWED:
            raise PermissionError(f"unreviewed calibration release {member.release.content_id}")
    return distinct_ids(m.mapping.exposure or "inflation" for m in definition.members)


@dataclass(frozen=True, slots=True)
class EvidenceReference(CanonicalRecord):
    roles: tuple[str, ...]
    evidence_id: str
    collection: ResolvedCollection | None
    usage: Usage

    def __post_init__(self):
        require_digest(self.evidence_id)
        if not self.roles or self.roles != distinct_ids(self.roles):
            raise ValueError("expected canonical economic roles")
        c = self.collection
        if c is None:
            if self.usage != FIXTURE:
                raise PermissionError("synthetic use only")
            return
        if self.usage != PRIVATE or self.roles != _roles(c.definition) or self.evidence_id != c.content_id:
            raise PermissionError("inconsistent collection or use assessment")
        if tuple(h.series_id for h in c.histories) != tuple(m.mapping.series_id for m in c.definition.members):
            raise ValueError("inconsistent source histories")
        for entry in (c, *c.histories):
            for use in (DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH):
                if [r.status for r in entry.permissions if r.use is use] != [PermissionStatus.PERMITTED]:
                    raise PermissionError(f"unapproved {use.value}")


Column = tuple[tuple[date, Decimal], ...]


@dataclass(frozen=True, slots=True, init=False)
class Evidence:
    """Open with open_evidence or synthetic. Never deserialize observations as trusted history."""

    reference: EvidenceReference
    columns: tuple[Column, ...]

    @classmethod
    def _verified(cls, reference, columns):
        instance = object.__new__(cls)
        for role, column in zip(reference.roles, columns, strict=True):
            previous = date.min
            for day, rate in column:
                if type(day) is not date or day.day != 1 or day <= previous:
                    raise ValueError("unique, ascending first-of-month dates required")
                EconomicObservation(role, rate)
                if role == "inflation" and rate == -1:
                    raise ValueError("a zero price level cannot define inflation")
                previous = day
        object.__setattr__(instance, "reference", reference)
        object.__setattr__(instance, "columns", columns)
        return instance


def synthetic(columns: dict[str, dict[date, Decimal]]) -> Evidence:
    roles = distinct_ids(columns)
    data = tuple(tuple(sorted(columns[key].items())) for key in roles)
    identity = digest(_codec.dumps((roles, data)).encode())
    return Evidence._verified(EvidenceReference(roles, identity, None, FIXTURE), data)


def open_evidence(stores, definitions) -> tuple[Evidence, ...]:
    """Batch reverify all artifacts and derivations, including each longer marginal."""
    definitions = tuple(definitions)
    singles = {}
    for definition in definitions:
        _roles(definition)
        for m in definition.members:
            singles[m] = replace(definition, universe=Universe.REPLAY, members=(m,))
    panels = resolve_all(stores, (*definitions, *singles.values()))
    columns = {m: tuple((r.month, r.values[0]) for block in panel.blocks for r in block)
               for m, panel in zip(singles, panels[len(definitions):], strict=True)}
    result = []
    for panel in panels[:len(definitions)]:
        c = panel.manifest
        ref = EvidenceReference(_roles(c.definition), c.content_id, c, PRIVATE)
        data = {m.mapping.exposure or "inflation": columns[m] for m in c.definition.members}
        result.append(Evidence._verified(ref, tuple(data[r] for r in ref.roles)))
    return tuple(result)

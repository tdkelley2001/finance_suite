"""Compare validated release candidates without discarding canonical provenance."""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Context, Decimal, localcontext
from enum import Enum

from .acquisition import AcquisitionError, Candidate
from .provenance import ScopedRawArtifact, assess_raw_retention
from .releases import LoadedDataset
from .series import FiledReturnObservation, MissingReason, Observation, Period, Quality, SeriesReference


class Change(str, Enum):
    NEW = "new_observation"
    REVISED = "revised_value"
    RESOLVED = "missing_value_resolved"
    MISSING = "observation_newly_missing"
    REMOVED = "observation_removed"
    METADATA = "metadata_changed"
    PERMISSIONS = "permissions_changed"
    UNCHANGED = "unchanged"


@dataclass(frozen=True, slots=True)
class ObservationState:
    value: Decimal | None
    missing: MissingReason | None
    quality: Quality | None
    source_on: date | None
    vintage_on: date | None

    @classmethod
    def from_observation(cls, item: Observation | None):
        return cls(item.value, item.missing, item.quality, item.source_on, item.vintage_on) if item else None


@dataclass(frozen=True, slots=True)
class ObservationChange:
    period: Period
    category: Change
    previous: ObservationState | None
    candidate: ObservationState | None
    difference: Decimal | None


@dataclass(frozen=True, slots=True)
class SeriesChanges:
    previous: SeriesReference | None
    candidate: SeriesReference
    semantics_compatible: bool | None
    categories: tuple[Change, ...]
    unchanged_count: int
    observations: tuple[ObservationChange, ...]


def _artifact_evidence(artifact, link, raw_status):
    if isinstance(artifact, ScopedRawArtifact):
        native = tuple(item.permissions for item in artifact.source_series if item.source_series_id == link.source_series_id)
        if not native:
            return None
    else:
        native = ()
    return artifact.vintage_on, artifact.permissions, native, raw_status, artifact.retention


class _History:
    def __init__(self, series, sources, lineage, release_policy=None):
        self.sources = {item.revision: item for item in sources}
        self.by_id = {item.definition.revision.id: item for item in series}
        self.by_reference = {item.reference: item for item in (*lineage, *series)}
        self.release_policy = release_policy
        self.metadata = {}
        self.bits = {}
        self.observed = {}

    def signature(self, item):
        key = item.definition.revision
        if key not in self.metadata:
            definition = item.definition
            links = definition.sources
            sources = tuple(self.sources[link.source] for link in links)
            permissions = (self.release_policy, tuple(source.permissions for source in sources),
                           tuple(link.permissions for link in links))
            grouped, per_artifact = {}, {}
            for artifact in item.artifacts:
                records = []
                raw_status = assess_raw_retention(artifact, self.sources[artifact.source]).status
                for link in links:
                    if link.source == artifact.source and (
                            evidence := _artifact_evidence(artifact, link, raw_status)) is not None:
                        grouped.setdefault((link.source.id, link.source_series_id), set()).add(evidence)
                        records.append((link.source_series_id, evidence))
                per_artifact[artifact.content_id] = (artifact.source, tuple(records))
            vintage = {link: frozenset(record[0] for record in records) for link, records in grouped.items()}
            artifact_rights = {link: frozenset(record[1:] for record in records) for link, records in grouped.items()}
            self.bits[key] = per_artifact
            parents = tuple(sorted(
                (parent.revision.id, self.signature(self.by_reference[parent]), self.history(self.by_reference[parent]))
                for parent in item.normalization.inputs
            ))
            semantics = (
                definition.meaning, definition.measurement, definition.unit, definition.frequency, definition.timing,
                definition.currency, definition.adjustments, definition.construction,
                tuple((source.revision.id, source.methodology, link.source_series_id)
                      for source, link in zip(sources, links)),
                item.normalization.methodology, item.normalization.csv,
                tuple((identity, parts[0]) for identity, parts, _ in parents),
            )
            metadata = (
                replace(definition, sources=tuple(replace(link, permissions=None) for link in links)),
                tuple(replace(source, permissions=None) for source in sources), item.limitations, vintage,
                tuple((identity, parts[1], history) for identity, parts, history in parents),
            )
            rights = (permissions, artifact_rights, tuple((identity, parts[2]) for identity, parts, _ in parents))
            self.metadata[key] = semantics, metadata, rights
        return self.metadata[key]

    def observation_evidence(self, item, observation):
        artifact = self.bits[item.definition.revision].get(observation.artifact_content_id)
        if isinstance(observation, FiledReturnObservation):
            return (*artifact, observation.filings)
        return artifact

    def history(self, item):
        key = item.definition.revision
        if key not in self.observed:
            self.observed[key] = tuple(
                (row.period, ObservationState.from_observation(row), self.observation_evidence(item, row))
                for row in item.observations
            )
        return self.observed[key]


def _period_permissions(evidence):
    return tuple((native, record[1:]) for native, record in evidence[1]) if evidence else ()


def _observation_change(before, after, compatible, old_evidence, new_evidence):
    previous, candidate = map(ObservationState.from_observation, (before, after))
    difference = None
    if previous is None:
        category = Change.NEW
    elif candidate is None:
        category = Change.REMOVED
    elif previous.value is None and candidate.value is not None:
        category = Change.RESOLVED
    elif previous.value is not None and candidate.value is None:
        category = Change.MISSING
    elif previous.value != candidate.value:
        category = Change.REVISED
        if compatible:
            with localcontext(Context(prec=74)):
                difference = candidate.value - previous.value
    elif previous != candidate or old_evidence != new_evidence:
        category = Change.METADATA
    else:
        return None
    return ObservationChange((after or before).period, category, previous, candidate, difference)


def compare(prior: LoadedDataset | None, candidate: Candidate) -> tuple[SeriesChanges, ...]:
    """Compare observed history only after the adapter verified its requested coverage."""
    proposed = _History(candidate.series, candidate.sources, ())
    windows = {window.series_id: window for window in candidate.rechecked}
    if prior is None:
        return tuple(SeriesChanges(None, item.reference, None, (Change.NEW,), 0, ()) for item in candidate.series)
    accepted = _History(prior.series, prior.release.sources, prior.lineage, prior.release.permissions)
    if not accepted.by_id.keys() <= proposed.by_id.keys():
        raise AcquisitionError("candidate is missing a previously accepted series")
    results = []
    for key, new in proposed.by_id.items():
        old = accepted.by_id.get(key)
        if old is None:
            results.append(SeriesChanges(None, new.reference, None, (Change.NEW,), 0, ()))
            continue
        old_rows = {row.period: row for row in old.observations}
        new_rows = {row.period: row for row in new.observations}
        categories = set()
        differences = []
        window = windows[key]
        if any(not window.start_on <= period.start_on <= window.through for period in old_rows):
            raise AcquisitionError(f"candidate did not recheck all previously accepted periods for {key}")
        if old_rows.keys() - new_rows.keys() and not window.authoritative_removals:
            raise AcquisitionError(f"candidate cannot verify removal of previously accepted periods for {key}")
        old_semantics, old_metadata, old_rights = accepted.signature(old)
        new_semantics, new_metadata, new_rights = proposed.signature(new)
        compatible = old_semantics == new_semantics
        if not compatible or old_metadata != new_metadata:
            categories.add(Change.METADATA)
        if old_rights != new_rights:
            categories.add(Change.PERMISSIONS)
        for period in sorted(old_rows.keys() | new_rows.keys()):
            before, after = old_rows.get(period), new_rows.get(period)
            old_evidence = accepted.observation_evidence(old, before) if before else None
            new_evidence = proposed.observation_evidence(new, after) if after else None
            if before and after and _period_permissions(old_evidence) != _period_permissions(new_evidence):
                categories.add(Change.PERMISSIONS)
            change = _observation_change(before, after, compatible, old_evidence, new_evidence)
            if change is not None:
                differences.append(change)
                categories.add(change.category)
        results.append(SeriesChanges(old.reference, new.reference, compatible,
                                     tuple(sorted(categories, key=lambda value: value.value)) or (Change.UNCHANGED,),
                                     len(old_rows) + len(new_rows.keys() - old_rows.keys()) - len(differences),
                                     tuple(differences)))
    return tuple(results)

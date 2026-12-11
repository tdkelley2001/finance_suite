"""Run independent acquisitions and select the latest accepted exact release."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from moneylab.domain.values import Revision

from ._records import CanonicalRecord, HistoricalDataError, digest, utc_timestamp
from .acquisition import AcquisitionError, AcquisitionSkipped, Adapter, Candidate, RecheckedWindow, Transport
from .coverage import inspect_coverage
from .provenance import DataUse, PermissionStatus
from .releases import DatasetRelease, assess_usage
from .revisions import Change, SeriesChanges, compare
from .series import SeriesReference, Unit
from .storage import HistoricalStore, ReleaseReference


class Status(str, Enum):
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class UseResult:
    use: DataUse
    status: PermissionStatus


@dataclass(frozen=True, slots=True)
class AcquiredSeries:
    reference: SeriesReference
    native_ids: tuple[str, ...]
    measurement: str
    frequency: str
    source_unit: str
    unit: Unit
    first: date | None
    latest: date | None
    first_usable: date | None
    latest_usable: date | None
    usable_count: int
    explicit_missing_count: int
    calendar_gap_count: int
    vintage_dates: tuple[date, ...]
    permissions: tuple[UseResult, ...]
    limitations: str


@dataclass(frozen=True, slots=True)
class RefreshReport(CanonicalRecord):
    collection_id: str
    adapter: Revision
    acquired_at: str
    as_of: date
    status: Status
    message: str
    previous: ReleaseReference | None = None
    current: ReleaseReference | None = None
    sources: tuple[Revision, ...] = ()
    rechecked: tuple[RecheckedWindow, ...] = ()
    artifacts: tuple[str, ...] = ()
    coverage: tuple[AcquiredSeries, ...] = ()
    changes: tuple[SeriesChanges, ...] = ()
    schema_version: int = 1


@dataclass(frozen=True, slots=True)
class _Pointer(CanonicalRecord):
    reference: ReleaseReference


def _collection_key(collection_id):
    Revision(collection_id, "current")
    return digest(collection_id.encode("utf-8"))


class RefreshState:
    """Mutable selectors and immutable reports beside the existing historical store."""

    def __init__(self, store: HistoricalStore):
        self.store = store

    def current(self, collection_id):
        path = self.store._path("current", _collection_key(collection_id))
        if not path.exists():
            return None
        reference = self.store._record(path, _Pointer).reference
        if reference.revision.id != collection_id:
            raise HistoricalDataError("current release pointer belongs to another collection")
        return self.store.load_release(reference.revision, expected_content_id=reference.content_id)

    @contextmanager
    def locked(self, collection_id):
        lock_path = self.store._path("current", _collection_key(collection_id), ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.store._within_root(lock_path)
        with lock_path.open("a+b") as handle:
            try:
                if os.name == "nt":
                    from msvcrt import LK_NBLCK, locking

                    handle.seek(0)
                    locking(handle.fileno(), LK_NBLCK, 1)
                else:
                    from fcntl import LOCK_EX, LOCK_NB, flock

                    flock(handle, LOCK_EX | LOCK_NB)
            except OSError:
                raise AcquisitionError("collection is already being refreshed or its lock is unavailable") from None
            yield

    def select(self, reference):
        self.store.load_release(reference.revision, expected_content_id=reference.content_id)
        path = self.store._path("current", _collection_key(reference.revision.id))
        temporary = None
        try:
            with NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(_Pointer(reference).to_json().encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            self.store._within_root(path)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def report_path(self, content_id):
        return self.store._path("reports", content_id)

    def save_report(self, report):
        self.store._put(self.report_path(report.content_id), report.to_json().encode("utf-8"))


def _validate_candidate(candidate):
    registry = {item.revision: item for item in candidate.sources}
    windows = {item.series_id: item for item in candidate.rechecked}
    ids = {item.definition.revision.id for item in candidate.series}
    units = dict(candidate.source_units)
    if (not ids or len(ids) != len(candidate.series) or len(registry) != len(candidate.sources)
            or ids != windows.keys() or len(windows) != len(candidate.rechecked)
            or not units.keys() <= ids or len(units) != len(candidate.source_units)):
        raise AcquisitionError("candidate series and validated acquisition windows do not match")
    artifacts = {payload.artifact for payload in candidate.artifacts}
    if (len(artifacts) != len(candidate.artifacts) or any(artifact.source not in registry for artifact in artifacts)
            or artifacts != {artifact for series in candidate.series for artifact in series.artifacts}):
        raise AcquisitionError("candidate artifact inventory does not match the contributing evidence")
    known = set()
    for series in candidate.series:
        window = windows[series.definition.revision.id]
        if (window.start_on > window.through or not series.observations
                or not set(series.normalization.inputs) <= known
                or series.observations[0].period.start_on < window.start_on
                or series.observations[-1].period.start_on > window.through):
            raise AcquisitionError("candidate observation coverage or lineage is invalid")
        known.add(series.reference)
    for use in (DataUse.ACQUISITION, DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH):
        assessed = assess_usage(candidate.series, candidate.sources, use, lineage=candidate.series)
        if not assessed.explicitly_permitted:
            raise AcquisitionSkipped(f"candidate requires explicit {use.value} permission ({assessed.status.value})")
    return registry


def _coverage(candidate, accepted_references):
    def start(period):
        return period.start_on if period else None

    units = dict(candidate.source_units)
    for series in candidate.series:
        summary = inspect_coverage(series)
        definition = summary.definition
        key = definition.revision.id
        unit = units.get(key)
        source_unit = unit.value if unit else "unspecified"
        if series.normalization.inputs:
            parent_units = {units[parent.revision.id].value for parent in series.normalization.inputs
                            if parent.revision.id in units}
            source_unit = "derived_from_" + "_and_".join(sorted(parent_units)) if parent_units else "derived"
        permissions = tuple(UseResult(use, assess_usage(
            (series,), candidate.sources, use, lineage=candidate.series if series.normalization.inputs else (),
        ).status) for use in DataUse)
        yield AcquiredSeries(
            accepted_references[key], tuple(item.source_series_id for item in definition.sources),
            definition.measurement.value, definition.frequency.value, source_unit, definition.unit,
            start(summary.first_period), start(summary.last_period),
            start(summary.first_usable), start(summary.last_usable),
            summary.observation_count - summary.explicit_missing_count, summary.explicit_missing_count,
            len(summary.gaps), tuple(sorted({item.vintage_on for item in (*series.artifacts, *series.observations)
                                            if item.vintage_on is not None})), permissions,
            "\n".join(text for text in (definition.limitations, series.limitations) if text),
        )


def _publish(state, adapter, candidate, prior, stamp, as_of):
    registry = _validate_candidate(candidate)
    changes = compare(prior, candidate)
    updated = any(item.categories != (Change.UNCHANGED,) for item in changes)
    previous = ReleaseReference(prior.release.revision, prior.release.content_id) if prior else None
    for payload in candidate.artifacts:
        state.store.save_artifact(payload.artifact, registry[payload.artifact.source], data=payload.data)
    current = previous
    references = prior.release.series if prior else ()
    if updated:
        references = tuple(state.store.save_series(item) for item in candidate.series)
        # An exact snapshot fingerprint also distinguishes different candidates from the same timestamp.
        marker = digest("".join(reference.content_id for reference in references).encode("ascii"))
        release = DatasetRelease(Revision(adapter.collection_id, f"{stamp}-{marker}"), stamp, references,
                                 candidate.sources, limitations="Structural validation. See the acquisition report.")
        current = state.store.save_release(release)
    report = RefreshReport(
        adapter.collection_id, adapter.revision, stamp, as_of, Status.UPDATED if updated else Status.UNCHANGED,
        "New immutable release published." if updated else "Equivalent history. Existing exact release retained.",
        previous, current, tuple(item.revision for item in candidate.sources), candidate.rechecked,
        tuple(item.artifact.content_id for item in candidate.artifacts),
        tuple(_coverage(candidate, {reference.revision.id: reference for reference in references})), changes,
    )
    state.save_report(report)
    if updated:
        state.select(current)
    return report


def refresh(
    store: HistoricalStore, adapters: tuple[Adapter, ...], transport: Transport, *,
    acquired_at: str | None = None, as_of: date | None = None,
) -> tuple[RefreshReport, ...]:
    """Refresh each configured collection without requiring the others to succeed."""
    stamp = utc_timestamp(acquired_at or datetime.now(timezone.utc).isoformat())
    as_of = as_of or date.fromisoformat(stamp[:10])
    state = RefreshState(store)
    reports = []
    for adapter in adapters:
        previous = None
        try:
            with state.locked(adapter.collection_id):
                prior = state.current(adapter.collection_id)
                if prior:
                    previous = ReleaseReference(prior.release.revision, prior.release.content_id)
                candidate = adapter.acquire(transport, acquired_at=stamp, as_of=as_of)
                reports.append(_publish(state, adapter, candidate, prior, stamp, as_of))
                continue
        except AcquisitionSkipped as exc:
            status, message = Status.SKIPPED, str(exc)
        except AcquisitionError as exc:
            status, message = Status.FAILED, str(exc)
        except HistoricalDataError:
            status, message = Status.FAILED, "Canonical data or current reference failed validation."
        except OSError:
            status, message = Status.FAILED, "Local acquisition storage operation failed."
        report = RefreshReport(adapter.collection_id, adapter.revision, stamp, as_of, status, message,
                               previous, previous, tuple(source.revision for source in getattr(adapter, "sources", ())))
        state.save_report(report)
        reports.append(report)
    return tuple(reports)

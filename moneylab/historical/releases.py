"""Exact historical releases and conservative eligibility for selected data."""

from dataclasses import dataclass
from datetime import date
from enum import Enum

from moneylab.domain.values import Revision, calendar_date, distinct_ids, distinct_records

from ._records import CanonicalRecord, HistoricalDataError, require_revision, utc_timestamp
from .provenance import (
    DataUse, PermissionFinding, PermissionPolicy, PermissionStatus, ScopedRawArtifact, SourceDefinition, UsageAssessment,
    _check_policy, assess_findings, assess_raw_retention,
    permission_findings, verify_artifact_source,
)
from .series import NormalizedSeries, SeriesReference


class ReleaseValidation(str, Enum):
    STRUCTURAL = "structural"


@dataclass(frozen=True, slots=True)
class DatasetRelease(CanonicalRecord):
    revision: Revision
    created_at: str
    series: tuple[SeriesReference, ...]
    sources: tuple[SourceDefinition, ...]
    published_on: date | None = None
    permissions: PermissionPolicy | None = None
    limitations: str = ""
    validation: ReleaseValidation = ReleaseValidation.STRUCTURAL
    schema_version: int = 1

    def __post_init__(self):
        require_revision(self.revision)
        object.__setattr__(self, "created_at", utc_timestamp(self.created_at))
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise HistoricalDataError("unsupported dataset release schema")
        if self.validation is not ReleaseValidation.STRUCTURAL:
            raise HistoricalDataError("expected structural dataset validation status")
        if self.published_on is not None:
            calendar_date(self.published_on)
        _check_policy(self.permissions)
        if not isinstance(self.limitations, str):
            raise HistoricalDataError("expected release limitations")
        series = distinct_records(self.series, SeriesReference, key=lambda item: item.revision.id)
        sources = distinct_records(self.sources, SourceDefinition, key=lambda item: (item.revision.id, item.revision.version))
        if not series or not sources:
            raise HistoricalDataError("a dataset release requires series references and source definitions")
        object.__setattr__(self, "series", series)
        object.__setattr__(self, "sources", sources)


def validate_sources(series: NormalizedSeries, sources: dict[Revision, SourceDefinition]) -> None:
    for item in series.definition.sources:
        if item.source not in sources:
            raise HistoricalDataError("series references a source revision absent from the release registry")
    for artifact in series.artifacts:
        verify_artifact_source(artifact, sources[artifact.source])


def _contributing_artifact_policies(artifacts, link):
    for artifact in artifacts:
        if artifact.source != link.source:
            continue
        if isinstance(artifact, ScopedRawArtifact):
            for native in artifact.source_series:
                if native.source_series_id == link.source_series_id:
                    yield artifact, (artifact.permissions, native.permissions)
        else:
            yield artifact, (artifact.permissions,)


def assess_usage(series, sources, use: DataUse, *, lineage=(), release_permissions=None) -> UsageAssessment:
    """Intersect applicable declarations for every selected source and artifact."""
    registry = {item.revision: item for item in distinct_records(
        sources, SourceDefinition, key=lambda item: (item.revision.id, item.revision.version),
    )}
    _check_policy(release_permissions)
    findings = list(permission_findings(use, "dataset release", (release_permissions,), require_evidence=False))
    pending = list(series)
    if not pending:
        raise HistoricalDataError("usage assessment requires at least one selected series")
    parents = {item.reference: item for item in lineage}
    visited = set()
    while pending:
        item = pending.pop()
        reference = item.reference
        if reference in visited:
            continue
        visited.add(reference)
        for reference in item.normalization.inputs:
            if reference in parents:
                pending.append(parents[reference])
            else:
                findings.append(PermissionFinding(f"lineage/{reference.content_id}", PermissionStatus.UNKNOWN))
        validate_sources(item, registry)
        if use is DataUse.RETAIN_RAW_BYTES:
            if not item.artifacts:
                findings.append(PermissionFinding(f"{item.definition.revision.id}/raw artifacts", PermissionStatus.UNKNOWN))
            for artifact in item.artifacts:
                findings.extend(assess_raw_retention(artifact, registry[artifact.source]).findings)
        for link in item.definition.sources:
            source = registry[link.source]
            artifacts = tuple(_contributing_artifact_policies(item.artifacts, link))
            scope = f"{item.definition.revision.id}/{source.revision.id}/{link.source_series_id}"
            policies = (source.permissions, link.permissions)
            if not artifacts:
                findings.extend(permission_findings(use, scope, policies))
            for artifact, additional in artifacts:
                findings.extend(permission_findings(use, f"{scope}/{artifact.content_id}", policies + additional))
    return assess_findings(use, findings)


@dataclass(frozen=True, slots=True)
class LoadedDataset:
    release: DatasetRelease
    series: tuple[NormalizedSeries, ...]
    lineage: tuple[NormalizedSeries, ...] = ()

    def assess_usage(self, use: DataUse, *, series_ids=None) -> UsageAssessment:
        if series_ids is None:
            selected = self.series
        else:
            ids = distinct_ids(series_ids)
            catalog = {item.definition.revision.id: item for item in self.series}
            if not set(ids) <= catalog.keys():
                raise HistoricalDataError("selection references a series outside the exact dataset release")
            selected = tuple(catalog[key] for key in ids)
        return assess_usage(selected, self.release.sources, use, lineage=self.lineage,
                            release_permissions=self.release.permissions)

"""Content-addressed local storage and no-clobber release publication."""

from dataclasses import dataclass
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from moneylab import _codec
from moneylab.domain.values import Revision, distinct_ids

from ._records import CanonicalRecord, HistoricalDataError, digest, require_digest, require_revision
from .provenance import (
    DataUse, PermissionStatus, RawArtifact, RawRetention, SourceDefinition, assess_raw_retention, verify_artifact_source,
)
from .releases import DatasetRelease, LoadedDataset, assess_usage, validate_sources
from .series import NormalizedSeries, SeriesReference


def _revision_key(revision) -> str:
    require_revision(revision)
    return digest(_codec.dumps(revision).encode("utf-8"))


def _require_retention(assessment, label):
    if not assessment.explicitly_permitted:
        scopes = sorted({item.scope for item in assessment.findings if item.status is not PermissionStatus.PERMITTED})
        raise HistoricalDataError(
            f"{label} requires explicit permission ({assessment.status.value}): {', '.join(scopes)}",
        )


@dataclass(frozen=True, slots=True)
class ReleaseReference:
    revision: Revision
    content_id: str

    def __post_init__(self):
        require_revision(self.revision)
        require_digest(self.content_id)


@dataclass(frozen=True, slots=True)
class _Manifest(CanonicalRecord):
    content_id_recorded: str
    release: DatasetRelease

    def __post_init__(self):
        require_digest(self.content_id_recorded)
        if not isinstance(self.release, DatasetRelease) or self.release.content_id != self.content_id_recorded:
            raise HistoricalDataError("dataset release manifest content ID does not match the release")


@dataclass(slots=True)
class _VerifiedDependencies:
    series: dict
    artifacts: dict


class HistoricalStore:
    """Store immutable records under an explicitly configured local directory."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _directory(self, section):
        path = self.root / section
        self._within_root(path)
        return path

    def _within_root(self, path):
        # Resolve the directory to detect redirected parents. A newly created
        # hard-link leaf on Windows need not resolve to the name used to open it.
        anchor = path if path.is_dir() else path.parent
        if (not path.is_relative_to(self.root) or path.is_symlink()
                or not anchor.resolve().is_relative_to(self.root)):
            raise HistoricalDataError("historical storage path leaves its configured root or uses a symlink")

    def _path(self, section, key, suffix=".json"):
        require_digest(key)
        path = self._directory(section) / (key + suffix)
        self._within_root(path)
        return path

    def _read(self, path):
        self._within_root(path)
        try:
            return path.read_bytes()
        except OSError as exc:
            raise HistoricalDataError(f"missing or unreadable stored historical record {path.name}") from exc

    def _record(self, path, expected_type, content_id=None):
        data = self._read(path)
        if content_id is not None and digest(data) != content_id:
            raise HistoricalDataError(f"stored {expected_type.__name__} content ID mismatch")
        try:
            result = expected_type.from_json(data.decode("utf-8"))
        except ValueError as exc:
            raise HistoricalDataError(f"invalid stored {expected_type.__name__}: {exc}") from exc
        if result.to_json().encode("utf-8") != data:
            raise HistoricalDataError(f"stored {expected_type.__name__} is not canonical")
        return result

    def _put(self, path, data):
        self._within_root(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._within_root(path.parent)
        if path.exists():
            if self._read(path) != data:
                raise HistoricalDataError(f"immutable historical record already exists with different content: {path.name}")
            return
        temporary = None
        try:
            with NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            self._within_root(path)
            try:
                os.link(temporary, path)
            except FileExistsError:
                if self._read(path) != data:
                    raise HistoricalDataError(
                        f"immutable historical record already exists with different content: {path.name}",
                    ) from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def save_source(self, source: SourceDefinition) -> str:
        if not isinstance(source, SourceDefinition):
            raise HistoricalDataError("expected a versioned source definition")
        self._put(self._path("sources", _revision_key(source.revision)), source.to_json().encode("utf-8"))
        return source.content_id

    def load_source(self, revision: Revision) -> SourceDefinition:
        source = self._record(self._path("sources", _revision_key(revision)), SourceDefinition)
        if source.revision != revision:
            raise HistoricalDataError("stored source revision differs from the requested revision")
        return source

    def save_artifact(self, artifact: RawArtifact, source: SourceDefinition, *, data: bytes | None = None) -> str:
        if not isinstance(artifact, RawArtifact):
            raise HistoricalDataError("expected a raw artifact reference")
        verify_artifact_source(artifact, source)
        if artifact.retention is RawRetention.RETAINED:
            _require_retention(assess_raw_retention(artifact, source), "raw retention")
            artifact.verify(data)
        elif data is not None:
            raise HistoricalDataError("reference-only artifacts do not retain source bytes")
        self.save_source(source)
        if artifact.retention is RawRetention.RETAINED:
            self._put(self._path("raw", artifact.sha256, ".bin"), data)
        key = artifact.content_id
        self._put(self._path("artifacts", key), artifact.to_json().encode("utf-8"))
        return key

    def load_raw(self, artifact: RawArtifact) -> bytes:
        if artifact.retention is not RawRetention.RETAINED:
            raise HistoricalDataError("source bytes were not retained for this artifact reference")
        data = self._read(self._path("raw", artifact.sha256, ".bin"))
        artifact.verify(data)
        return data

    def load_artifact(self, content_id: str) -> RawArtifact:
        artifact = self._record(self._path("artifacts", content_id), RawArtifact, content_id)
        verify_artifact_source(artifact, self.load_source(artifact.source))
        if artifact.retention is RawRetention.RETAINED:
            self.load_raw(artifact)
        return artifact

    def _verify_dependencies(self, series, memo):
        for artifact in series.artifacts:
            key = artifact.content_id
            if key not in memo.artifacts:
                memo.artifacts[key] = self.load_artifact(key)
            if memo.artifacts[key] != artifact:
                raise HistoricalDataError("normalized series artifact differs from the registered artifact")
        sources = set(series.definition.sources)
        raw = set(series.artifacts)
        for reference in series.normalization.inputs:
            parent = self._load_series(reference, memo)
            if not set(parent.definition.sources) <= sources or not set(parent.artifacts) <= raw:
                raise HistoricalDataError("derived series must preserve all contributing source and artifact restrictions")

    def save_series(self, series: NormalizedSeries) -> SeriesReference:
        return self._save_series(series, _VerifiedDependencies({}, {}))

    def _save_series(self, series, memo):
        if not isinstance(series, NormalizedSeries):
            raise HistoricalDataError("expected a normalized historical series")
        self._verify_dependencies(series, memo)
        source_revisions = {link.source for link in series.definition.sources}
        registry = tuple(self.load_source(revision) for revision in source_revisions)
        assessment = assess_usage((series,), registry, DataUse.RETAIN_NORMALIZED_OBSERVATIONS, lineage=memo.series.values())
        _require_retention(assessment, "normalized retention")
        reference = series.reference
        self._put(self._path("series", reference.content_id), series.to_json().encode("utf-8"))
        memo.series[reference.content_id] = series
        return reference

    def _load_series(self, reference, memo):
        if not isinstance(reference, SeriesReference):
            raise HistoricalDataError("expected an exact normalized series reference")
        key = reference.content_id
        if key not in memo.series:
            series = self._record(self._path("series", key), NormalizedSeries, key)
            self._verify_dependencies(series, memo)
            memo.series[key] = series
        result = memo.series[key]
        if result.definition.revision != reference.revision:
            raise HistoricalDataError("stored series revision differs from the requested revision")
        return result

    def load_series(self, reference: SeriesReference) -> NormalizedSeries:
        return self._load_series(reference, _VerifiedDependencies({}, {}))

    def _resolve_release(self, release, *, series_ids=None, memo=None):
        registry = {item.revision: item for item in release.sources}
        memo = memo or _VerifiedDependencies({}, {})
        references = release.series
        if series_ids is not None:
            ids = set(distinct_ids(series_ids))
            if not ids or not ids <= {reference.revision.id for reference in references}:
                raise HistoricalDataError("selection requires series in the exact historical release")
            references = tuple(reference for reference in references if reference.revision.id in ids)
        selected = tuple(self._load_series(reference, memo) for reference in references)
        for item in memo.series.values():
            validate_sources(item, registry)
        for source in release.sources:
            if self.load_source(source.revision) != source:
                raise HistoricalDataError("release source definition differs from the stored revision")
        return LoadedDataset(release, selected, tuple(memo.series.values()))

    def save_release(self, release: DatasetRelease, *, series=()) -> ReleaseReference:
        """Publish after validating exact dependencies, optionally saving series in ancestry order."""
        if not isinstance(release, DatasetRelease):
            raise HistoricalDataError("expected a dataset release")
        series = tuple(series)
        if any(not isinstance(item, NormalizedSeries) or item.reference not in release.series for item in series):
            raise HistoricalDataError("staged series must belong to the exact dataset release")
        for source in release.sources:
            self.save_source(source)
        memo = _VerifiedDependencies({}, {})
        for item in series:
            self._save_series(item, memo)
        dataset = self._resolve_release(release, memo=memo)
        _require_retention(dataset.assess_usage(DataUse.RETAIN_NORMALIZED_OBSERVATIONS), "release publication")
        reference = ReleaseReference(release.revision, release.content_id)
        manifest = _Manifest(reference.content_id, release)
        self._put(self._path("releases", _revision_key(reference.revision)), manifest.to_json().encode("utf-8"))
        return reference

    def load_manifest(self, revision: Revision, *, expected_content_id: str | None = None) -> DatasetRelease:
        """Inspect exact revision membership. Loading observations still verifies all selected dependencies."""
        if expected_content_id is not None:
            require_digest(expected_content_id)
        manifest = self._record(self._path("releases", _revision_key(revision)), _Manifest)
        if manifest.release.revision != revision:
            raise HistoricalDataError("stored release revision differs from the requested revision")
        if expected_content_id is not None and manifest.content_id_recorded != expected_content_id:
            raise HistoricalDataError("stored release differs from the requested content ID")
        return manifest.release

    def load_release(self, revision: Revision, *, expected_content_id: str | None = None, series_ids=None) -> LoadedDataset:
        release = self.load_manifest(revision, expected_content_id=expected_content_id)
        return self._resolve_release(release, series_ids=series_ids)

    def list_releases(self) -> tuple[ReleaseReference, ...]:
        existing = []
        for path in self._directory("releases").glob("*.json"):
            require_digest(path.stem)
            manifest = self._record(path, _Manifest)
            revision = manifest.release.revision
            if _revision_key(revision) != path.stem:
                raise HistoricalDataError("stored release filename disagrees with its revision")
            existing.append(ReleaseReference(revision, manifest.content_id_recorded))
        return tuple(sorted(existing, key=lambda item: (item.revision.id, item.revision.version)))

"""Historical publishers, rights evidence, and source artifact references."""

from dataclasses import dataclass
from datetime import date
from enum import Enum

from moneylab import _codec
from moneylab.domain.values import Revision, calendar_date, distinct_records, identifier

from ._records import CanonicalRecord, HistoricalDataError, digest, public_url, require_digest, require_revision, utc_timestamp


class DataUse(str, Enum):
    ACQUISITION = "acquisition"
    ACQUIRE_AND_STORE = "acquire_and_store"
    RETAIN_RAW_BYTES = "retain_raw_bytes"
    RETAIN_NORMALIZED_OBSERVATIONS = "retain_normalized_observations"
    INTERNAL_RESEARCH = "internal_research"
    PUBLIC_COMPUTATION = "public_computation"
    DERIVED_OUTPUT_DISPLAY = "derived_output_display"
    RAW_DISPLAY = "raw_display"
    RAW_REDISTRIBUTION = "raw_redistribution"


class PermissionStatus(str, Enum):
    PERMITTED = "permitted"
    PROHIBITED = "prohibited"
    CONDITIONAL = "conditional"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class UsagePermission:
    use: DataUse
    status: PermissionStatus
    conditions: str = ""

    def __post_init__(self):
        if not isinstance(self.use, DataUse) or not isinstance(self.status, PermissionStatus):
            raise HistoricalDataError("expected a recognized use and permission status")
        if not isinstance(self.conditions, str) or (self.status is PermissionStatus.CONDITIONAL and not self.conditions.strip()):
            raise HistoricalDataError("conditional permission requires recorded conditions")
        if self.status is PermissionStatus.PERMITTED and self.conditions.strip():
            raise HistoricalDataError("record unresolved usage conditions as conditional permission")


@dataclass(frozen=True, slots=True)
class PermissionPolicy(CanonicalRecord):
    revision: Revision
    rules: tuple[UsagePermission, ...] = ()
    terms_url: str | None = None
    license_reference: str | None = None
    reviewed_on: date | None = None
    reviewer: Revision | None = None
    attribution: str = ""

    def __post_init__(self):
        require_revision(self.revision)
        public_url(self.terms_url)
        if self.license_reference is not None:
            identifier(self.license_reference)
        if self.reviewed_on is not None:
            calendar_date(self.reviewed_on)
        if self.reviewer is not None:
            require_revision(self.reviewer)
        if not isinstance(self.attribution, str):
            raise HistoricalDataError("expected attribution text")
        object.__setattr__(self, "rules", distinct_records(self.rules, UsagePermission, key=lambda rule: rule.use.value))


def _check_policy(value):
    if value is not None and not isinstance(value, PermissionPolicy):
        raise HistoricalDataError("expected a usage permission policy")


class AcquisitionMethod(str, Enum):
    LOCAL_FILE = "local_file"
    MANUAL_DOWNLOAD = "manual_download"
    PUBLIC_API = "public_api"
    PROGRAMMATIC_DOWNLOAD = "programmatic_download"


@dataclass(frozen=True, slots=True)
class SourceDefinition(CanonicalRecord):
    revision: Revision
    publisher: str
    name: str
    acquisition_methods: tuple[AcquisitionMethod, ...]
    official_url: str | None = None
    documentation_url: str | None = None
    methodology: Revision | None = None
    permissions: PermissionPolicy | None = None
    notes: str = ""

    def __post_init__(self):
        require_revision(self.revision)
        identifier(self.publisher)
        identifier(self.name)
        methods = tuple(self.acquisition_methods)
        if not methods or any(not isinstance(item, AcquisitionMethod) for item in methods) or len(set(methods)) != len(methods):
            raise HistoricalDataError("source requires distinct explicit acquisition methods")
        object.__setattr__(self, "acquisition_methods", tuple(sorted(methods, key=lambda value: value.value)))
        public_url(self.official_url)
        public_url(self.documentation_url)
        if self.methodology is not None:
            require_revision(self.methodology)
        _check_policy(self.permissions)
        if not isinstance(self.notes, str):
            raise HistoricalDataError("expected source notes")


@dataclass(frozen=True, slots=True)
class SourceSeries:
    source: Revision
    source_series_id: str
    permissions: PermissionPolicy | None = None

    def __post_init__(self):
        require_revision(self.source)
        identifier(self.source_series_id)
        _check_policy(self.permissions)


class ArtifactFormat(str, Enum):
    CSV = "csv"
    TEXT = "text"
    ZIP = "zip"
    EXCEL = "excel"
    JSON = "json"
    OTHER = "other"


class RawRetention(str, Enum):
    RETAINED = "retained"
    REFERENCE_ONLY = "reference_only"


@dataclass(frozen=True, slots=True)
class RawArtifact(CanonicalRecord):
    source: Revision
    name: str
    format: ArtifactFormat
    sha256: str
    byte_size: int
    acquisition_method: AcquisitionMethod
    retention: RawRetention
    acquired_at: str | None = None
    vintage_on: date | None = None
    retrieval_url: str | None = None
    permissions: PermissionPolicy | None = None
    notes: str = ""

    def __post_init__(self):
        require_revision(self.source)
        identifier(self.name)
        if self.name in {".", ".."} or any(ch in "/\\:" or ord(ch) < 32 for ch in self.name):
            raise HistoricalDataError("artifact name must be a filename or logical name without a path")
        require_digest(self.sha256)
        if type(self.byte_size) is not int or self.byte_size < 0:
            raise HistoricalDataError("artifact byte size must be a nonnegative integer")
        if (not isinstance(self.format, ArtifactFormat) or not isinstance(self.acquisition_method, AcquisitionMethod)
                or not isinstance(self.retention, RawRetention)):
            raise HistoricalDataError("expected artifact format, acquisition method, and retention status")
        if self.acquired_at is not None:
            object.__setattr__(self, "acquired_at", utc_timestamp(self.acquired_at))
        if self.vintage_on is not None:
            calendar_date(self.vintage_on)
        public_url(self.retrieval_url)
        if self.acquisition_method in {AcquisitionMethod.PUBLIC_API, AcquisitionMethod.PROGRAMMATIC_DOWNLOAD} and (
            self.acquired_at is None or self.retrieval_url is None
        ):
            raise HistoricalDataError("programmatic acquisitions require a retrieval URL and acquisition timestamp")
        _check_policy(self.permissions)
        if not isinstance(self.notes, str):
            raise HistoricalDataError("expected artifact notes")

    @classmethod
    def from_bytes(cls, data: bytes, /, **metadata):
        if not isinstance(data, bytes):
            raise HistoricalDataError("expected original source bytes")
        return cls(sha256=digest(data), byte_size=len(data), **metadata)

    @classmethod
    def from_json(cls, payload: str):
        record_type = ScopedRawArtifact | RawArtifact if cls is RawArtifact else cls
        try:
            return _codec.loads(payload, record_type)
        except HistoricalDataError:
            raise
        except (TypeError, ValueError) as exc:
            raise HistoricalDataError(str(exc)) from exc

    def verify(self, data: bytes) -> None:
        if not isinstance(data, bytes) or len(data) != self.byte_size or digest(data) != self.sha256:
            raise HistoricalDataError("source bytes differ from the recorded artifact size or hash")


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopedRawArtifact(RawArtifact):
    """Artifact whose full native-series inventory is known."""

    source_series: tuple[SourceSeries, ...]
    schema_version: int = 2

    def __post_init__(self):
        RawArtifact.__post_init__(self)
        if type(self.schema_version) is not int or self.schema_version != 2:
            raise HistoricalDataError("unsupported scoped artifact schema")
        records = distinct_records(self.source_series, SourceSeries, key=lambda item: item.source_series_id)
        if not records or any(item.source != self.source for item in records):
            raise HistoricalDataError("artifact inventory requires native series from the exact source revision")
        object.__setattr__(self, "source_series", records)


@dataclass(frozen=True, slots=True)
class PermissionFinding:
    scope: str
    status: PermissionStatus
    policy: PermissionPolicy | None = None
    conditions: str = ""


@dataclass(frozen=True, slots=True)
class UsageAssessment:
    use: DataUse
    status: PermissionStatus
    findings: tuple[PermissionFinding, ...]

    @property
    def explicitly_permitted(self) -> bool:
        return self.status is PermissionStatus.PERMITTED


def permission_findings(use, scope, policies, *, require_evidence=True):
    if not isinstance(use, DataUse):
        raise HistoricalDataError("expected a requested data use")
    active = tuple(PermissionFinding(scope, item.status, policy, item.conditions)
                   for policy in policies if policy is not None for item in policy.rules if _applies_to_use(item, use))
    if require_evidence and not active:
        return (PermissionFinding(scope, PermissionStatus.UNKNOWN),)
    return active


def _applies_to_use(rule: UsagePermission, use: DataUse) -> bool:
    if rule.use is use:
        return True
    if rule.use is not DataUse.ACQUIRE_AND_STORE:
        return False
    # The original positive rule was enforced only for source bytes.
    return use is DataUse.RETAIN_RAW_BYTES or (
        use is DataUse.RETAIN_NORMALIZED_OBSERVATIONS and rule.status is not PermissionStatus.PERMITTED
    )


def assess_findings(use, findings) -> UsageAssessment:
    findings = tuple(findings)
    statuses = {item.status for item in findings}
    precedence = (PermissionStatus.PROHIBITED, PermissionStatus.CONDITIONAL, PermissionStatus.UNKNOWN,
                  PermissionStatus.PERMITTED)
    status = next((status for status in precedence if status in statuses), PermissionStatus.UNKNOWN)
    return UsageAssessment(use, status, findings)


def verify_artifact_source(artifact: RawArtifact, source: SourceDefinition) -> None:
    if not isinstance(source, SourceDefinition) or artifact.source != source.revision:
        raise HistoricalDataError("artifact must reference the exact registered source revision")
    if artifact.acquisition_method not in source.acquisition_methods:
        raise HistoricalDataError("artifact acquisition method is absent from its source definition")


def assess_raw_retention(artifact: RawArtifact, source: SourceDefinition) -> UsageAssessment:
    """Assess raw-byte retention across the declared native inventory."""
    verify_artifact_source(artifact, source)
    use = DataUse.RETAIN_RAW_BYTES
    if not isinstance(artifact, ScopedRawArtifact):
        declared = permission_findings(use, artifact.name, (source.permissions, artifact.permissions),
                                       require_evidence=False)
        missing = PermissionFinding(f"{artifact.name}/native-series inventory", PermissionStatus.UNKNOWN)
        return assess_findings(use, (*declared, missing))
    findings = []
    for link in artifact.source_series:
        scope = f"{source.revision.id}/{link.source_series_id}/{artifact.name}"
        findings.extend(permission_findings(use, scope, (source.permissions, link.permissions, artifact.permissions)))
    return assess_findings(use, findings)

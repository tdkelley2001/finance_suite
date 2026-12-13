"""Shared contracts for reviewed, on-demand historical acquisition."""

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext, Context
import json
import re
from typing import Protocol

from moneylab import _codec
from moneylab.domain.values import Revision

from ._records import HistoricalDataError, public_url
from .provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, RawArtifact, RawRetention, ScopedRawArtifact, SourceDefinition, SourceSeries,
    assess_findings, assess_raw_retention, permission_findings,
)
from .series import NormalizedSeries, Unit


class AcquisitionError(HistoricalDataError):
    """A safe diagnostic for a failed acquisition."""


class AcquisitionSkipped(AcquisitionError):
    """The collection is ineligible or lacks a required configuration."""


@dataclass(frozen=True, slots=True)
class RequestPlan:
    label: str
    locator: str
    url: str = field(repr=False)
    body: bytes | None = field(default=None, repr=False)
    retries: int = 2
    max_bytes: int | None = None

    def __post_init__(self):
        public_url(self.locator)
        if type(self.retries) is not int or not 0 <= self.retries <= 5:
            raise AcquisitionError("request retry budget must be between zero and five")
        if self.max_bytes is not None and (type(self.max_bytes) is not int or not 1 <= self.max_bytes <= 32 * 1024 * 1024):
            raise AcquisitionError("request response limit must be positive and at most 32 MiB")


class Transport(Protocol):
    def fetch(self, request: RequestPlan) -> bytes: ...


@dataclass(frozen=True, slots=True)
class ArtifactPayload:
    artifact: RawArtifact
    data: bytes | None = field(repr=False)

    def __post_init__(self):
        if not isinstance(self.artifact, RawArtifact) or (not isinstance(self.artifact, ScopedRawArtifact) and (
                self.artifact.retention is not RawRetention.REFERENCE_ONLY or self.data is not None)):
            raise AcquisitionError("mixed artifacts without a complete native inventory require reference-only capture")


@dataclass(frozen=True, slots=True)
class RecheckedWindow:
    series_id: str
    start_on: date
    through: date
    authoritative_removals: bool = False


@dataclass(frozen=True, slots=True)
class Candidate:
    sources: tuple[SourceDefinition, ...]
    series: tuple[NormalizedSeries, ...]
    artifacts: tuple[ArtifactPayload, ...]
    rechecked: tuple[RecheckedWindow, ...]
    source_units: tuple[tuple[str, Unit], ...] = ()


class Adapter(Protocol):
    collection_id: str
    revision: Revision

    def acquire(self, transport: Transport, *, acquired_at: str, as_of: date) -> Candidate: ...


def check_acquisition(source, native, *, normalize):
    """Check reviewed permissions before provider contact or file access."""
    uses = (DataUse.ACQUISITION, DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH) if normalize else (
        DataUse.ACQUISITION,
    )
    for link in native:
        if link.source != source.revision:
            raise AcquisitionError("request series must use the exact reviewed source revision")
        scope = f"{source.revision.id}/{link.source_series_id}"
        for use in uses:
            assessment = assess_findings(use, permission_findings(use, scope, (source.permissions, link.permissions)))
            if not assessment.explicitly_permitted:
                raise AcquisitionSkipped(f"{scope} requires explicit {use.value} permission ({assessment.status.value})")


def capture_artifact(
    data: bytes, source: SourceDefinition, native: tuple[SourceSeries, ...], *, name: str, format: ArtifactFormat,
    method: AcquisitionMethod, acquired_at: str, locator: str | None, vintage_on: date | None = None, notes: str = "",
) -> ArtifactPayload:
    check_acquisition(source, native, normalize=False)
    artifact = ScopedRawArtifact.from_bytes(
        data, source=source.revision, source_series=native, name=name, format=format, acquisition_method=method,
        retention=RawRetention.RETAINED, acquired_at=acquired_at, retrieval_url=locator, vintage_on=vintage_on, notes=notes,
    )
    if assess_raw_retention(artifact, source).explicitly_permitted:
        return ArtifactPayload(artifact, data)
    return ArtifactPayload(replace(artifact, retention=RawRetention.REFERENCE_ONLY), None)


def json_object(data: bytes, label: str, *, secret: str | None = None) -> dict:
    if secret and secret.encode("ascii") in data:
        raise AcquisitionError(f"{label} returned credential-bearing content")
    try:
        result = json.loads(data, object_pairs_hook=_codec._unique_object)
    except (ValueError, UnicodeError, RecursionError):
        raise AcquisitionError(f"{label} returned malformed JSON") from None
    if not isinstance(result, dict):
        raise AcquisitionError(f"{label} returned an unexpected JSON envelope")
    if secret and secret in json.dumps(result, ensure_ascii=False):
        raise AcquisitionError(f"{label} returned credential-bearing content")
    return result


def check_credential(value: str | None, label: str) -> str | None:
    if value is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise AcquisitionError(f"{label} must be a nonempty ASCII key without whitespace")
    return value


_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


def numeric_value(raw, *, percent=False) -> Decimal:
    if not isinstance(raw, str) or len(raw) > 64 or _NUMBER.fullmatch(raw) is None:
        raise AcquisitionError("provider returned an invalid decimal value")
    try:
        value = Decimal(raw)
        if percent:
            with localcontext(Context(prec=70)):
                value = value.scaleb(-2)
        return value
    except InvalidOperation:
        raise AcquisitionError("provider decimal value exceeds the supported range") from None


def iso_date(raw, label) -> date:
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise AcquisitionError(f"{label} must be an ISO calendar date")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise AcquisitionError(f"{label} must be an ISO calendar date") from None

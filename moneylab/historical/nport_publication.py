"""Bounded retrieval of the licensed ZipLime compilation of SEC N-PORT filings and returns."""

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from moneylab.domain.values import Revision

from ._records import utc_timestamp
from .acquisition import (
    AcquisitionError, AcquisitionSkipped, ArtifactPayload, Candidate, RecheckedWindow, RequestPlan,
    check_acquisition, json_object,
)
from .funds import BY_CLASS, BY_SERIES, COLLECTION, FUNDS, METHODOLOGY, SOURCE_REVISION
from .nport import normalize_fund, quarter_fields
from .provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, RawArtifact, RawRetention,
    SourceDefinition, SourceSeries, UsagePermission,
)
from .series import Unit
from .transport import HttpTransport


SLUG = "ZipLime/fund-holdings-nport"
HUB = f"https://huggingface.co/datasets/{SLUG}"
API = f"https://huggingface.co/api/datasets/{SLUG}/revision/"
REVIEWED_REVISION = "a6b31250ffd104ee10b2ec3b7795440bba3bf740"
_METHOD = AcquisitionMethod.PROGRAMMATIC_DOWNLOAD
_REVIEW = date(2026, 12, 12)
_REVIEWER = Revision("moneylab-fund-research-assessment", "1")
SOURCE = SourceDefinition(
    SOURCE_REVISION, "SEC EDGAR registrants, compiled by SEC DERA and ZipLime",
    "Public Form N-PORT monthly share-class returns via the ZipLime Parquet publication",
    (AcquisitionMethod.PUBLIC_API, _METHOD), official_url=HUB,
    documentation_url="https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets",
    methodology=METHODOLOGY,
    permissions=PermissionPolicy(
        Revision("ziplime-nport-access", "1"), (UsagePermission(DataUse.ACQUISITION, PermissionStatus.PERMITTED),),
        terms_url=HUB, license_reference="Apache-2.0 for the ZipLime compilation", reviewed_on=_REVIEW,
        reviewer=_REVIEWER, attribution="Fund filers via SEC EDGAR, DERA N-PORT and ZipLime on Hugging Face.",
    ),
    notes="Mixed filings and returns only. Record file references and hashes. Retention of normalized fields "
          "is limited to the reviewed share classes. No authorization inferred for underlying holdings or indexes.",
)
_CLASS_RIGHTS = PermissionPolicy(
    Revision("sec-public-class-returns", "1"),
    tuple(UsagePermission(use, PermissionStatus.PERMITTED) for use in
          (DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH)),
    terms_url="https://www.sec.gov/about/webmaster-frequently-asked-questions",
    license_reference="SEC public filing reuse guidance and Apache-2.0 compilation, private research assessment",
    reviewed_on=_REVIEW, reviewer=_REVIEWER, attribution="Credit the reporting fund, SEC EDGAR and DERA, and ZipLime.",
)
_MAX_PART = 2 * 1024 * 1024
_PART = r"data/(filings|returns)/kind=([0-9]{4}q[1-4])/part-00000\.parquet"
_FILE_URL = re.compile(re.escape(HUB) + r"/resolve/[0-9a-f]{40}/" + _PART)


class _PartitionRedirect(HTTPRedirectHandler):
    """One anonymous GET hop from a reviewed file locator. Never persist the signed CDN URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (req.get_method() != "GET" or not _FILE_URL.fullmatch(req.full_url) or code not in (302, 307)
                or target.scheme != "https" or target.netloc != "us.aws.cdn.hf.co"):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PublicationTransport(HttpTransport):
    def __init__(self):
        super().__init__(opener=build_opener(_PartitionRedirect()))

    def fetch(self, plan):
        if _FILE_URL.fullmatch(plan.url):
            self.pause(.55)
        return super().fetch(plan)


def _file_list(data, revision, as_of):
    doc = json_object(data, "N-PORT publication")
    if (doc.get("id") != SLUG or doc.get("sha") != revision or doc.get("gated") is not False
            or doc.get("private") is not False or not isinstance(doc.get("cardData"), dict)
            or doc["cardData"].get("license") != "apache-2.0"):
        raise AcquisitionSkipped("N-PORT publication identity, license or access scope requires review")
    vintage = date.fromisoformat(utc_timestamp(doc.get("lastModified"))[:10])
    if vintage > as_of or not isinstance(doc.get("siblings"), list):
        raise AcquisitionError("N-PORT revision has an invalid vintage or file list")
    files = {}
    for entry in doc["siblings"]:
        if not isinstance(entry, dict) or not isinstance(path := entry.get("rfilename"), str):
            raise AcquisitionError("invalid N-PORT publication inventory")
        if not path.startswith(("data/returns/", "data/filings/")) or path.endswith("/.DS_Store"):
            continue
        match = re.fullmatch(_PART, path)
        lfs = entry.get("lfs")
        if (not match or match.groups() in files or not isinstance(lfs, dict)
                or not isinstance(lfs.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", lfs["sha256"])
                or type(entry.get("size")) is not int or not 0 < entry["size"] <= _MAX_PART
                or entry["size"] != lfs.get("size")):
            raise AcquisitionError("unexpected N-PORT partition, digest or byte count")
        files[match.groups()] = (path, entry["size"], lfs["sha256"])
    quarters = sorted({q for _, q in files})
    if not quarters or not "2026q3" <= quarters[-1] <= "2027q3":
        raise AcquisitionError("unsupported N-PORT reporting regime or incomplete reviewed history")
    year, month = int(quarters[-1][:4]), 3 * int(quarters[-1][-1])
    expected = [f"{y}q{q}" for y in range(2019, year + 1) for q in range(1, 5)
                if "2019q4" <= f"{y}q{q}" <= quarters[-1]]
    if (vintage < date(year, month, monthrange(year, month)[1])
            or quarters != expected or len(files) != 2 * len(quarters)):
        raise AcquisitionError("need complete paired N-PORT quarters starting at 2019Q4")
    return vintage, quarters, files


def _read_fields(data, kind):
    """Read the flat reviewed schema only. Never expand the holdings or load provider code."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    columns = {
        "accession_number": pa.large_string(), "series_id": pa.large_string(), "filed_date": pa.date32(),
        "source_quarter": pa.large_string(),
    }
    if kind == "filings":
        columns.update(registrant_cik=pa.large_string(), series_name=pa.large_string(), form_type=pa.large_string(),
                       is_amendment=pa.bool_(), report_date=pa.date32())
    else:
        columns.update(class_id=pa.large_string(), month_end=pa.date32(), month_index=pa.int32(),
                       total_return_pct=pa.float64())
    try:
        if len(data) > _MAX_PART or not data.startswith(b"PAR1") or not data.endswith(b"PAR1"):
            raise AcquisitionError("N-PORT partition requires a bounded, unencrypted Parquet file")
        with pq.ParquetFile(pa.BufferReader(data), arrow_extensions_enabled=False, page_checksum_verification=True,
                            thrift_string_size_limit=1024 * 1024, thrift_container_size_limit=4096) as reader:
            meta = reader.metadata
            if (not 0 < meta.num_rows <= 200_000 or not 0 < meta.num_row_groups <= 32 or meta.num_columns > 32
                    or sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) > 64 * 1024 * 1024):
                raise AcquisitionError("N-PORT partition exceeds reviewed bounds")
            schema = reader.schema_arrow
            if (len(set(schema.names)) != len(schema.names)
                    or any(key not in schema.names or schema.field(key).type != dtype for key, dtype in columns.items())):
                raise AcquisitionError("unsupported N-PORT partition schema")
            table = reader.read(columns=list(columns), use_threads=False)
        key, ids = ("series_id", BY_SERIES) if kind == "filings" else ("class_id", BY_CLASS)
        selected = table.filter(pc.is_in(table[key], value_set=pa.array(list(ids), type=pa.large_string())))
        if selected.num_rows > 2000:
            raise AcquisitionError("unexpected N-PORT filing volume for reviewed classes")
        return selected.to_pylist()
    except AcquisitionError:
        raise
    except (pa.ArrowException, OSError, ValueError, OverflowError, TypeError):
        raise AcquisitionError("invalid N-PORT Parquet publication") from None


def _reference(source, data, name, url, acquired_at, vintage, *, metadata=False):
    # A reference-only artifact deliberately makes no claim about a complete native-series inventory.
    return RawArtifact.from_bytes(
        data, source=source.revision, name=name, format=ArtifactFormat.JSON if metadata else ArtifactFormat.OTHER,
        acquisition_method=AcquisitionMethod.PUBLIC_API if metadata else _METHOD,
        retention=RawRetention.REFERENCE_ONLY, acquired_at=acquired_at, vintage_on=vintage, retrieval_url=url,
        notes="Mixed publication. Public revision metadata." if metadata else
              "Mixed quarterly Parquet partition across funds. Only reviewed class fields retained in normalized form.",
    )


@dataclass(frozen=True, slots=True)
class NPortAdapter:
    publication: str = REVIEWED_REVISION
    source: SourceDefinition = SOURCE
    collection_id = COLLECTION
    revision = Revision("ziplime-sec-nport-parquet", "1")

    @property
    def sources(self):
        return (self.source,)

    def acquire(self, transport, *, acquired_at, as_of):
        native = {fund: SourceSeries(self.source.revision, fund.native_id, _CLASS_RIGHTS) for fund in FUNDS}
        check_acquisition(self.source, native.values(), normalize=True)
        if not re.fullmatch(r"[0-9a-f]{40}", self.publication):
            raise AcquisitionError("N-PORT acquisition requires an exact reviewed publication commit")
        locator = API + self.publication + "?blobs=true"
        metadata = transport.fetch(RequestPlan("N-PORT revision", locator, locator, max_bytes=512 * 1024))
        vintage, quarters, files = _file_list(metadata, self.publication, as_of)
        manifest = _reference(self.source, metadata, "revision.json", locator, acquired_at, vintage, metadata=True)
        records = {fund: defaultdict(list) for fund in FUNDS}
        artifacts = {fund: {manifest} for fund in FUNDS}
        for quarter in quarters:
            tables, pair = [], []
            for kind in ("filings", "returns"):
                path, size, checksum = files[kind, quarter]
                url = f"{HUB}/resolve/{self.publication}/{path}"
                label = f"{quarter}-{kind}.parquet"
                data = transport.fetch(RequestPlan(label, url, url, max_bytes=size))
                if len(data) != size or sha256(data).hexdigest() != checksum:
                    raise AcquisitionError(f"{label} differs from the pinned publication")
                pair.append(_reference(self.source, data, label, url, acquired_at, vintage))
                tables.append(_read_fields(data, kind))
            fields = quarter_fields(*tables, quarter, vintage, pair[0].name, pair[1].name)
            if not fields:
                raise AcquisitionError(f"no reviewed class evidence in {quarter}")
            for fund, end, evidence in fields:
                artifacts[fund].update(pair)
                records[fund][end].append(evidence)

        histories = tuple(normalize_fund(fund, native[fund], records[fund], artifacts[fund]) for fund in FUNDS)
        captures = {artifact.content_id: artifact for series in histories for artifact in series.artifacts}
        payloads = tuple(ArtifactPayload(captures[key], None) for key in sorted(captures))
        windows = tuple(RecheckedWindow(series.definition.revision.id, series.observations[0].period.start_on,
                                        series.observations[-1].period.start_on) for series in histories)
        return Candidate(self.sources, histories, payloads, windows, tuple((fund.key, Unit.PERCENT) for fund in FUNDS))

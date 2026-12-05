"""Reviewed registry for the first government acquisition collections."""

from datetime import date

from moneylab.domain.values import Revision

from .provenance import AcquisitionMethod, DataUse, PermissionPolicy, PermissionStatus, SourceDefinition, UsagePermission


REVIEWED_ON = date(2026, 12, 5)
BLS_TERMS = "https://www.bls.gov/developers/termsOfService.htm"
BLS_RIGHTS = "https://www.bls.gov/bls/linksite.htm"
BLS_METHOD = "https://www.bls.gov/opub/hom/cpi/"
TREASURY_ARCHIVE_PAGE = "https://home.treasury.gov/interest-rates-data-csv-archive/"
TREASURY_RIGHTS = "https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates"
TREASURY_METHOD = "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology"
FRED_TERMS = "https://fred.stlouisfed.org/legal/"
BOARD_H15 = "https://www.federalreserve.gov/releases/h15/"


def _research_permission(key, terms, license_reference, attribution):
    return PermissionPolicy(
        Revision(key, "1"),
        tuple(UsagePermission(use, PermissionStatus.PERMITTED) for use in (
            DataUse.ACQUISITION, DataUse.RETAIN_RAW_BYTES, DataUse.RETAIN_NORMALIZED_OBSERVATIONS,
            DataUse.INTERNAL_RESEARCH,
        )),
        terms_url=terms, license_reference=license_reference, reviewed_on=REVIEWED_ON,
        reviewer=Revision("moneylab-government-source-review", "1"), attribution=attribution,
    )


BLS_SOURCE = SourceDefinition(
    Revision("bls-cpi", "1"), "U.S. Bureau of Labor Statistics", "Consumer Price Index public API",
    (AcquisitionMethod.PUBLIC_API,),
    official_url="https://www.bls.gov/cpi/", documentation_url="https://www.bls.gov/developers/",
    methodology=Revision("bls-cpi-handbook-of-methods", "2026-12-05"),
    permissions=_research_permission("bls-cpi-public-data", BLS_TERMS, BLS_RIGHTS, "U.S. Bureau of Labor Statistics"),
    notes=f"Scope: BLS-produced CPI-U levels only. Methodology: {BLS_METHOD}",
)

TREASURY_SOURCE = SourceDefinition(
    Revision("us-treasury-par-yields", "1"), "U.S. Department of the Treasury", "Daily Treasury Par Yield Curve Rates",
    (AcquisitionMethod.PROGRAMMATIC_DOWNLOAD, AcquisitionMethod.LOCAL_FILE),
    official_url=TREASURY_ARCHIVE_PAGE, documentation_url=TREASURY_METHOD,
    methodology=Revision("treasury-official-par-yield-curve", "2026-12-05"),
    permissions=_research_permission("treasury-par-yields-open-data", TREASURY_RIGHTS,
                                     "CC0 1.0 as listed by the publisher on Data.gov", "U.S. Department of the Treasury"),
    notes="Publication method changed to monotone convex on 2021-12-06. Older official values retain their method.",
)

FRED_SERIES = (
    ("DGS3MO", "Treasury constant maturity, 3 months"),
    ("DGS1", "Treasury constant maturity, 1 year"),
    ("DGS2", "Treasury constant maturity, 2 years"),
    ("DGS5", "Treasury constant maturity, 5 years"),
    ("DGS10", "Treasury constant maturity, 10 years"),
    ("DGS30", "Treasury constant maturity, 30 years"),
    ("DFF", "Federal funds effective rate"),
)

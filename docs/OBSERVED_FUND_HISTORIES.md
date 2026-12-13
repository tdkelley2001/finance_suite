# Observed investment fund histories

M04D1B2C adds **ten reported ETF share classes**, including five candidates
for the two remaining core bond exposures. A return belongs to the named
class, with its realized costs, mandate and valuation convention. Existing
French, Board, Treasury and bill histories remain separate. This is
retrospective evidence for personal research. See the
[source-use register](HISTORICAL_SOURCE_USE.md#sec-form-n-port-via-ziplime).
The [monthly collection guide](HISTORICAL_RESEARCH_COLLECTIONS.md)
shows how these classes align with the exact longer histories.

## Source selection

The [SEC Form N-PORT datasets](https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets)
provide the public filing subset. [DERA table 5.7](https://www.sec.gov/files/nport_readme.pdf)
joins monthly class returns to the filing through its accession.
[EDGAR submissions](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
and [technical specifications](https://www.sec.gov/submit-filings/technical-specifications)
aid discovery and checking, but an index of filings alone lacks the observations.
Direct programmatic SEC archive, reference and submissions probes returned
HTTP 403 here. No credentials or borrowed contact details were used. A
future direct adapter needs declared identification, conservative
pacing within the SEC's [fair-access limit](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)
and separate schema review. No automated EDGAR traffic is needed for this adapter.

The selected free route is the [ZipLime publication at a fixed commit](https://huggingface.co/datasets/ZipLime/fund-holdings-nport/tree/a6b31250ffd104ee10b2ec3b7795440bba3bf740)
of DERA data on Hugging Face. Only filings and returns are retrieved.
One revision inventory and 56 small Parquet files cover all 28 published
quarters from 2019Q4 through 2026Q3. This avoids repeated hundreds-of-MB
SEC archives, holdings files and hundreds of individual filing requests.
The publisher converts fields to a flat schema, including binary64
percentages and derived month ends. The importer checks identity,
chronology, bytes and internal consistency. It cannot certify every filing
or recover the filer's original decimal spelling. See independent checks below.

Sponsor performance literature was useful for inception, objective and
annual NAV checks. [Vanguard terms](https://investor.vanguard.com/terms-conditions)
and [Fidelity terms](https://www.fidelity.com/terms-of-use) limit automated
retrieval. For iShares, State Street and [Schwab](https://www.schwab.com/legal/terms)
this review did not establish a longer, repeatably retrievable and
retainable series with the required monthly class NAV total-return
semantics. No screen scraping, price-only substitution or stitching of
annual data to monthly returns. The earliest acquired month is a filing
coverage limit. It generally differs from fund inception. Traditional
Rule 2a-7 money market funds fall outside this form's ordinary scope.

## Acquisition and evidence

Use the pinned dependencies in `requirements.txt`. PyArrow is imported
only for the Parquet reader. The example assumes a local store parent
`storage/historical-data` relative to the repository. Substitute actual
paths if using a different checkout.

```sh
python -m moneylab.historical refresh --root storage/historical-data/m04d1b2c --source nport --nport-revision a6b31250ffd104ee10b2ec3b7795440bba3bf740
python -m moneylab.historical current --root storage/historical-data/m04d1b2c --source nport
```

- `nport_publication.py` runs the shared permission checks before contact.
  Review a new **exact** Hub commit, license, calendar and class universe
  before changing the pin. No branch names or implicit latest. The
  [public API](https://huggingface.co/api/datasets/ZipLime/fund-holdings-nport/revision/a6b31250ffd104ee10b2ec3b7795440bba3bf740?blobs=true)
  must identify the requested ungated, public, Apache-2.0 revision. Require
  both files for every quarter, matching lengths and SHA-256 against the
  LFS inventory. Reject unexpected partitions, oversized files, unreviewed
  schema, invalid timestamps and incomplete selected fields.
- Anonymous, sequential GETs use the MoneyLab research user agent, 0.55 s
  pacing per partition, a 20 s timeout per attempt and at most two retries
  under the shared backoff and [rate-limit](https://huggingface.co/docs/hub/rate-limits)
  rules. Allow one HTTPS redirect from the exact Hub file pattern to
  `us.aws.cdn.hf.co`. Only the original public URL enters provenance.
  No signed URL, session, token or provider code enters the dataset.
- Limit the API to 512 KiB and each file to 2 MiB, 200,000 rows, 32
  column fields and row groups each, and 64 MiB declared uncompressed
  row-group bytes. Use bounded Thrift decoding, selected primitive fields,
  disabled Arrow extensions and available page checksums. Retain only
  the reviewed class fields. Each file is a mixed **reference-only**
  artifact. There is no claim of a complete native inventory or right
  to retain mixed bytes. The digests describe the files actually fetched,
  including the API response, never a supposed hash of an SEC ZIP.
- `nport.py` checks the accession join in both directions. The registered
  native key is `CIK/series/class/B.5.a`. A ticker is a display label.
  Unknown registrant, series, class relationship, alias, form, month,
  missing required slot, repeated slot, invalid number or inconsistent
  amendment flag stops publication. Another class cannot fill a gap.
  Registrant or class changes need explicit research and a new mapping.
- Public N-PORT-P windows in this sample end at fiscal quarter ends.
  The filing can arrive roughly 60 days later, so a quarter's first
  return can be about four months old. The SEC can post late last-business-day
  filings in the next quarter. The adapter accepts the reviewed calendar
  month-end convention and the ordinary final weekday rollover. Other
  boundary rules need review. The SEC [delayed the 2024 changes](https://www.sec.gov/newsroom/press-releases/2025-64)
  to November 2027 and May 2028. The [2026 proposal](https://www.sec.gov/files/ic-35962-fact-sheet.pdf)
  supplies no new parsing rule. The current adapter stops at 2027Q3 at
  the latest. Reassess sooner if publication changes.

## Measurement, identity and revisions

[Form N-PORT B.5.a](https://www.sec.gov/files/formn-port.pdf#page=9)
uses the performance approach of [Form N-1A Item 26(b)(1)](https://www.sec.gov/files/form-n-1a.pdf#page=63)
for these open-end funds. Treat the selected ETF class fields as
monthly nominal USD NAV total returns with distributions reinvested,
after fund operating expenses and before personal taxes. No second fee
deduction, current expense-ratio backfill, brokerage, advisory charge,
exchange bid/ask spread or premium/discount return is applied. SEC
[staff questions 6 and 7](https://www.sec.gov/rules-regulations/staff-guidance/investment-company-reporting-modernization-frequently-asked-questions)
allow omission of one-time loads and redemption charges and address
unavailable returns. These are net fund results, with no claim that all
possible individual costs are reflected.

The three B.5.a slots run **oldest to newest**. With report month M,
positions 1, 2 and 3 cover M−2, M−1 and M. Each must agree with the
publication's month-end field. Preserve reference month, report date,
filing date, accession, reported name, form, slot, reported percentage,
selected partition and all competing filings. A percentage's shortest
round-trip decimal is divided by 100 exactly. An explicit null is
unreported. An incomplete first month is unavailable. An absent month
remains absent. There is no replacement with zero.

For one class and month, group evidence by report end. A dated NPORT-P/A
supersedes filings for that same report. Consider the last amendment
date only, rejecting originals later than that date. All surviving
values, including ties and overlaps between different report ends, must
agree, including nulls. Choose the first corroborating filing by date
then accession. Retain every superseded field. Resolve neither conflicting
evidence nor ambiguous removals by averaging or ordering. The refresh
runner compares values, missingness, definitions, filing evidence,
vintages, lineage and rights. An accession-only change counts as metadata.
An equivalent check keeps the original release. A failed or skipped
attempt preserves the current selection.

| ETF | CIK | SEC series | SEC class | Legal series at end of sample | Sponsor |
| --- | --- | --- | --- | --- | --- |
| USIG | 0001100663 | S000013699 | C000037541 | iShares Broad USD Investment Grade Corporate Bond ETF | BlackRock |
| LQD | 0001100663 | S000004361 | C000012091 | iShares iBoxx $ Investment Grade Corporate Bond ETF | BlackRock |
| VCIT | 0001021882 | S000026863 | C000080855 | Vanguard Intermediate-Term Corporate Bond Index Fund | Vanguard |
| AGG | 0001100663 | S000004362 | C000012092 | iShares Core U.S. Aggregate Bond ETF | BlackRock |
| BND | 0000794105 | S000002564 | C000046844 | Vanguard Total Bond Market Index Fund | Vanguard |
| VGSH | 0001021882 | S000026859 | C000080843 | Vanguard Short-Term Treasury Index Fund | Vanguard |
| VGIT | 0001021882 | S000026860 | C000080846 | Vanguard Intermediate-Term Treasury Index Fund | Vanguard |
| VGLT | 0001021882 | S000026861 | C000080849 | Vanguard Long-Term Treasury Index Fund | Vanguard |
| BIL | 0001064642 | S000017326 | C000047963 | State Street(R) SPDR(R) Bloomberg 1-3 Month T-Bill ETF | State Street |
| SGOV | 0001100663 | S000068768 | C000219740 | iShares 0-3 Month Treasury Bond ETF | BlackRock |

Vanguard's selected class is **ETF Shares** in each named series.
The other ETFs use their fund name for the selected class. IDs take
precedence over presentation labels. See the EDGAR class links for
[USIG](https://www.sec.gov/Archives/edgar/data/1100663/000141036826039528/0001410368-26-039528-index.htm),
[BND](https://www.sec.gov/Archives/edgar/data/794105/000079410526000185/0000794105-26-000185-index.htm)
and [VGIT](https://www.sec.gov/Archives/edgar/data/1021882/000102188226000291/0001021882-26-000291-index.htm).
BIL's name moved from SPDR Bloomberg Barclays to SPDR Bloomberg and
then [State Street SPDR](https://www.sec.gov/Archives/edgar/data/1064642/000119312526383231/R2.htm)
in October 2025. All three observed labels have the same reviewed keys.
Case, spacing and the registered-trademark representation are normalized
only for name comparison.

## Actual release and coverage

The December 7, 2026 publication was retrieved in the run starting
`2026-12-13T02:33:47.904529Z` (December 12 Eastern). Collection
`sec-nport-observed-funds` has exact local release
`74543a68e799bc0bc57e4e1a9f6dd9e96c673f6c58c2e5f6ae87a3850b1e44d5`.
The normalized key is `nport-<lowercase series>-<lowercase class>`,
version 1. Every usable span below is **one continuous segment** and
therefore its own longest segment. The only extra row is SGOV's partial
2020-05 following [May 26 inception](https://www.ishares.com/us/products/314116/ishares-0-3-month-Treasury-bond-etf).
There are 807 usable months across the ten classes, one unavailable,
zero internal absences and 274 distinct accessions.

| ETF | Usable reference months inclusive | Usable | Explicit missing | Filings | Lag, days | Partitions¹ | Normalized series SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| USIG | 2019-09 to 2026-05 | 81 | 0 | 27 | 54–121 | 2020Q1 | `e2611887bc7d70d083cc78fcaf87f3888491097b96fe576420be72b23b3f15bb` |
| LQD | 2019-09 to 2026-05 | 81 | 0 | 27 | 54–120 | 2020Q1 | `75edecd08ef19b3aaca947a7edd8f33bb7c17292ac46ab8481369b2baa1a4709` |
| VCIT | 2019-09 to 2026-05 | 81 | 0 | 27 | 56–123 | 2020Q1 | `bb79f1cf882e3e3477257d07543f23cb4d6707c19ddaa86310248551c28b1d3f` |
| AGG | 2019-09 to 2026-05 | 81 | 0 | 27 | 54–121 | 2020Q1 | `718ed9edf62b80e16187c51288f222f2a5bb0612c609b98a30c2d4741050d07f` |
| BND | 2019-07 to 2026-06 | 84 | 0 | 29 | 56–156 | 2019Q4 | `41a53408dcfc77a707f944aa05b1e7719387fa69979ebfb6d12e0db207b2deb9` |
| VGSH | 2019-09 to 2026-05 | 81 | 0 | 27 | 56–123 | 2020Q1 | `1ecffb0eca7c54938c244a1ad40db7d8f5d44e2ff691bed50b97d68d89c61f87` |
| VGIT | 2019-09 to 2026-05 | 81 | 0 | 27 | 56–123 | 2020Q1 | `c19a78fa9691ac3243d93a2e97d96ef16c7ee7dc3c8f3ffc1911c0b4b4a605fd` |
| VGLT | 2019-09 to 2026-05 | 81 | 0 | 28 | 56–123 | 2020Q1 | `a040b78a103de9a40517e3e60f7f43da7bdbaabb323a9ca837359f353cff3524` |
| BIL | 2019-07 to 2026-06 | 84 | 0 | 28 | 54–122 | 2019Q4 | `5c8e793eab70f70de9e5c8289586ab27234fec2a084d7f58d56f5654f1e4f233` |
| SGOV | 2020-06 to 2026-05 | 72 | 1 | 27 | 53–430 | 2020Q3 | `fd0cdbdeaddc090af34aa9ebbfb64ff0e735e2c5e2e87b2a12f877b99fe0eca5` |

¹ The column gives the first quarterly **filing** partition. Each series
references both `YYYYqN-filings.parquet` and `YYYYqN-returns.parquet`
for every partition from that quarter through 2026Q3, plus `revision.json`
(artifact `a806d0fd50e628cbccf439c0cf76835ff8b9c38db399e80dbab98cbacd9cee59`).
The fixed URL suffix is `/resolve/<commit>/data/<filings|returns>/kind=YYYYqN/part-00000.parquet`
under the dataset URL. Inside the store,
`reports/a92fee6e8cea1caedc282f25e78f9a6af74d11aa0d29f622304d55c534a84dcb.json`
lists all 57 immutable artifact IDs. The offline report's
`funds.<ticker>.artifacts` maps every filename to its exact ID.
`artifacts/<ID>.json` gives retrieval URL, timestamp, vintage, byte
count and actual SHA-256. This chain distinguishes the file hash from
the artifact record's own content ID.

BND's July–September 2019 and SGOV's March–August 2025 returns each had
an original and an amendment (three amended reports in all). VGLT had
two original filings covering March–May 2020. All twelve pairs agreed.
Lag measures days from the usable return month end to the **selected**
filing. It can include a much later amendment. The release has no
point-in-time availability guarantee.

### Independent checks

Nine fields matched the original SEC filings by class, month and value.
Checks covered [VGIT](https://www.sec.gov/Archives/edgar/data/1021882/000175272423169003/xslFormNPORT-P_X01/primary_doc.xml)
and [SGOV](https://www.sec.gov/Archives/edgar/data/1100663/000175272423165655/xslFormNPORT-P_X01/primary_doc.xml)
for March–May 2023 and [BIL](https://www.sec.gov/Archives/edgar/data/1064642/000175272420111614/xslFormNPORT-P_X01/primary_doc.xml)
for January–March 2020. Direct filing checks were selective.

Compounding each complete 2021–2025 calendar year independently from
the stored decimal fields and comparing to the September 2026
[AGG](https://www.ishares.com/us/literature/fact-sheet/agg-ishares-core-u-s-aggregate-bond-etf-fund-fact-sheet-en-us.pdf),
[LQD](https://www.ishares.com/us/literature/fact-sheet/lqd-ishares-iboxx-investment-grade-corporate-bond-etf-fund-fact-sheet-en-us.pdf),
[USIG](https://www.ishares.com/us/literature/fact-sheet/usig-ishares-broad-usd-investment-grade-corporate-bond-etf-fund-fact-sheet-en-us.pdf)
and [SGOV](https://www.ishares.com/us/literature/fact-sheet/sgov-ishares-0-3-month-treasury-bond-etf-fund-fact-sheet-en-us.pdf)
fact sheets gave a mean absolute NAV difference of 0.85 bp and a maximum
of 2.001 bp rounded up, consistent with publication precision. Against
market returns the mean absolute difference was 7.08 bp. Reversing slots
1 and 3 as a diagnostic gives 269.34 bp against NAV over these same
20 comparisons. This cross-year check helps detect timing errors that a
full quarter total would miss.

## Exposure candidates

The existing taxonomy stays fixed. All five candidates below report USD
investment-grade bond fund performance net of fund expenses. Duration
and average maturity in years are **September 30, 2026 snapshots** from
the linked fact sheets, after the return sample. Index rules, sampling,
downgrades and cash can change actual exposures.

| Exposure | Candidate | Duration / maturity | Economic use and limitations |
| --- | --- | --- | --- |
| `us-corporate-investment-grade` | [USIG](https://www.sec.gov/Archives/edgar/data/1100663/000119312526287940/d126758d497k.htm) | 6.06 / 9.69 | Broad candidate. ICE BofA US Corporate includes USD debt of US and non-US issuers and eligible private placements. Sector mix and issuance weights matter. |
| `us-corporate-investment-grade` | [LQD](https://www.sec.gov/Archives/edgar/data/1100663/000119312526287952/d128812d497k.htm) | 7.51 / 12.62 | iBoxx USD Liquid IG. Large liquid issues, issuer cap, at least three years remaining and 3.5 on addition. Useful longer-duration and liquidity sensitivity. |
| `us-corporate-investment-grade` | [VCIT](https://fund-docs.vanguard.com/F3146.pdf) | 5.9 / 7.7 | Bloomberg US 5–10 Year Corporate. USD fixed-rate taxable IG, including foreign issuers. Useful intermediate alternative that omits short and long tails. |
| `us-bond-aggregate` | [AGG](https://www.sec.gov/Archives/edgar/data/1100663/000119312526287958/d128878d497k.htm) | 5.71 / 8.21 | Bloomberg US Aggregate. Broad taxable USD IG with government, credit, mortgage and other securitized exposure. Prepayment and spread risks differ from a Treasury grid. |
| `us-bond-aggregate` | [BND](https://fund-docs.vanguard.com/F0928.pdf) | 5.7 / 8.3 | Bloomberg US Aggregate Float Adjusted. Same broad fixed-rate sectors, different investable supply and weights. Slightly longer observed sample. |

USIG's [2018 mandate change](https://www.sec.gov/Archives/edgar/data/1100663/000119312518181990/d588651d497.htm)
predates this sample. Both USIG and [SGOV](https://www.sec.gov/Archives/edgar/data/1100663/000119312526287938/d126195d497k.htm)
describe ICE standard pricing through February 2021, a 4 pm variant in
March 2021–November 2023 and the then 4 pm standard thereafter. SGOV's
index changed treatment of reinvestment income on interim cash on
October 31, 2025. Keep realized class results through those changes.
Earlier [LQD](https://www.sec.gov/Archives/edgar/data/1100663/000119312519185468/d720403d497k.htm),
[AGG](https://www.sec.gov/Archives/edgar/data/1100663/000119312520221049/d923469d497k.htm),
[Vanguard bond index](https://www.sec.gov/Archives/edgar/data/1021882/000168386320015345/scottsdale-20201222.htm)
and [BND](https://www.sec.gov/Archives/edgar/data/794105/000168386320005831/f4232d1.htm)
disclosures support the same broad mandates as the later filings
([Vanguard](https://www.sec.gov/Archives/edgar/data/1021882/000119312525325145/f43537d1.htm),
[BND](https://www.sec.gov/Archives/edgar/data/794105/000079410526000124/f44834d1.htm)).
These checks sample the mandate history. They do not establish constant
security selection, benchmark rules or fees.

The [Vanguard active investment-grade fund](https://workplace.vanguard.com/assets/corp/fund_communications/pdf_publish/us-products/fact-sheet/F0071.pdf)
(VFICX/VFIDX) permits broader credit and government exposure. A second
class of the BND series such as VBTLX would largely duplicate holdings
with its own costs. Neither was substituted or spliced. On 81 matched
months, annualized tracking error was 1.951% for USIG versus LQD, 1.059%
for USIG versus VCIT and 0.213% for AGG versus BND. The selection is a
research choice. The longer accepted histories remain available.

[VGSH](https://fund-docs.vanguard.com/F3142.pdf),
[VGIT](https://fund-docs.vanguard.com/F3143.pdf) and
[VGLT](https://fund-docs.vanguard.com/F3144.pdf) target nominal Treasury
maturities 1–3, 3–10 and over ten years respectively
(`us-treasury-short`, `us-treasury-intermediate`, `us-treasury-long`).
The short and intermediate funds' move from broader government
benchmarks to Treasuries in December 2017 precedes this sample.
[BIL's early](https://www.sec.gov/Archives/edgar/data/1064642/000119312520101181/d864454d497k.htm)
and [later](https://www.sec.gov/Archives/edgar/data/1064642/000119312526438594/d107194d497k.htm)
benchmarks use USD Treasury bills with at least one and under three
months remaining. SGOV tracks ICE 0–3 Month US Treasury Securities.
Both are market-valued alternatives for `cash` with fund costs,
rollover and rate exposure. Neither represents a deposit or a
registered money market fund.

## Offline comparisons

The following single command uses the original exact local stores.
A new acquisition can have a different ID even at the same publication
commit. Use a private copy of the preserved stores for exact reproduction.

```sh
python -m moneylab.historical.fund_research --funds storage/historical-data/m04d1b2c 74543a68e799bc0bc57e4e1a9f6dd9e96c673f6c58c2e5f6ae87a3850b1e44d5 --bonds storage/historical-data/m04d1b2b1 a53c136ea77cbb5242b887286652970790342c9b01645c0b104a370a34260013 --bills storage/historical-data/m04d1b2b3 65d5574fc3a352ef0f614eb1b92d550dc57112374767d89ae1807caad67e4974 --french storage/historical-data/m04d1b2a 9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65 --report storage/historical-data/m04d1b2c/fund-comparison.json
```

The report verifies releases, permissions, retained lineage and filing
fields, all 32 coupon-bond and zero-coupon strategies including portfolio
constituents, six bill strategies and the US monthly RF field. Its four
release IDs above include the [Treasury portfolio](TREASURY_RETURN_RECONSTRUCTION.md)
release with evidence
`d9a5950b0a317c2b5bd1f58b5d532af30ea3c9fd6e3109de5348b467639c9d2d`
over Board source
`8aea9a5701a64c3b294c0e92e97de48470969a58c60ccf41cb1f0c415b83f284`
and the [bill strategies](TREASURY_BILL_RECONSTRUCTION.md)
with evidence
`fb4c0fe89f790977789e8a4acfa859657b298bf041ac4af451289a89856ea778`
over quotation source
`cfa2c8a924751518c077afb43c73e219e1216a5f7d35689fcb096f59236e16fe`.
The [French RF series](INVESTMENT_HISTORIES.md) is a published USD
one-month holding return with unspecified cost treatment and a June
2024 source break.

Match complete nominal USD calendar months by reference date. Treasury
pairs have September 2019–May 2026, BIL pairs July 2019–June 2026 and
SGOV pairs June 2020–May 2026, each without an internal gap. Of 82
common Treasury month-end cutoffs, 26 use earlier available closing
curves, up to three days early. The fund NAV calendar and intraday
marks may differ. Calendar-period comparisons are appropriate for
retrospective monthly behavior, with no assertion of synchronized trades.
Bills use midnight-to-midnight calendar accrual and contractual carrying
values. No daily revaluation to market is implied.

Values within each pair are **fund / reference**. Geometric annualization
uses the product of the monthly growth factors raised to 12/N, less
one. Means are arithmetic. Annual volatility uses the monthly sample
standard deviation times √12. Correlation is Pearson on monthly levels
of return. Drawdown measures the worst monthly wealth decline relative
to its prior peak including initial wealth of one, restarting at gaps.
Moments use common usable months only. Missing periods have no weight.

| Pair | N | Geom. %/yr | Mean %/mo | Vol. %/yr | Drawdown % | Correlation |
| --- | --- | --- | --- | --- | --- | --- |
| VGSH/1–3 | 81 | 1.877 / 1.988 | 0.156 / 0.166 | 1.857 / 1.833 | -5.311 / -5.248 | 0.99796 |
| VGIT/3–10 | 81 | 0.732 / 0.557 | 0.071 / 0.059 | 4.949 / 5.470 | -15.008 / -16.980 | 0.99428 |
| VGIT/3–7 | 81 | 0.732 / 1.007 | 0.071 / 0.091 | 4.949 / 4.390 | -15.008 / -13.596 | 0.99598 |
| VGLT/long grid | 81 | -4.199 / -3.063 | -0.282 / -0.202 | 13.484 / 11.745 | -45.406 / -40.047 | 0.99337 |
| BIL/accrual-13w | 84 | 2.647 / 2.838 | 0.218 / 0.234 | 0.613 / 0.607 | -0.140 / 0.000 | 0.98116 |
| BIL/accrual-26w | 84 | 2.647 / 2.876 | 0.218 / 0.237 | 0.613 / 0.594 | -0.140 / 0.000 | 0.96683 |
| BIL/accrual-4w | 84 | 2.647 / 2.772 | 0.218 / 0.228 | 0.613 / 0.610 | -0.140 / 0.000 | 0.98719 |
| BIL/held-13w | 84 | 2.647 / 2.753 | 0.218 / 0.227 | 0.613 / 0.603 | -0.140 / -0.009 | 0.99044 |
| BIL/held-26w | 84 | 2.647 / 2.838 | 0.218 / 0.234 | 0.613 / 0.586 | -0.140 / 0.000 | 0.97683 |
| BIL/held-4w | 84 | 2.647 / 2.756 | 0.218 / 0.227 | 0.613 / 0.608 | -0.140 / 0.000 | 0.99345 |
| BIL/RF | 84 | 2.647 / 2.701 | 0.218 / 0.223 | 0.613 / 0.603 | -0.140 / 0.000 | 0.99366 |
| SGOV/accrual-13w | 72 | 2.939 / 3.058 | 0.242 / 0.251 | 0.636 / 0.625 | -0.010 / 0.000 | 0.99046 |
| SGOV/accrual-26w | 72 | 2.939 / 3.103 | 0.242 / 0.255 | 0.636 / 0.609 | -0.010 / 0.000 | 0.97760 |
| SGOV/accrual-4w | 72 | 2.939 / 2.978 | 0.242 / 0.245 | 0.636 / 0.631 | -0.010 / 0.000 | 0.99403 |
| SGOV/held-13w | 72 | 2.939 / 2.939 | 0.242 / 0.242 | 0.636 / 0.628 | -0.010 / -0.001 | 0.99303 |
| SGOV/held-26w | 72 | 2.939 / 2.978 | 0.242 / 0.245 | 0.636 / 0.623 | -0.010 / 0.000 | 0.98497 |
| SGOV/held-4w | 72 | 2.939 / 2.948 | 0.242 / 0.243 | 0.636 / 0.632 | -0.010 / 0.000 | 0.99568 |
| SGOV/RF | 72 | 2.939 / 2.882 | 0.242 / 0.237 | 0.636 / 0.629 | -0.010 / 0.000 | 0.99406 |

All differences below are **fund minus reference**, in basis points.
Mean signed, mean absolute and root mean squared differences use N
months. Tracking difference (TD) subtracts the geometric annualized
returns. Tracking error (TE) annualizes the sample standard deviation of
monthly differences by √12. The local report includes the five largest
absolute differences per pair with both legs. An independent NumPy
calculation on the decimal JSON values using products, sample moments,
running peaks and return differences reproduced 825 figures across
these 18 pairs to within 8 × 10⁻¹⁶ in fractional units.

| Pair | Mean | MAE | RMS | TD /yr | TE /yr | Largest monthly deltas (month and bp) |
| --- | --- | --- | --- | --- | --- | --- |
| VGSH/1–3 | -0.91 | 2.79 | 3.57 | -11.16 | 12.04 | 2023-03 +9.79, 2023-05 -9.02, 2022-06 -8.14 |
| VGIT/3–10 | +1.23 | 17.29 | 21.90 | +17.51 | 76.23 | 2021-02 +60.39, 2023-09 +51.06, 2022-09 +50.22 |
| VGIT/3–7 | -2.06 | 15.25 | 20.13 | -27.56 | 69.81 | 2023-11 +55.16, 2022-07 +47.47, 2021-03 -43.28 |
| VGLT/long grid | -8.00 | 49.36 | 65.42 | -113.59 | 226.34 | 2023-11 +244.86, 2023-10 -189.23, 2023-01 +173.02 |
| BIL/accrual-13w | -1.55 | 2.46 | 3.74 | -19.10 | 11.85 | 2020-03 +15.46, 2022-10 -13.81, 2022-07 -11.83 |
| BIL/accrual-26w | -1.86 | 3.08 | 4.86 | -22.90 | 15.65 | 2022-10 -18.19, 2022-07 -16.74, 2020-03 +15.44 |
| BIL/accrual-4w | -1.02 | 1.95 | 2.99 | -12.53 | 9.79 | 2020-03 +14.73, 2022-10 -9.32, 2023-05 -8.54 |
| BIL/held-13w | -0.86 | 1.90 | 2.58 | -10.64 | 8.47 | 2022-10 -9.62, 2020-03 +7.29, 2023-01 -6.78 |
| BIL/held-26w | -1.55 | 2.64 | 4.09 | -19.14 | 13.17 | 2020-05 -14.58, 2020-04 -14.14, 2022-07 -13.55 |
| BIL/held-4w | -0.89 | 1.66 | 2.20 | -10.91 | 7.01 | 2020-03 +9.95, 2022-10 -5.55, 2022-07 -5.25 |
| BIL/RF | -0.44 | 1.51 | 2.03 | -5.42 | 6.91 | 2020-03 +6.00, 2023-03 +5.00, 2022-10 -5.00 |
| SGOV/accrual-13w | -0.96 | 1.88 | 2.69 | -11.89 | 8.77 | 2022-10 -9.81, 2022-07 -8.83, 2022-06 -6.38 |
| SGOV/accrual-26w | -1.33 | 2.64 | 4.07 | -16.41 | 13.43 | 2022-10 -14.19, 2022-07 -13.74, 2022-06 -11.52 |
| SGOV/accrual-4w | -0.32 | 1.45 | 2.01 | -3.94 | 6.93 | 2023-03 +5.44, 2022-07 -5.41, 2022-10 -5.32 |
| SGOV/held-13w | -0.01 | 1.50 | 2.15 | -0.07 | 7.50 | 2022-12 +6.43, 2023-06 +6.15, 2022-10 -5.62 |
| SGOV/held-26w | -0.32 | 1.96 | 3.16 | -3.95 | 10.98 | 2022-07 -10.55, 2022-12 +10.38, 2022-11 +10.11 |
| SGOV/held-4w | -0.08 | 1.26 | 1.69 | -0.98 | 5.90 | 2023-03 +5.92, 2023-04 +5.11, 2022-12 +3.55 |
| SGOV/RF | +0.46 | 1.33 | 2.04 | +5.65 | 6.92 | 2023-03 +7.00, 2023-05 +6.00, 2023-06 +6.00 |

### Interpreting the discrepancies

Selected signed differences in basis points illustrate the effect of
the maturity grid and valuation convention.

| Month | VGSH / 1–3 | VGIT / 3–10 | VGIT / 3–7 | VGLT / long | BIL / held 4w | SGOV / held 4w |
| --- | --- | --- | --- | --- | --- | --- |
| 2020-03 | -1.96 | -13.15 | +28.11 | +22.28 | +9.95 | Pre-launch |
| 2022-09 | +2.86 | +50.22 | -23.31 | -67.59 | +1.74 | +2.74 |
| 2023-11 | -2.04 | -9.69 | +55.16 | +244.86 | -0.28 | -0.28 |
| 2024-12 | +4.38 | +40.32 | -12.92 | -83.34 | +0.28 | +0.16 |
| 2025-09 | -3.84 | -16.14 | +2.90 | +71.23 | -2.42 | -2.15 |
| 2026-03 | -5.28 | +3.91 | -22.46 | -80.49 | -2.39 | -1.78 |

Opening equal-market-value par grids of 1–3, 3–10, 3–7 and
10/15/20/25/30 years have common-sample mean opening durations of
1.95, 5.92, 4.68 and 14.36 years. The September 2026 Vanguard fact
sheets show respective fund duration / effective maturity of 1.8 / 2.0
(VGSH), 4.8 / 5.6 (VGIT) and 13.2 / 21.7 (VGLT). The snapshots,
duration measures and dates differ from the fitted-curve averages.
In particular the long grid includes a ten-year point and refreshes
to par monthly. The fund tracks outstanding issues above ten years.
Index weights, seasoned coupons, convexity, sampled holdings, liquidity,
securities lending, idle cash, settlement, turnover, fund expenses and
valuation or fitted-curve errors can all contribute. Attribution to a
single cause would require historical holdings and synchronized marks.

- Falling yields in March 2020 lifted all four grids and Treasury funds.
  VGIT's gain lay between the two intermediate grids. In September
  2022 tightening reversed the order, with VGIT losing less than the
  3–10 grid and more than the 3–7 grid.
- November 2023's rally produced the largest VGLT gap, +245 bp. VGLT
  also fell further in the September 2022 selloff. Its observed
  volatility exceeded the long grid's despite both moving together.
- In December 2024, one- and five-year continuous zero yields moved
  −11.52 and +32.41 bp. Both short series gained, while intermediate
  and long series fell. VGIT remained between its two comparators.
  In September 2025 and March 2026 the observed short fund moved in the
  same direction as the short grid with modest negative differences.
- BIL could gain on falling rates in March 2020 while the held bill
  earned locked income. Longer locked terms also responded slowly in
  2022. Both bill ETFs trailed the four-week carrying strategy by about
  two bp in each recent month shown. A smoother reported carrying value
  can hide economic price sensitivity. It supplies no evidence of lower
  market risk. No correlation cutoff, fee estimate or adjustment was
  used to force agreement.

## Measured cost and handoff

The local refresh took 83.25 s for 40,089,963 response bytes, including
76,022 bytes of revision metadata. No bulk bytes were retained.
The first store used 863,433 bytes for ten normalized JSON files,
36,770 for artifact records, 3,102 for the release, 1,192 for the
source, 23,725 for the report and 245 for the selection. One offline
comparison including full reconstruction verification took 57.75 s,
writing a 157,754-byte inspection report. These are single-machine
observations. The 18 pairs share the same loaded datasets. Reuse the
exact retained releases for analysis. Reconsider the publication pin,
class registry and source terms on refresh. No projection, legacy
application, pricing, policy, stochastic or previously accepted return
calculation changes.

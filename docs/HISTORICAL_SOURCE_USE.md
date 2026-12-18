# Historical source-use readiness register

MoneyLab's current use is private personal financial research with a zero
data budget. This register records the evidence for each reviewed dataset,
the limits of the assessment, and work needed before broader use. A
reasonable research-use assessment can draw on a publisher's terms,
applicable licenses, public-domain status, and the way the publisher
documents and distributes the dataset. A license grant is a separate
piece of evidence. Public availability alone establishes neither.

Acquisition, raw retention, normalized and derived retention, and
internal research are evaluated independently. The adapter checks its
acquisition route and the store checks the actual native series,
artifacts, release, and their dependencies. The scope of a research
assessment carries through transformations and exact historical
releases. See [Historical data foundations](HISTORICAL_DATA.md) for the
permission model and [Historical acquisition](HISTORICAL_ACQUISITION.md)
for retrieval and release procedures.

## Government sources

### Bureau of Labor Statistics CPI-U

- **Scope and review.** The December 5, 2026 source policy covers the
  agency-produced all-items U.S. city average CPI-U series `CUUR0000SA0`
  and `CUSR0000SA0`, including their derived period changes. The policy
  and API evidence were rechecked December 11, 2026. [BLS CPI methodology](https://www.bls.gov/opub/hom/cpi/)
  · [BLS copyright information](https://www.bls.gov/bls/linksite.htm)
- **Current use.** The publisher's public-domain policy and API terms
  support acquisition through the official API within documented
  limits, retention of the selected native responses and normalized
  data, and private research. The observations are eligible source
  evidence for personal simulation and calibration of inflation after
  reviewing timing, vintage and transformation choices. BLS identifies
  exceptions for third-party materials and restricts use of its mark.
  Cite BLS and the API retrieval date. Clearly identify MoneyLab
  transformations and explain that BLS cannot vouch for the data or
  analyses after retrieval. [BLS API terms](https://www.bls.gov/developers/termsOfService.htm)
  · [API limits](https://www.bls.gov/developers/api_faqs.htm)

### U.S. Treasury Daily Treasury Par Yield Curve Rates

- **Scope and review.** The December 5, 2026 source policy covers the
  Treasury-published par yield archive and annual CSVs, including the
  retained maturity inventory and the selected 3-month, 1-, 2-, 5-, 10-
  and 30-year nominal rates. The Office of Debt Management catalog
  lists CC0 1.0 for the daily yield curve. The publisher constructs the
  curve using closing bid yield composites from quotations obtained by
  the Federal Reserve Bank of New York. The assessment covers the
  Treasury publication. [Treasury dataset catalog](https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates)
  · [Treasury CSV archive](https://home.treasury.gov/interest-rates-data-csv-archive/)
  · [Curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)
- **Current use.** The published CSV acquisition, raw and normalized
  retention, and private research are eligible. Cite the U.S. Department
  of the Treasury and retain the retrieval and publication provenance.
  Personal research may use these as yield observations in future
  simulations or calibration. Investment return use first requires a
  separately reviewed construction methodology.

### U.S. Treasury Daily Treasury Bill Rates

- **Scope and review.** Reviewed December 11, 2026. The Treasury
  archive and annual CSV endpoints publish secondary-market bill
  quotations sourced from the New York Fed. The Treasury catalog
  identifies the data as public and lists CC0 1.0.
  [Treasury archive](https://home.treasury.gov/interest-rates-data-csv-archive/)
  · [Government catalog](https://catalog.data.gov/dataset/daily-treasury-bill-rates-data)
- **Current use.** Direct programmatic retrieval, raw and normalized
  local retention and personal research are permitted for the reviewed
  quotation files. Retain Treasury and New York Fed attribution.
  Reconstructed strategies preserve these source restrictions, and
  comparison with French RF inherits the French benchmark's separate
  use evidence. Before wider release, review the intended use and all
  evidence underlying derived outputs or calibrated values.
  [Bill reconstruction and comparison](TREASURY_BILL_RECONSTRUCTION.md)

### Federal Reserve Board and FRED

- **Scope and review.** Rechecked December 11, 2026. FRED hosts the
  Board of Governors' H.15 series `DGS3MO`, `DGS1`, `DGS2`, `DGS5`,
  `DGS10`, `DGS30` and `DFF`. Treasury is the original publisher of
  the comparable par yield observations, and the New York Fed
  publishes the effective federal funds reference rate. The Board's
  own copyright notice describes its website information as public
  domain unless marked otherwise, with Board attribution requested
  and separate treatment for third-party materials. [Board H.15](https://www.federalreserve.gov/releases/h15/current/)
  · [New York Fed reference rate](https://www.newyorkfed.org/markets/reference-rates/effr)
  · [Board copyright notice](https://www.federalreserve.gov/disclaimer.htm)
- **Current use.** The FRED adapter is available for explicitly
  authorized native series. FRED's API terms restrict access in
  connection with software development and the storage, caching, and
  archiving of FRED content. Personal access and an API key do not
  resolve these restrictions for an immutable local store. Acquisition,
  raw and normalized retention, and simulation or calibration through
  FRED are blocked for this workflow under the standard terms. An
  applicable exception must cover the selected native series and
  intended uses. For an eligible route, attribute FRED as the retrieval
  service, the original publisher, and any notices the terms require.
  The direct Board H.15 route is a candidate for separate review, with
  no acquired Board or FRED release in this assessment. [FRED terms](https://fred.stlouisfed.org/legal/)
  · [FRED configuration](HISTORICAL_ACQUISITION.md#fred-configuration)

### Federal Reserve Board staff fitted nominal yield curves

- **Scope and review.** Reviewed December 11, 2026. The original Board
  website provides a staff research estimate with six parameters and
  fitted nominal rates. The Board's copyright statement places its
  unmarked website information in the public domain and asks users to
  credit the Board. The model page identifies the CSV as Board staff
  research subject to revision or delay. [Board nominal curves](https://www.federalreserve.gov/data/nominal-yield-curve.htm)
  · [Board copyright notice](https://www.federalreserve.gov/disclaimer.htm)
- **Current use.** The direct Board route supports attributed on-demand
  acquisition and local retention of this source CSV and its normalized
  estimates for private research. Curve-based valuation can use the
  resulting evidence under the documented maturity rules. The paper
  identifies CRSP and a New York Fed quote database as upstream inputs.
  The assessment covers the Board estimates and does not authorize access
  to the underlying quotes. [GSW paper, section 4](https://www.federalreserve.gov/pubs/feds/2006/200628/)
  · [Fixed-income methodology](FIXED_INCOME_PRICING.md)
- **Reconstructed Treasury research.** The rolling return collection
  retains exact Board source, native-series and artifact restrictions.
  Its separate benchmark comparison uses the existing Damodaran
  personal-research assessment. Review the exact derived lineage,
  proposed distribution or public simulation, attribution and any
  additional upstream rights before broader deployment.
  [Treasury reconstruction](TREASURY_RETURN_RECONSTRUCTION.md)

## Investment sources

### Kenneth French Data Library

- **Scope and review.** Reviewed December 11, 2026. The collection uses
  the publisher's downloadable U.S. Three Factors, Developed ex-U.S.
  Three Factors, Emerging Markets Five Factors, and the value-weighted
  monthly table of the six U.S. size and book-to-market portfolios.
  Identify archive inventories and the selected frequencies separately.
  [Kenneth French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)
  · [U.S. factors](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_factors.html)
  · [Developed factors and ex-U.S. construction](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_3developed.html)
  · [Emerging Markets factors](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_5emerging.html)
  · [Six U.S. portfolios](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/six_portfolios.html)
- **Current use.** The publisher's research catalog, explicit direct
  downloads and detailed methods, read with the Dartmouth website
  copyright terms, support a bounded personal research assessment
  for on-demand retrieval and local retention of the published
  archives, normalized observations, and the corresponding derived
  market returns. This assessment covers the curated research
  publications and excludes upstream vendor feeds. Credit Eugene F.
  Fama and Kenneth R. French and retain the archive and its notices
  locally. Private simulation and calibration are research candidates
  within the assessed scope. Review the exact intended methodology and
  uses before publishing or distributing any resulting outputs.
  Dartmouth's website policy restricts redistribution and commercial
  use without written permission. [Dartmouth copyright policy](https://www.dartmouth.edu/copyright/)
- **Upstream evidence.** U.S. research uses CRSP and Compustat. The
  U.S. risk-free input uses Ibbotson through May 2024 and the ICE BofA
  U.S. 1-Month Treasury Bill Index from June 2024. The developed
  ex-U.S. publication identifies Bloomberg. The emerging-market
  construction identifies International Finance Corporation and
  Bloomberg for 1989–94 and Bloomberg from 1995. These are upstream
  dependencies to recheck if scope changes. [Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)
  · [U.S. factor inputs](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_factors.html)
  · [Emerging Markets inputs](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/f-f_5emerging.html)

### Aswath Damodaran annual U.S. investment histories

- **Scope and review.** Reviewed December 11, 2026. Damodaran's NYU
  Stern site publishes the U.S. annual stocks, bonds and bills
  workbook `histretSP.xlsx` and a separately maintained historical
  table. The table credits multiple data services and describes
  the T-bill column as an average quotation during the year. The
  workbook identifies upstream observations from FRED, Moody's,
  S&P, Shiller, the LBMA, and the Kenneth French Data Library. The
  selected histories are U.S. large-cap stocks including dividends,
  the small-cap bottom decile from the French library, the annual
  average of the quoted 3-month Treasury bill rate, and the author's
  10-year Treasury bond return. The Baa corporate bond history is
  deferred because downstream Moody's rights remain unresolved.
  [Publisher workbook](https://pages.stern.nyu.edu/~adamodar/pc/datasets/histretSP.xlsx)
  · [Published annual table](https://pages.stern.nyu.edu/adamodar/New_Home_Page/datafile/histretSP.html)
  · [French size portfolio construction](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/det_port_form_sz.html)
  · [Moody's source notice](https://fred.stlouisfed.org/series/BAA#notes)
- **Current use.** Damodaran's guide explicitly allows use of the site's
  data or spreadsheets for regular work or research, asks for credit,
  and bars resale of site data. That supports attributed on-demand
  retrieval and local normalized retention for the reviewed, published
  annual compilation. The workbook bundles third-party data and
  receives reference-only artifact retention. Normalized retention
  follows the assessment for each selected column. Credit Aswath
  Damodaran, credit Fama and French for the size portfolio, and
  preserve the workbook's relevant notes. Private calibration or
  simulation should preserve annual frequency and distinguish
  returns from reported rate proxies. Public or paid use requires
  separate review.
  [Damodaran's rules on using data and spreadsheets](https://pages.stern.nyu.edu/adamodar/New_Home_Page/guide.html#rules)

### SEC Form N-PORT via ZipLime

The December 12, 2026 assessment covers the ten share classes and
identified fields in [observed fund histories](OBSERVED_FUND_HISTORIES.md).
[SEC public filing reuse guidance](https://www.sec.gov/about/webmaster-frequently-asked-questions)
and the [pinned compilation's](https://huggingface.co/datasets/ZipLime/fund-holdings-nport/tree/a6b31250ffd104ee10b2ec3b7795440bba3bf740)
[Apache-2.0 license](https://www.apache.org/licenses/LICENSE-2.0)
support free programmatic retrieval, local retention of the reviewed
monthly class fields and filing evidence, and private development and
descriptive research. The filer supplied the performance information.
This assessment does not presume federal ownership of all incorporated
material. Attribute the reporting funds, SEC EDGAR, DERA and ZipLime.
Observe [Hub limits](https://huggingface.co/docs/hub/rate-limits).

Mixed publication files have no reviewed complete native inventory.
Keep reference records only. Do not retain the bulk bytes, extend this
assessment to holdings, third-party index levels or other classes, or
infer a right to republish sponsor material. Sponsor literature informs
checks and classification only. Future calibration requires a separate
assessment of the intended inputs, retained parameters and downstream
use. Public-use fields remain unknown. Recheck terms and scope before
changing publication, access route, coverage or purpose.

### Robert J. Shiller's extended U.S. equity evidence

- **Scope and review.** Reviewed December 11, 2026. Shiller's research
  site explicitly offers the updated `ie_data.xls` legacy Excel
  workbook associated with *Irrational Exuberance*. The publisher
  describes monthly series beginning January 1871. The site offers
  a reasonable basis for attributed, bounded personal inspection.
  The documentation does not resolve automated acquisition and
  local retention for all inputs bundled in the workbook. S&P supplies
  some underlying series, and its own published index terms restrict
  historical databases and derived data. Applicability of those
  terms to Shiller's updated compilation, by column and intended use,
  remains unverified. MoneyLab deferred workbook acquisition
  and normalization, which also require separate validation of the
  legacy layout, date encoding and vintage. Cite Robert J. Shiller,
  the publication, and identified upstream providers for any eligible
  use. [Shiller's workbook and methodology](https://shillerdata.com/)
  · [Yale publication page](https://www.econ.yale.edu/~shiller/data.htm)
  · [S&P Global terms, section 4.2](https://www.spglobal.com/en/terms-of-use)
- **Measurement and future research.** The series spans historical
  market definitions. Shiller documents stock prices as monthly
  averages of daily closing prices and reports dividends and earnings
  interpolated linearly from S&P four-quarter totals since 1926.
  Earlier dividend and earnings inputs are Cowles and Associates
  annual figures. The pre-1913 CPI series splices Warren and Pearson's
  price index to BLS CPI-U at January 1913. The author also documents
  a version of CAPE that reinvests dividends and scales earnings.
  Bunn and Shiller's quarterly methodology uses end-of-quarter
  prices and payments accruing during the quarter. That reconstruction
  is a separate candidate with different required inputs. If the
  workbook scope proves eligible, first validate the vintage
  and workbook date labels. Preserve monthly average price timing,
  the CPI splice, and dividend interpolation as source conventions.
  Any future return reconstruction should independently validate
  valuation boundaries and reinvestment, account for the use of
  interpolated and annualized dividends, and compare compatible
  overlapping returns with the exact French release. Revisions to
  a later workbook require comparison to its exact predecessor.
  [Shiller methods and data](https://shillerdata.com/)
  · [Bunn and Shiller, total return construction, §2.2](https://cowles.yale.edu/sites/default/files/2022-08/d1950.pdf#page=6)
  · [Princeton University Press historical index description](https://assets.press.princeton.edu/chapters/s7922.pdf#page=2)

## Public and commercial readiness

The existing policies for retained sources cover the reviewed research
scope. Before enabling a broader use, evaluate the selected datasets,
the outputs' exact lineage, and the applicable delivery route. The
following items remain open for deployment assessment.

| Source | Public computation or simulation | Commercial use | Public derived outputs, research distribution or calibrated parameters | Raw display or redistribution | Action before broader use |
| --- | --- | --- | --- | --- | --- |
| BLS CPI-U | Unassessed in runtime policy | Public-domain source evidence | Unassessed for the proposed output | Public-domain source evidence for native observations | Verify retrieval-date citation, BLS statement and branding requirements, derived labeling, and absence of third-party material. |
| Treasury daily par yields | Unassessed in runtime policy | CC0 1.0 evidence for the cataloged dataset | Unassessed for the proposed output | CC0 1.0 evidence for the cataloged dataset | Confirm exact dataset and any additional dependencies, identify the publisher, and assess reconstructed results separately. |
| Treasury daily bill quotations | Unassessed in runtime policy | CC0 1.0 evidence for the cataloged dataset | Review output and benchmark lineage | CC0 1.0 evidence for published quotations | Attribute Treasury and the New York Fed. Review additional benchmark or fund rights before wider use. |
| Board H.15 direct | Unassessed for an acquisition route | Public-domain evidence for unmarked Board content | Unassessed | Unassessed for the selected artifact and any third-party material | Review the direct source, native series and artifact inventory. Keep Board and retrieval attribution. |
| Board staff fitted nominal curves | Unassessed for deployment | Board public-domain evidence for the published estimates | Review exact pricing and reconstruction lineage before planned distribution | Board public-domain evidence for the unmarked estimates | Credit the Board and paper, distinguish staff estimates from official releases, and review new inputs and intended outputs separately. |
| FRED H.15 route | Blocked for the current retained-store workflow under standard API terms | Unresolved for a specifically authorized route and series | Unresolved, with storage, development and third-party restrictions under standard terms | Restricted under standard API terms | Verify an exception for the exact route, series, uses and attribution, or use an eligible original publisher route. |
| French research archives | Unresolved | Dartmouth website policy restricts commercial use | Unresolved, including distributed research data or calibrated parameters | Display unresolved. Redistribution restricted by Dartmouth website policy. | Review the exact distribution format and Dartmouth and applicable upstream rights. Retain Fama and French attribution. |
| Damodaran annual workbook | Unresolved | Site terms bar resale. Other commercial applications are unresolved. | Unresolved, including upstream coverage of derived distribution | Redistribution scope unresolved. Resale prohibited. | Verify original providers for selected columns, proposed disclosures and outputs, and attribution. |
| Shiller historical workbook | Unresolved | Unresolved | Unresolved, including downstream rights for S&P-dependent series | Unresolved | Verify series-specific rights, workbook coverage and upstream notices before acquisition or broader use. |
| SEC N-PORT via ZipLime | Unassessed for production or public simulation | Unresolved for the complete input chain | Unresolved for derived display and distributed parameters | Mixed files reference-only. No dataset distribution reviewed. | Check filer and third-party rights, fund and index names, attribution, Apache license and notices, changes and intended output. |

Keep exact release, series, artifact, and methodology references for
research outcomes and calibrated parameters. Assess those references
before releasing either data or results publicly. Keep restricted
external datasets in the operator-controlled local store.
The [initial collections](HISTORICAL_RESEARCH_COLLECTIONS.md) inherit
all applicable restrictions. Each member must independently qualify
for internal research and normalized retention. A reference-only
manifest conveys no independent right to publish its results.

For [historical replay](HISTORICAL_REPLAY.md), retain the pinned private
collection and the execution reference together. This work applies the
existing internal-research assessment to synthetic financial profiles.
The observed class proxy, fund comparisons and historical path outcomes
keep their underlying use limitations. No new source grants, public
production authorization or calibrated model rights are assumed.

## Private empirical calibration review, December 18, 2026

This separate assessment covers the seven exact releases listed in
`moneylab/calibration/evidence.py`. It supports computing monthly
statistics, retrospective diagnostics, retaining private estimates and
fixed parameter alternatives, and generating private research simulations
with synthetic financial profiles. Preserve all release notices, retrieval
dates, attribution, parent restrictions and the assessment revision with
the analysis. This is a project use assessment, without an individual
license grant. Reassess any new vintage or purpose.

* BLS monthly CPI-U changes use the agency-created observations under
  the [BLS copyright policy](https://www.bls.gov/bls/linksite.htm)
  and [API terms](https://www.bls.gov/developers/termsOfService.htm).
  The retained release was retrieved December 5, 2026. BLS.gov cannot vouch
  for the data or analyses derived from these data after the data have been
  retrieved from BLS.gov.
* The reviewed Treasury grids and bill strategies transform the
  [Board staff estimates](https://www.federalreserve.gov/data/nominal-yield-curve.htm)
  and [Treasury bill quotations](https://catalog.data.gov/dataset/daily-treasury-bill-rates-data)
  above. The [Board notice](https://www.federalreserve.gov/disclaimer.htm)
  and the Treasury CC0 catalog support this private use of the published
  measurements. No underlying quote feeds or benchmark comparison data enter the fit.
* For Fama and French the [research library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)
  publishes the factor series and methods for quantitative research.
  Private statistical inference on the reviewed market totals and published
  RF stays within that research purpose. Respect the [Dartmouth restrictions](https://www.dartmouth.edu/copyright/)
  on redistribution and commercial use. Keep all observations, diagnostics,
  assumptions and generated results local. No direct vendor series are covered.
* For the reviewed fund classes, the [SEC reuse guidance](https://www.sec.gov/about/webmaster-frequently-asked-questions)
  covers public filings. The [ZipLime compilation](https://huggingface.co/datasets/ZipLime/fund-holdings-nport/tree/main)
  lists [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0). Together
  with the pinned evidence above this supports fitting and privately retaining
  parameters from filed numerical class returns. Preserve embedded costs.
  Exclude sponsor material, holdings, index data and mixed archives.

The deployment register above continues to apply. Raw retention decisions
remain artifact-specific. Parameter distribution, public simulations,
commercial deployment and derived display lack clearance under this review.
Keep the results private even when transformed.

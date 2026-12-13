# Historical research collections

All nine core economic roles have eligible personal-research histories.
The joint sample has **79 complete months in two segments**, with 14
possible five-year starts and no ten-year start. A separately labeled
five-role sample extends to 1961. The data interface stops at aligned
historical observations, descriptive diagnostics and window counts.

## What defines a collection

`moneylab.historical.research_catalog` maps existing versioned series
to the [investment taxonomy](INVESTMENT_DOMAIN.md) and a separate
inflation role. A named recipe proposes a set of series. `bind` turns
it into a frozen `CollectionDefinition` by reading specific immutable
release manifests. Each member carries its exact release and series
revisions and SHA-256 IDs, exposure or inflation role, measurement,
adjustments, economic timing, construction and normalization. A missing
role, release or mapping fails explicitly. A recipe name alone is
insufficient to reproduce a sample.

`research_collections.resolve_all` verifies the selected records, source
registry, artifact files and parents through [HistoricalStore](HISTORICAL_DATA.md).
It verifies the original Board or quotation release, exact reconstruction
evidence, constituent identities and output history through the existing
reconstruction loaders. It also checks the filed class evidence and
rederives the CPI and French market changes from the same selected
publication. The one added store operation, `load_manifest`, checks a
release's canonical membership without decoding unrelated observations.
Reading membership never authorizes analysis on its own.

The resolved manifest adds per-series meaning, limitations, exact source
release, permissions, nominal ranges, missing spans, individual usable
segments and common segments. Inputs, definitions and resolution use
canonical JSON. Members are ordered by normalized series ID. The identity
excludes local paths, discovery order, reporting time, transient aligned
values and floating-point statistics. A different release, even if
numerically identical, or a different exposure selection changes the
identity. `publish` resolves the full batch before storing the manifests
with the historical store's no-clobber writer. `reopen` checks the
manifest hash and canonical encoding and resolves the exact dependencies
again. A new current pointer has no effect. Missing or corrupted evidence
stops loading. Keep old stores alongside new vintages.

## Initial economic selections

Dates in tables are inclusive. Each series is version 1. See the
[government releases](HISTORICAL_ACQUISITION.md), [published research
returns](INVESTMENT_HISTORIES.md), [Treasury grids](TREASURY_RETURN_RECONSTRUCTION.md),
[bill returns](TREASURY_BILL_RECONSTRUCTION.md) and [observed ETF
classes](OBSERVED_FUND_HISTORIES.md) for full source, cost and vintage
details.

| Economic role | Selected `core` history | Individual usable months | Measurement, costs and important alternatives |
| --- | --- | --- | --- |
| Inflation, outside the investment taxonomy | BLS CPI-U `bls-cpi-inflation-unadjusted` | 1913-02 to 2025-09 and 2025-12 to 2026-10 (1,363) | Derived change in consecutive reference levels. No investment fee. Seasonally adjusted alternative starts 1947-02 with the same gap. |
| `us-equity-broad` | `french-us-market-total-return` | 1926-07 to 2026-10 (1,204) | Published market excess plus US RF. USD, distributions included, cost unknown. CRSP vintage and reinvestment conventions matter. |
| `developed-international-equity` | `french-developed-ex-us-market-total-return` | 1990-07 to 2026-10 (436) | Published developed ex-US premium plus that dataset's RF. USD, cost unknown. Market coverage and FX exposure differ from a domestic fund. |
| `emerging-market-equity` | `french-emerging-market-total-return` | 1989-07 to 2026-10 (448) | Published EM premium plus that dataset's RF. USD, cost unknown. Country and security coverage can change. |
| `cash` | `french-us-risk-free-return` | 1926-07 to 2026-10 (1,204) | Published monthly holding return, cost unknown. Source changes June 2024. Alternatives include six gross bill strategies, net BIL and SGOV. |
| `us-treasury-short` | `treasury-portfolio-short` | 1961-07 to 2026-11 (785) | Gross fitted-curve reconstruction, equal opening market value at 1–3 years. Net VGSH provides a market-valued alternative. |
| `us-treasury-intermediate` | `treasury-portfolio-intermediate` | 1971-09 to 2026-11 (663) | Gross fitted-curve reconstruction at 3–10 years. The 3–7 year grid begins 1961-07 and changes duration. Net VGIT is an alternative. |
| `us-corporate-investment-grade` | USIG `nport-s000013699-c000037541` | 2019-09 to 2026-05 (81) | Observed net fund, broad USD IG including non-US issuers. LQD screens for liquidity and maturity. VCIT restricts maturities to 5–10 years. Both alternatives cover the same 81 months. |
| `us-bond-aggregate` | AGG `nport-s000004362-c000012092` | 2019-09 to 2026-05 (81) | Observed net fund including government, credit and securitized debt. BND uses a float-adjusted benchmark and covers 2019-07 to 2026-06 (84). |

- **core** requires one inflation change and exactly one history per
  core investment exposure. **observed** replaces RF and both Treasury
  grids with BIL, VGSH and VGIT. It keeps USIG, AGG, all three equity
  histories and inflation. The five ETF series are net of embedded
  operating expenses. The four remaining inputs keep their own semantics.
- **long** explicitly omits international equities, EM, corporate and
  aggregate bonds. It includes inflation, US equities, RF, short and the
  extended intermediate grid. Do not interpret an omitted holding as a
  zero return or an invitation to substitute another asset.
- **treasury-grids** compares four equal-opening-market-value portfolios.
  **treasury-short**, **treasury-intermediate** and **treasury-long**
  compare the corresponding grids, filed funds and individual gross par
  and zero-coupon rolls. For unambiguous comparisons individual tenors
  belong to 1, 2, 3 years, 4 through 10 years, or 15, 20, 25, 30 years,
  respectively. The grids keep their actual overlapping constituents,
  including 3 and 10. Long uses the extended `us-treasury-long` exposure.
- **cash-history** includes published RF and all six gross 4-, 13- and
  26-week quotation-linked accrual and held-to-maturity strategies.
  **cash** also includes BIL and SGOV. These intentionally mix market
  NAV, benchmark and carrying-value observations. Lower volatility of
  accrued book values cannot establish lower economic risk.
- Only explicitly comparative definitions can contain repeated exposures.
  The nine recipes use 50 distinct series. The other four of 54 reviewed
  choices are adjusted inflation, LQD, VCIT and BND. No new allocation
  policy or default simulation selection follows from these recipes.

## Compatibility, missing data and rights

Revision 1 aligns **nominal USD monthly fractions by reference month**.
Reporting periods are half-open from the first of a month through the
start of the next. The existing series contract verifies actual period
boundaries. Selection also checks declared frequency, unit, currency,
measurement, distribution convention, nominal basis, seasonality, costs,
timing and method against the reviewed mapping. Price-only histories,
excess or factor returns, annual or daily inputs, rate quotations and CPI
levels cannot stand in for monthly total returns. The only cash benchmark
exception is the published US RF holding return. No currency translation,
deflation, artificial monthly subdivision or historical fee estimate.

Alignment is retrospective. CPI changes use consecutive reference
periods, academic data use published monthly returns, Treasury grids use
eligible fitted curves at month end, and bill income follows calendar
intervals with state carried over month boundaries. ETF returns use
reported NAV periods, with potentially much later filings or amendments.
These dates do not guarantee common trading timestamps or knowledge at
the time. Keep gross, embedded-net and unknown costs distinct. Apply no
second operating charge to a fund result. Unknown academic costs do not
establish a gross basis.

The nominal window intersects observed spans, including unavailable
endpoints. `common_coverage` then intersects only usable periods. Explicit
missing reasons, absent ranges and reconstruction issues stay separately
identifiable in each history. No padding, interpolation, substitution,
splicing or cross-gap state. For example, the October 2025 CPI level gap
prevents both October and November changes. The opening level also has no
preceding month. Intermediate and long grids have 122 and 293 unsupported
opening months respectively. January 2002 lacks complete bill state.
SGOV's partial May 2020 remains unavailable. No recipe fills these gaps.

All selected series require explicit normalized retention and internal
research eligibility, including source, native, contributing artifact,
release and transitive input policies. Reconstructed release loaders
also require the upstream release restrictions to match. The manifest
records the conservative status for each use and member. Consult
`LoadedDataset.assess_usage` for the specific findings and the
[source-use register](HISTORICAL_SOURCE_USE.md) for conditions. Public
computation and display are unresolved across the nine panels. French
raw redistribution is conditional and mixed N-PORT files are reference
only. Neither the observation-free manifest nor any output confers
broader distribution, calibration or commercial rights.

## Measured coverage and horizons

The last six columns count overlapping monthly starts. Each segment of
length L contributes max(0, L − 12 × years + 1). Never add the lengths
before applying that calculation.

| Collection | Series | Nominal overlap | Complete segments (months) | Total | Longest | 1y | 3y | 5y | 10y | 20y | 30y |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `core` | 9 | 2019-09 to 2026-05 | 2019-09 to 2025-09 (73), 2025-12 to 2026-05 (6) | 79 | 73 | 62 | 38 | 14 | 0 | 0 | 0 |
| `long` | 5 | 1961-07 to 2026-10 | 1961-07 to 2025-09 (771), 2025-12 to 2026-10 (11) | 782 | 771 | 760 | 736 | 712 | 652 | 532 | 412 |
| `observed` | 9 | 2019-09 to 2026-05 | 2019-09 to 2025-09 (73), 2025-12 to 2026-05 (6) | 79 | 73 | 62 | 38 | 14 | 0 | 0 | 0 |
| `treasury-grids` | 4 | 1961-07 to 2026-11 | 1985-12 to 2026-11 (492) | 492 | 492 | 481 | 457 | 433 | 373 | 253 | 133 |
| `treasury-short` | 8 | 2019-09 to 2026-05 | 2019-09 to 2026-05 (81) | 81 | 81 | 70 | 46 | 22 | 0 | 0 | 0 |
| `treasury-intermediate` | 17 | 2019-09 to 2026-05 | 2019-09 to 2026-05 (81) | 81 | 81 | 70 | 46 | 22 | 0 | 0 | 0 |
| `treasury-long` | 10 | 2019-09 to 2026-05 | 2019-09 to 2026-05 (81) | 81 | 81 | 70 | 46 | 22 | 0 | 0 | 0 |
| `cash-history` | 7 | 2002-01 to 2026-10 | 2002-02 to 2026-10 (297) | 297 | 297 | 286 | 262 | 238 | 178 | 58 | 0 |
| `cash` | 9 | 2020-05 to 2026-05 | 2020-06 to 2026-05 (72) | 72 | 72 | 61 | 37 | 13 | 0 | 0 | 0 |

### Complete-case diagnostics

All nine core columns use the same 79 months. For investments, geometric
annualization takes the product of complete monthly growth factors to
the power 12/N, less one. Annualized volatility is monthly sample
standard deviation times √12. Correlations use monthly Pearson estimates
on the same rows. Missing or constant samples give no correlation.
Monthly drawdowns restart at one in each block. The pooled annualization
describes the observed return distribution across blocks. It is not a
realized continuous investment path.

| Core member | Geometric %/year | Volatility %/year | Worst block drawdown % | Correlation with US equity |
| --- | --- | --- | --- | --- |
| CPI-U change | — | 1.28 | — | −0.136 |
| US equity | 16.74 | 17.65 | −24.83 | 1.000 |
| Developed ex-US | 11.17 | 16.82 | −27.84 | 0.844 |
| Emerging | 12.01 | 18.04 | −31.36 | 0.730 |
| US RF | 2.67 | 0.62 | 0.00 | 0.031 |
| Short Treasury | 1.92 | 1.85 | −5.25 | 0.155 |
| Intermediate Treasury | 0.35 | 5.53 | −16.98 | 0.268 |
| USIG | 1.52 | 7.81 | −20.04 | 0.689 |
| AGG | 0.62 | 5.80 | −17.18 | 0.511 |

Core mean monthly inflation was 0.342%. Over the same 79 months the
observed BIL, VGSH and VGIT geometric annualizations were 2.62%, 1.80%
and 0.55%. The long sample's monthly inflation averaged 0.312% and its
US equity geometric annualization was 10.66%. Different common periods
help explain why the results differ. These values describe this vintage
only. They are unsuitable as default future assumptions.

## Exact local evidence

The library has 198 series across 12 releases. The catalog uses seven
releases directly and the fitted-curve and quotation releases through
reconstruction evidence. Daily par yields, annual Damodaran data and
French size/value portfolios remain separate research material.

| Local directory | Release | Series | SHA-256 |
| --- | --- | --- | --- |
| `m04d1b1` | `bls-cpi` | 4 | `59bbada41f0b3b05c9ee4a36e1070bea73be5d41b11113b1018def96964da110` |
| `m04d1b1` | `us-treasury-par-yields` | 6 | `fe9dacff5e100e21bc54eb28c294b1c8778de2a58c5b6c78e26fa902eee093fe` |
| `m04d1b2a` | `french-developed-ex-us` | 5 | `831f029fc731630c090c9eea0205286cc850cb0aa695f764b78c47da6423009f` |
| `m04d1b2a` | `damodaran-us-annual` | 4 | `c224406ab7f4489ce7ecfdfacb1be26d0e7035b6ef87e26dec857e01f94c81cc` |
| `m04d1b2a` | `french-us` | 5 | `9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65` |
| `m04d1b2a` | `french-emerging` | 7 | `61ced0fd99828a718ac96e85fd7d5d0393f464bc7bb3d1774712b388002227c7` |
| `m04d1b2a` | `french-us-size-value` | 6 | `8e0d70ccd9d0cafbe156e4e145081db60b8bd2f66702ffd5a514a999355fb75b` |
| `m04d1b2b1` | `fed-nominal-yield-curve` | 99 | `8aea9a5701a64c3b294c0e92e97de48470969a58c60ccf41cb1f0c415b83f284` |
| `m04d1b2b1` | `reconstructed-treasury-monthly` | 32 | `a53c136ea77cbb5242b887286652970790342c9b01645c0b104a370a34260013` |
| `m04d1b2b3` | `reconstructed-treasury-bill-monthly` | 6 | `65d5574fc3a352ef0f614eb1b92d550dc57112374767d89ae1807caad67e4974` |
| `m04d1b2b3` | `us-treasury-bill-quotes` | 14 | `cfa2c8a924751518c077afb43c73e219e1216a5f7d35689fcb096f59236e16fe` |
| `m04d1b2c` | `sec-nport-observed-funds` | 10 | `74543a68e799bc0bc57e4e1a9f6dd9e96c673f6c58c2e5f6ae87a3850b1e44d5` |

The reconstruction evidence IDs are the version fields on the exact
Treasury and bill output releases. All series hashes and artifact links
remain available through those releases. The new collection manifests
add no underlying economic series.

| Collection | Resolved SHA-256 |
| --- | --- |
| `core` | `b245b40b758be24a7965c2c148859f3725adda0f88de8c9d7d69723b33201498` |
| `long` | `c8706c1608e6b8a0aae21e4c83ace0b515538846fd0c5c1627e768911b7620c2` |
| `observed` | `db4cd4ee3bf8c33a187a8f62fb388dd9f3be586def8d685c032286b06f7a2a70` |
| `treasury-grids` | `3e8d10baeafa69c850ad06d6dd794315bfd6c8d999388286e7d693d72df68ec1` |
| `treasury-short` | `c589557fee0f44ca14ef07746673e46bbd4e409be72b28199a249fdb388cc2d1` |
| `treasury-intermediate` | `bc66815d6d4e8be4451e56d0a8d08752fa8773a94ab04a8dc8d0285edb1bdaf6` |
| `treasury-long` | `8697d473a3516f10d084102753659886ec4092ce947a0064852f817b87455d80` |
| `cash-history` | `0a21614b7452890f95e8cd7b3a202911ade28f511b929adf0429b66f8e144b92` |
| `cash` | `d8b04bed55d97e21c772fbad62e906cf76ff09a79c902f62138dbeac2af9f417` |

## Offline operation

From the repository root, the following PowerShell example assumes
private storage below `storage/historical-data`. Paths may be changed
or consolidated, keeping each exact release and its own dependencies
together. A Git checkout alone contains none of these local observations.
The CLI consumes no credentials, current pointers or network responses.

```powershell
$stores = @("--store", "storage/historical-data/m04d1b1", "--store", "storage/historical-data/m04d1b2a",
            "--store", "storage/historical-data/m04d1b2b1", "--store", "storage/historical-data/m04d1b2b3",
            "--store", "storage/historical-data/m04d1b2c")
$manifests = "storage/historical-data/m04d1b3"
python -m moneylab.historical.research --list @stores
python -m moneylab.historical.research --collection core --json @stores
python -m moneylab.historical.research --all --publish --collection-store $manifests @stores
python -m moneylab.historical.research --load b245b40b758be24a7965c2c148859f3725adda0f88de8c9d7d69723b33201498 --collection-store $manifests --json @stores
```

`--list` without stores lists recipes, mappings and initial release IDs.
With stores it also lists local manifest membership. `--collection` and
`--load` are repeatable. The JSON report includes nominal ranges,
per-member maximum histories and gaps, restrictions, aligned sample
counts, windows, statistics and the full correlation matrix in labeled
column order. Keep the report private.

For an explicit alternative, use the same source stores and choose the
mapping and release IDs in Python. This example does no publication.

```python
from pathlib import Path
from moneylab.historical.funds import BY_TICKER
from moneylab.historical.research_catalog import PINS, RECIPES, Recipe
from moneylab.historical.research_collections import bind, resolve_all
from moneylab.historical.storage import HistoricalStore

root = Path("storage/historical-data")
stores = [HistoricalStore(root / key) for key in ("m04d1b1", "m04d1b2a", "m04d1b2b1", "m04d1b2c")]
base = RECIPES["core"]
keys = tuple(BY_TICKER["BND"].key if k == BY_TICKER["AGG"].key else k for k in base.keys)
alternative = Recipe(base.universe, "Float-adjusted aggregate sensitivity.", keys)
definition = bind(stores, "core-bnd", recipe=alternative, pins=dict(PINS))
panel, = resolve_all(stores, [definition])
print(panel.manifest.content_id, panel.columns)
for block in panel.blocks:
    print(block[0].month, block[-1].month, len(block))
```

For a refreshed vintage, pass a copy of the pin map with the reviewed
release SHA changed and a new definition version. Preserve prior
manifests. A changed source schema or economic convention requires
review of the mapping and its version before use.

## Verification and handoff

A local batch on Python 3.12 verified and published nine manifests
(172,577 bytes combined) and generated diagnostics in 55.38 s. Reopening
all by hash with socket access blocked took 55.25 s and reproduced the
same report byte for byte. A further batch during regression peaked at
426.25 MiB working set. Each batch shares exact release verification and
keeps only selected series and summaries after processing each release.
A separate integer-month and NumPy calculation on normalized JSON
reproduced all segments, all 54 window counts and 1,092 numerical
diagnostics within 1.2 × 10⁻¹⁵ in fractional units.

- **M04D2** can request one exact manifest and a window wholly inside
  one block. `Panel.columns` names the ordered series. Each
  `MonthlyRow` carries a reference month and a tuple of original Decimal
  fractions. Choose a start-date convention, mapping to [economic
  series](ECONOMIC_PATHS.md), investor cost treatment, CPI timing,
  valuation boundary policy and publication-lag treatment before
  execution. The two nine-role panels and the reduced panel are inputs
  for separate research questions. Comparative panels contain overlapping
  exposures and require an explicit selection before investment use.
- **M04D3** can identify individual spans and compatible simultaneous
  windows through these same manifests. A later calibration must state
  its sample and transformation choices and preserve the exact inputs,
  construction, permissions and output lineage. The descriptive matrix
  has no repair or implied [stochastic parameter](STOCHASTIC_ECONOMICS.md)
  interpretation. This milestone creates no economic paths, simulation
  results, success rates or calibrated models.

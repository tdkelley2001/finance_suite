# Fixed parameter research and integrated verification

Start with [empirical estimation](EMPIRICAL_CALIBRATION.md), then
[diagnostics](CALIBRATION_DIAGNOSTICS.md). All real studies remain
[private research](HISTORICAL_SOURCE_USE.md). External parameter
distribution, published outcomes, public production and commercial use
require independent clearance for the full lineage.

## Run offline

From the repository, the following example uses only synthetic inputs.

```sh
python -m examples.calibration_research
python -m unittest discover -s tests -p "test_calibration*.py"
```

For a retained library supply the parent of the store directories and
the exact content ID of its five-role long-history collection. The
example requires the original manifest as well as the dependencies.

```sh
python -m examples.calibration_research STORE_PARENT LONG_MANIFEST_ID
```

The example reopens the research collection, rechecks its exact identity,
fits a hybrid benchmark and compares the common sample and trailing
periods. It retains an unavailable 30-year request for the 25-year
synthetic history. One chronological split trains through December 2019
and evaluates 2020–24. Then the original portfolio executor runs a
synthetic US equity and intermediate Treasury plan, starting January
2030 with 100,000 USD, 500 per month, annual 60/40 rebalancing, realized
inflation and zero incremental fees. Preserve the source returns as given.
The other long-history inputs stay in the joint model. They have no
portfolio weight. This example makes no inference about appropriate
future fees or matching fund returns to gross assumptions.

## Decisions and identity

* A verified fit anchors the tree. Empirical historical calibration and
  synthetic validation have distinct origins. The six synthetic illustrations
  vary growth, inflation, volatility and dependence, including stagflation
  and strong expansion. They are fixed environments without transitions,
  probabilities or recommended values. The historical illustration changes
  a single geometric expectation by two percentage points.
* Forward-looking research and custom edits both use the existing
  hypothesis category at the generator boundary. The proposal distinguishes
  these origins and contains a versioned source and reason. Alternative
  scenarios use the existing scenario category. All proposals refer to
  a parent **content ID**. Resolve parents before children and order
  siblings by revision. Reject missing parents, duplicate revisions,
  cycles, redundant edits, invented roles and conflicting updates.
* Preserve the source specification, USD, nominal returns, inflation role,
  original cost conventions and private-use assessment. Each edit records
  the before and after assumptions. To change an expectation specify
  either annual geometric growth or expected annual simple return.
  Volatility-only changes keep that declared quantity fixed. Monthly log
  drift is log(1+g)/12 for geometric g, or (log(1+a)−v²/2)/12 for arithmetic
  expectation a and annual log SD v. Retain this convention even at zero
  volatility. An activated constant inherits its geometric rate.
* Override dependence with a complete validated log correlation matrix.
  An unchanged active set can inherit the parent matrix. Changing the
  active set requires explicit replacement. No automatic rescaling of
  correlations, matrix repair or marginal substitutions.
* Keep reports keyed by their canonical content IDs in operator-controlled
  storage. Persist generated realizations separately because their required
  software, platform and seed metadata have a different lifetime. Results
  and reports carry no file paths, wall times or volatile run dates.
  Retain the original report, realization and financial JSON when refitting.
  A new evidence vintage requires review before adding its immutable pin.
  The source identity changes all descendant identities.

## Inspection and regeneration

```python
from examples.calibration_research import fixture, report, execute
from moneylab.calibration.research import reopen, reopen_realization

source = fixture()
saved = report(source)
study = reopen(fixture(), saved.to_json(), saved.content_id)
print(study.primary.status, study.primary.conversion.differences)
print([x.conversion.failures for x in study.comparisons])
for parameters in study.parameter_sets:
    record, financial = execute(parameters)
    check = reopen_realization(parameters, record.to_json(), record.content_id)
    assert check.path.content_id == financial.execution.path_content_id
    assert execute(parameters)[1].to_json() == financial.to_json()
```

In production of private research records, supply the trusted retained ID
and canonical bytes. Regenerate the source fixture or reopen the exact
historical evidence first. Deserialization alone does not verify statistical
claims. A report includes the exact source, samples, conversion deltas,
comparisons, diagnostic data, split results and override tree. Empty rolling
point sets indicate insufficient contiguous history. Undefined scalars use
JSON null. Failed conversions retain their reasons. Use `investigate`
for a historical preflight returning an explicit blocked or invalid record.
Unverified use cannot create a report of approved parameters.

The existing indexed generator draws a month-by-rank array. Compare the
method, seed derivation, seed, index, environment, horizon, active order and
exact nonzero LDL pivot positions with `same_draw_addresses` on regenerated
paths. Equal addresses describe the underlying normal draws. Different
loadings, drifts or correlation structures still change realized outcomes.
A different rank changes the address sequence even with the same seed.
The synthetic regression independently reconstructs a full-rank realization
using PCG64, NumPy Cholesky and the declared monthly log transform.

The private study additionally checks real and synthetic monthly portfolio
balances with independent sleeve arithmetic and compares results after
reopening. Keep performance measurements outside canonical records.
Path ensembles, paired orchestration, convergence, alternative generators
and public assumptions remain future work.

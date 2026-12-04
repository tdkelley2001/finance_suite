# Monthly portfolio projection

Methodology `portfolio-monthly-projection` version `2.0.0`, result schema 2.

## Inputs and scope

`project_portfolio(snapshot, investments, *, path=None, exposures=())` in
`moneylab.projection` uses the existing monthly settlement. It verifies the
[financial snapshot](FINANCIAL_DOMAIN.md), [resolved investment inputs](INVESTMENT_DOMAIN.md),
and their exact [economic path](ECONOMIC_PATHS.md) reference. Detailed
accounts must have aligned opening valuations and complete modeled sleeve
coverage. A dedicated residual sleeve with an explicit return can model
unclassified value. An unassigned balance blocks execution.

Every account and non-account asset has one growth treatment. A detailed
account uses its sleeve returns. An aggregate investment account uses its
resolved account return and any separate advisory fee. An identical annual
growth assumption on the financial snapshot can corroborate that aggregate
return and is applied once. Detailed accounts cannot have snapshot position
growth. Accounts and assets outside the investment plan require either
a snapshot position rate or an explicit `PositionExposure` in `exposures`.
Duplicate treatments fail validation. Zero explicitly selects static value.
The general investment return assumption remains contextual.
With a path, inflation uses its realized series under the same rules as
M04A. Without a path, returns must be constant or static and the annual
snapshot inflation assumption supplies the reporting index when present.
Real-dollar reporting requires the applicable inflation input.

## Monthly sequence

1. Start with the last committed account and sleeve values. For each sleeve,
   round the opening value times its nominal simple total return to obtain
   the investment gain. Add the gain to opening value. Annual effective
   constants use the shared monthly conversion. Direct path observations
   and the fixed weighted composite of realized observations are already
   monthly. A composite is one modeled investment. A return of −100% reduces
   the affected sleeve to zero. Subsequent credits can restore its value.
2. Deduct each applicable fund expense from its own post-return sleeve.
   Deduct advisory fees from account value after fund expenses. Apportion a
   detailed account's advisory fee across its remaining sleeves by value.
   This models a proportional reduction of invested value. Aggregate
   accounts deduct the advisory fee directly.
3. Accrue debt, quote payments, and credit eligible scheduled external
   income under the shared financial rules. Combine external credits to
   each detailed account and allocate them using its contribution rule and
   post-fee composition. The resulting sleeve amounts can fund same-month
   debits.
4. Check total debits for each funding account against its eligible balance.
   Liquidate the combined debit from each detailed account using the values
   after its external credits. Then combine and allocate internal receipts
   using the composition after that account's own debits. Internal
   receipts cannot fund same-month debits. Both credit groups enter after
   growth and fees and begin earning returns the following month.
5. Evaluate the account's rebalancing policy using the post-activity sleeve
   values. A triggered rebalance trades within that account to reach its
   apportioned targets. Returns and fees have already been applied for the
   month.
6. Reconcile and commit the entire month. Current weights are the closing
   sleeve values divided by the account total. Weights are undefined at
   zero. Without an additional rebalance, differences in returns and
   activity can cause allocation drift.

The separate monthly fee fraction for an explicitly annual fee `f` is
`1 - (1 - f)^(1/12)`, an effective annual retention convention. It
approximates a proportional deduction, and real fund accrual and billing can
differ. An omitted or zero fee causes no separate deduction. An embedded
expense in a supplied total return cannot also be charged separately.
Reported gains reflect the supplied return convention. The ledger identifies
the supplied return, `fund_expense`, and `advisory_fee` separately. Fees lower
nominal net worth. Embedded amounts remain unestimated.

## Allocation and funding

| Policy | Execution |
| --- | --- |
| Target contribution | Allocate each credit group by the complete fixed target. |
| Current contribution | Allocate by positive sleeve value at that group's allocation point. If the portfolio is zero, use its explicit fallback. A missing fallback stops that month when a positive credit needs it. |
| Custom contribution | Allocate by the complete custom contribution weights. |
| Rebalancing-directed contribution | Allocate purchases to minimize squared dollar deviations from the post-credit target. |
| Proportional liquidation | Sell by available sleeve value after external credits. |
| Custom liquidation | Sell by the complete custom withdrawal weights. A shortage in any required sleeve stops the entire month and identifies that sleeve and its deficit. No amount is redirected. |
| Rebalancing-directed liquidation | Allocate the combined debit to minimize squared dollar deviations from the post-debit target, bounded by each sleeve's available value. |
| Cash-first liquidation | Use up to the combined debit from the explicitly modeled cash sleeve. Apply the specified proportional, custom, or directed secondary to any remainder using the balances after the cash debit. |

The financial plan names the source and destination of each activity,
including debt payments. A detailed account must have explicitly unrestricted
access and a supported liquidation rule to fund a debit. Other accounts,
including aggregate investment accounts, retain the existing deposit or
fully disclosed cash funding test. The same ownership and subject checks
apply to every position. The model supplies no legal eligibility, penalties,
taxes, or default cross-account funding route. Total account shortfalls and
per-sleeve custom liquidation shortfalls are distinct diagnostics.

A missing contribution or withdrawal rule is acceptable when there is no
positive scheduled activity of the relevant direction within the horizon.
A target alone establishes no activity policy. A cash-first custom secondary
must assign zero weight to the designated cash sleeve. A directed secondary
uses the account target, with the depleted cash sleeve capped at zero. A
secondary shortage leaves the entire month uncommitted, including the cash
stage. The reported cash exposure is a modeling convention.

### Directed allocation

Let `V_i` be the sleeve values at the allocation point, `A` their total,
and `w_i` the target weights. For a credit `C`, choose purchases `c_i >= 0`
summing to `C` to minimize `sum((V_i + c_i - w_i*(A + C))^2)`. For a debit
`D`, choose sales `0 <= d_i <= V_i` summing to `D` to minimize
`sum((V_i - d_i - w_i*(A - D))^2)`. External and internal credit groups
solve their own problem using the applicable balances from the monthly sequence.

Both problems use a bounded simplex projection in monetary units. For
credits the centers are `w_i*(A + C) - V_i` and each purchase can use up to
`C`. For debits the centers are `V_i - w_i*(A - D)` with capacities `V_i`.
The continuous solution is `clip(center_i - lambda, 0, capacity_i)`. The
solver sweeps the exact rational breakpoints where a sleeve starts or stops
accepting units, then solves for the common level `lambda` that allocates the
requested total. A full liquidation sells every sleeve to zero. A zero-value
portfolio can use directed contributions based on its explicit targets.
For contributions the centers sum to `C` and the common level can be
nonnegative. A zero-target sleeve has a nonpositive center and receives no
directed contribution.

The continuous shares may include fractions of a monetary unit. The solver
floors them, then assigns the remaining units to the largest fractional
remainders, breaking ties by ascending sleeve ID. With integer capacity
bounds and a shared quadratic objective, this gives an exact grid optimum.
For a free share with fractional part `f_i`, adding one unit at its floor
costs `1 - 2*(lambda + f_i)` in squared-unit deviations. The floored units
have lower marginal costs, the largest remainders give the cheapest next
units, and sleeves already at capacity receive none. Tests also enumerate
feasible whole-unit allocations to check the objective independently.

### Additional rebalancing

| Policy | Activation after financial activity |
| --- | --- |
| None | No additional trade. |
| Calendar | The end of any explicitly selected calendar month. A projection starting in that month reaches the first eligible evaluation at month-end. |
| Threshold | At least one sleeve's drift strictly exceeds tolerance. |
| Calendar or threshold | Either condition activates one evaluation. Both reasons appear when both apply. |
| Threshold on schedule | Evaluate drift only in a selected month. An activation records both the calendar gate and the exceeded threshold. |

Absolute drift compares the weight difference in percentage points, so 65%
against a 60% target equals a five-point tolerance and does not trigger.
Relative drift divides that difference by the positive target weight, so
25% against a 20% target equals a 25% relative tolerance. The engine compares
exact monetary relationships without dividing by rounded weights. With a
zero target, relative drift uses the policy's explicit any-positive rule or
strictly compares the actual weight with its separate absolute tolerance.
The entire portfolio at zero has no drift weights.

An activation apportions the post-activity total to the complete target
using the runtime monetary allocator. Each sleeve's signed trade is its
target value minus its pre-rebalance value. A positive trade is a purchase
and a negative one is a sale. There is at most one record for an account and
month. A calendar activation at zero value or an activation already on its
apportioned target records reasons and zero purchases and sales, including
when the continuous drift has no distinct monetary-grid trade. One-way
traded value equals total purchases, which also equals total sales.

## Rounding, reconciliation, and stops

Growth, fees, and reported money use the shared 60-digit Decimal context,
half-even rounding to eight decimal places, and magnitude below `10^30`.
Detailed account gains sum the rounded sleeve gains without another return
calculation. The allocator divides whole monetary units in exact proportion
to the stated weights or runtime values. It rounds each ideal share down and
assigns leftover units to largest remainders, then by ascending sleeve ID
on a tie. Exposure summaries use the same rule with exposure IDs and an
unclassified bucket last on a tie. Runtime proportions and balances use the
projection envelope, including values beyond opening-input limits.

Each sleeve must reconcile to its opening value plus gain, less its fees,
plus grouped credits, less grouped liquidation, plus its signed rebalance.
Independent checks verify the pre- and post-trade values, equal purchases
and sales, the account's value, and its other investment effects against the
financial postings. Sleeve trades have no household ledger entries. The
shared ledger reconciles each financial position and the household's
net-worth change separately. Liquidation itself creates no household income,
internal transfers are net-worth neutral, and debt principal payments reduce
the liability and funding account equally.

A funding, policy, or debt-servicing stop records the attempted month and
retains the last fully settled financial and investment observations. The
failed month's returns, costs, allocations, trades and postings never enter
the committed results. A rebalance cannot repair an earlier funding failure.
Invalid inputs, numerical range failures and accounting reconciliation
exceptions are separate from modeled stops.

## Results and replay

`PortfolioProjectionResult` contains the financial projection and each
committed detailed-sleeve observation. Investment effects are recorded by
account, and by sleeve for detailed accounts. The external credit, internal
credit, and debit totals map to the month's financial activity postings,
which retain activity IDs. Aggregate account values remain in the financial
observations. `summarize_projected_portfolio()` derives group value and
exposure from opening or a committed month. Overlapping groups are views of
the same accounts. Aggregate and unclassified exposure stay visible.
Each committed month's `rebalances` records report the account, policy
revision, trigger kind and reasons, sleeve values before and after, target
money, signed trades, purchases, and sales. The parent month supplies the
period. `one_way_traded_value` is available on the record and can be read
from `purchases` in JSON.

Keep the financial snapshot, resolved investment inputs, exact path when
used, other effective exposures, and compatible implementation for replay.
The execution ID hashes their canonical references and schema versions,
effective outside-position exposures, the path methodology when supplied,
and the financial, execution, and result versions. It identifies the recorded
inputs. Verification of external financial facts requires external evidence.
Output supports canonical JSON. Replay uses the versioned input readers
and recomputes the result.

M04B3 adds policy execution under version 2.0.0 and adds monthly rebalance
records in portfolio result schema 2. Previously supported B2 policies
retain their financial and sleeve behavior. Portfolio JSON changes with
the new field, schema and methodology references. An explicit request for
the B2 methodology requires the compatible B2 implementation for exact replay.
The financial snapshot and resolved investment input schemas stay the same.
`project_monthly()` and `project_economic_path()` retain their original
inputs, outputs, and funding rules.

Independent cases in `tests/test_investment_policies.py` compare policies
using the same realized paths, opening values, and financial activity.
Trades model value-neutral changes in composition. Taxes, transaction costs,
security-level trading constraints, and statistical investment optimization
are outside this methodology. M04C needs versioned path generation with
explicit series semantics, coverage, and reproducible generation metadata.
Supplied paths remain the execution boundary for comparing policy alternatives.

# Monthly portfolio projection

Methodology `portfolio-monthly-projection` version `1.0.0`, result schema 1.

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
5. Reconcile and commit the entire month. Current weights are the closing
   sleeve values divided by the account total. Weights are undefined at
   zero. Differences in returns and activity naturally cause allocation
   drift. Target weights are policy inputs and do not trigger a trade.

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
| Proportional liquidation | Sell by available sleeve value after external credits. |
| Custom liquidation | Sell by the complete custom withdrawal weights. A shortage in any required sleeve stops the entire month and identifies that sleeve and its deficit. No amount is redirected. |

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
A target alone supplies neither rule. Effective rebalancing-directed
contributions or withdrawals, cash-first liquidation, and active calendar,
threshold, or combined rebalancing policies fail readiness. M04B3 can add
these policies to the existing settlement boundary. Additional rebalancing
would follow financial activity and precede final reconciliation.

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
plus grouped credits, less grouped liquidation. Independent checks match
each account's sleeve value and effect sums to the financial account and its
postings. The shared ledger reconciles each financial position and the
household's net-worth change separately. Liquidation itself creates no
household income, internal transfers are net-worth neutral, and debt
principal payments reduce the liability and funding account equally.

A funding, policy, or debt-servicing stop records the attempted month and
retains the last fully settled financial and investment observations. The
failed month's returns, costs, allocations, and postings never enter the
committed results. Invalid inputs, numerical range failures and accounting
reconciliation exceptions are separate from modeled stops.

## Results and replay

`PortfolioProjectionResult` contains the financial projection and each
committed detailed-sleeve observation. Investment effects are recorded by
account, and by sleeve for detailed accounts. The external credit, internal
credit, and debit totals map to the month's financial activity postings,
which retain activity IDs. Aggregate account values remain in the financial
observations. `summarize_projected_portfolio()` derives group value and
exposure from opening or a committed month. Overlapping groups are views of
the same accounts. Aggregate and unclassified exposure stay visible.

Keep the financial snapshot, resolved investment inputs, exact path when
used, other effective exposures, and compatible implementation for replay.
The execution ID hashes their canonical references and schema versions,
effective outside-position exposures, the path methodology when supplied,
and the financial, execution, and result versions. It identifies the recorded
inputs. Verification of external financial facts requires external evidence.
Output supports canonical JSON. Replay uses the versioned input readers
and recomputes the result.

The financial snapshot and resolved investment schemas are unchanged.
`project_monthly()` and `project_economic_path()` retain their original
inputs, outputs, and funding rules. The new fee effect kinds occur in
portfolio results only. Independent examples in
`tests/test_portfolio_projection.py` include a $60,000/$40,000 portfolio
closing at $66,000/$38,000 after +10% and −5%, and a $100,000 investment
reaching approximately $106,893 after twelve months at 7% effective with
a 0.10% effective annual fund expense. Monthly eight-place rounding can
produce a few units of deviation from the unrounded annual example.

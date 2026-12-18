"""Synthetic private-store examples. Run python -m examples.historical_replay STORE_PARENT."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path
import sys

from moneylab.configuration.models import (
    AnalysisOverrides, AnalysisRequest, AnalysisType, ModelPreferences, MonthlyProjectionInputs, PositionGrowth,
)
from moneylab.configuration.resolve import resolve_analysis
from moneylab.domain.planning import ActivityKind, FinancialPlan, Frequency, RecurringActivity
from moneylab.domain.profile import (
    Access, Account, AccountKind, AssetClass, DebtTerms, FinancialProfile, Holding, Household, Liability, LiabilityKind,
    Owner, Ownership, Person, RateKind, Subject, SubjectKind,
)
from moneylab.domain.values import Money, Revision, Valuation
from moneylab.historical.research_catalog import CANDIDATES, RECIPES
from moneylab.historical.storage import HistoricalStore
from moneylab.investment.allocation import Allocation, SleeveWeight
from moneylab.investment.exposures import ReturnConvention, ReturnTreatment, SeriesExposure
from moneylab.investment.models import AccountInvestmentPlan, Investment, InvestmentMode, InvestmentPlan, Sleeve
from moneylab.investment.policy import (
    ContributionKind, ContributionPolicy, InvestmentPolicy, RebalanceKind, RebalancePolicy, WithdrawalKind,
    WithdrawalPolicy,
)
from moneylab.investment.resolve import resolve_opening
from moneylab.replay.execution import UnknownExpense, replay
from moneylab.replay.paths import for_plan, histories
from moneylab.replay.requirements import ReplayPlan


START = date(2030, 1, 1)
US = "us-equity-broad"
INT = "us-treasury-intermediate"
AGG = "us-bond-aggregate"
DEV = "developed-international-equity"
EM = "emerging-market-equity"
BALANCED = {US: ".6", INT: ".4"}
PRIMARY = {CANDIDATES[key].exposure: key for key in RECIPES["core"].keys}


def sample(weights, horizon, *, value=100000, income=0, spending=0, household=False,
           rebalance=False, fee="0", advisory="0"):
    owner = Ownership((Owner("a"),))
    subject = Subject(SubjectKind.HOUSEHOLD, "family")
    amounts = {key: D(share) for key, share in weights.items()}
    holdings = tuple(Holding(key, AssetClass.EQUITY if key in (US, DEV, EM) else AssetClass.FIXED_INCOME,
                             weight=w) for key, w in amounts.items())
    accounts = [Account("invested", "Synthetic portfolio", AccountKind.BROKERAGE, owner,
                        Valuation("USD", D(value), START), access=Access.UNRESTRICTED, holdings=holdings)]
    liabilities, growth, activities = [], [], []

    def flow(key, kind, amount, **routes):
        activities.append(RecurringActivity(key, key, kind, subject, Money(D(amount), "USD"),
                                            Frequency.MONTHLY, START, **routes))

    if income:
        flow("income", ActivityKind.EXTERNAL_INCOME, income, to_account_id="invested")
    if spending:
        flow("spending", ActivityKind.EXTERNAL_EXPENSE, spending, from_account_id="invested")
    if household:
        accounts.append(Account("bank", "Bank", AccountKind.DEPOSIT, owner, Valuation("USD", D(10000), START),
                                access=Access.UNRESTRICTED))
        growth.append(PositionGrowth("bank", D(0)))
        liabilities.append(Liability("loan", "Loan", LiabilityKind.INSTALLMENT_LOAN, owner,
                                     Valuation("USD", D(12000), START), DebtTerms(RateKind.FIXED, D(".06"))))
        flow("earnings", ActivityKind.EXTERNAL_INCOME, 3000, to_account_id="bank")
        flow("bills", ActivityKind.EXTERNAL_EXPENSE, 1200, from_account_id="bank")
        flow("payment", ActivityKind.DEBT_PAYMENT, 1100, from_account_id="bank", liability_id="loan")
        flow("save", ActivityKind.CONTRIBUTION, 500, from_account_id="bank", to_account_id="invested")
    profile = FinancialProfile(Revision("synthetic", "1"), "USD", (Person("a", "Example"),),
                               Household("family", "Example", ("a",)), accounts, liabilities=liabilities)
    snapshot = resolve_analysis(
        AnalysisRequest(AnalysisType.MONTHLY_PROJECTION, MonthlyProjectionInputs(subject, START)),
        profile=profile, plan=FinancialPlan(Revision("plan", "1"), profile.revision.id, activities),
        local=AnalysisOverrides(preferences=ModelPreferences(horizon, True), position_growth=growth),
    )
    policy = InvestmentPolicy(
        Revision("rules", "1"), Allocation(tuple(SleeveWeight(k, w) for k, w in amounts.items())),
        ContributionPolicy(ContributionKind.TARGET), WithdrawalPolicy(WithdrawalKind.PROPORTIONAL),
        RebalancePolicy(RebalanceKind.CALENDAR, (12,)) if rebalance else RebalancePolicy(),
    )
    account = AccountInvestmentPlan("invested", InvestmentMode.DETAILED, tuple(Sleeve(k, k, k) for k in weights),
                                    annual_advisory_fee=D(advisory), policy=policy)
    models = tuple(Investment(k, "Example " + k, annual_fund_expense=D(fee),
                              treatment=ReturnTreatment(ReturnConvention("USD"), (SeriesExposure(k, k),)))
                   for k in weights)
    opening = resolve_opening(snapshot, InvestmentPlan(Revision("invest", "1"), profile.revision.id,
                                                        (account,), models))
    return ReplayPlan(snapshot, opening, real_activities=("spending",) if spending else ())


def load(root, plans):
    stores = [HistoricalStore(root / name) for name in ("m04d1b1", "m04d1b2a", "m04d1b2b1", "m04d1b2c")]
    definitions = [for_plan(stores, p, {k: PRIMARY[k] for k in p.requirements().execution if k != "inflation"})
                   for p in plans]
    return histories(stores, definitions)


def cases():
    withdrawal = sample(BALANCED, 360, value=1000000, spending=4500, rebalance=True, fee=".001", advisory=".002")
    return (
        ("growth", 1990, sample({US: "1"}, 360)),
        ("saving", 1990, sample({US: "1"}, 360, income=500)),
        ("withdrawal", 1973, withdrawal),
        ("withdrawal", 1985, withdrawal),
        ("mixed", 2020, sample({US: ".6", AGG: ".4"}, 60, rebalance=True, fee=".001", advisory=".002")),
        ("household", 2008, sample(BALANCED, 12, household=True)),
        ("shortfall", 2008, sample({US: "1"}, 12, value=10000, spending=3000)),
    )


def demonstrate(root):
    examples = cases()
    for (label, year, plan), history in zip(examples, load(root, [p for _, _, p in examples]), strict=True):
        window = history.window(date(year, 1, 1), START, plan.horizon)
        run = replay(plan, history, window, unknown_costs={US: UnknownExpense.APPLY})
        print(label, year, history.manifest.content_id, run.execution.content_id, run.status.value,
              run.projection.completed_months, run.last.net_worth, run.last.real_net_worth, run.stopped_on)
        yield label, history, plan, run


if __name__ == "__main__":
    for _ in demonstrate(Path(sys.argv[1])):
        pass

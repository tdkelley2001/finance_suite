"""Immutable portfolio observations and replay identity."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from enum import Enum
from hashlib import sha256

from moneylab import _codec
from moneylab.domain.values import Revision
from moneylab.economics.rates import CALCULATION_CONTEXT
from moneylab.investment.policy import RebalanceKind

from .accounting import ZERO
from .path_execution import PositionExposure
from .readiness import METHODOLOGY, PORTFOLIO_METHODOLOGY
from .results import MonthPeriod, ProjectionResult


PORTFOLIO_RESULT_SCHEMA = 2


@dataclass(frozen=True, slots=True)
class SleeveBalance:
    sleeve_id: str
    investment_id: str
    value: Decimal


@dataclass(frozen=True, slots=True)
class AccountSleeves:
    account_id: str
    sleeves: tuple[SleeveBalance, ...]

    def current_weights(self) -> dict[str, Decimal] | None:
        with localcontext(CALCULATION_CONTEXT):
            total = sum((item.value for item in self.sleeves), start=ZERO)
            if not total:
                return None
            return {item.sleeve_id: item.value / total for item in self.sleeves}


@dataclass(frozen=True, slots=True)
class InvestmentObservation:
    as_of: date
    accounts: tuple[AccountSleeves, ...]


@dataclass(frozen=True, slots=True)
class InvestmentAmounts:
    investment_gain: Decimal = ZERO
    fund_expense: Decimal = ZERO
    advisory_fee: Decimal = ZERO
    external_credits: Decimal = ZERO
    internal_credits: Decimal = ZERO
    debits: Decimal = ZERO

    @property
    def economic_change(self) -> Decimal:
        with localcontext(CALCULATION_CONTEXT):
            return self.investment_gain - self.fund_expense - self.advisory_fee


@dataclass(frozen=True, slots=True)
class SleeveEffects:
    sleeve_id: str
    amounts: InvestmentAmounts


@dataclass(frozen=True, slots=True)
class AccountInvestmentEffects:
    account_id: str
    amounts: InvestmentAmounts
    sleeves: tuple[SleeveEffects, ...] = ()


@dataclass(frozen=True, slots=True)
class InvestmentReconciliation:
    max_absolute_sleeve_residual: Decimal
    max_absolute_account_residual: Decimal


class RebalanceReason(str, Enum):
    CALENDAR = "calendar"
    THRESHOLD = "threshold"


@dataclass(frozen=True, slots=True)
class SleeveRebalance:
    sleeve_id: str
    before: Decimal
    target: Decimal
    trade: Decimal
    after: Decimal


@dataclass(frozen=True, slots=True)
class AccountRebalance:
    account_id: str
    policy_revision: Revision
    kind: RebalanceKind
    reasons: tuple[RebalanceReason, ...]
    sleeves: tuple[SleeveRebalance, ...]
    purchases: Decimal
    sales: Decimal

    @property
    def one_way_traded_value(self) -> Decimal:
        return self.purchases


@dataclass(frozen=True, slots=True)
class InvestmentMonth:
    period: MonthPeriod
    closing: InvestmentObservation
    effects: tuple[AccountInvestmentEffects, ...]
    reconciliation: InvestmentReconciliation
    rebalances: tuple[AccountRebalance, ...] = ()


@dataclass(frozen=True, slots=True)
class PortfolioExecutionReference:
    input_content_id: str
    input_schema_version: int
    investment_content_id: str
    investment_schema_version: int
    path_content_id: str | None
    path_schema_version: int | None
    path_methodology: Revision | None
    other_exposures: tuple[PositionExposure, ...]
    execution_methodology: Revision = PORTFOLIO_METHODOLOGY
    financial_methodology: Revision = METHODOLOGY
    result_schema_version: int = PORTFOLIO_RESULT_SCHEMA

    @property
    def content_id(self) -> str:
        return sha256(_codec.dumps(self).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PortfolioProjectionResult:
    projection: ProjectionResult
    execution: PortfolioExecutionReference
    opening: InvestmentObservation
    months: tuple[InvestmentMonth, ...]
    schema_version: int = PORTFOLIO_RESULT_SCHEMA

    @property
    def execution_content_id(self) -> str:
        return self.execution.content_id

    def to_json(self) -> str:
        return _codec.dumps(self)

"""Fixed-rate contract, valuation, and individual holding-period returns."""

from bisect import bisect_right
from calendar import monthrange
from dataclasses import dataclass, field, replace
from datetime import date
from enum import Enum, IntEnum

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision, currency_code

from .curves import DatedCurve, Evaluation, FixedIncomeError, exponential, finite_sum, number


BOND_PRICING = Revision("fixed-rate-discounted-cash-flows", "1")


class CouponFrequency(IntEnum):
    ANNUAL = 1
    SEMIANNUAL = 2


class DayCount(str, Enum):
    ACTUAL_ACTUAL_COUPON = "actual_actual_coupon_period"


class InterimCash(str, Enum):
    ZERO_INTEREST = "retain_at_zero_interest"


def anchored_payment_date(issue: date, months: int) -> date:
    """Advance from the original contract date using its regular payment anchor."""
    if type(issue) is not date or type(months) is not int or months <= 0:
        raise FixedIncomeError("payment anchor requires an issue date and positive months")
    try:
        first = month_boundary(issue, months)
    except ValueError as exc:
        raise FixedIncomeError("payment date exceeds the supported calendar") from exc
    last_day = monthrange(first.year, first.month)[1]
    anchor = last_day if issue.day == monthrange(issue.year, issue.month)[1] else min(issue.day, last_day)
    return first.replace(day=anchor)


@dataclass(frozen=True, slots=True)
class CashFlow:
    payment_on: date
    coupon: float
    principal: float


@dataclass(frozen=True, slots=True)
class FixedRateBond:
    currency: str
    face_value: float
    issued_on: date
    matures_on: date
    coupon_rate: float
    frequency: CouponFrequency = CouponFrequency.SEMIANNUAL
    day_count: DayCount = DayCount.ACTUAL_ACTUAL_COUPON
    _reference_dates: tuple[date, ...] = field(init=False, repr=False)
    cash_flows: tuple[CashFlow, ...] = field(init=False)

    def __post_init__(self):
        currency_code(self.currency)
        face, rate = number(self.face_value, "face value"), number(self.coupon_rate, "coupon rate")
        if (face <= 0 or rate < 0 or type(self.issued_on) is not date or type(self.matures_on) is not date
                or self.issued_on >= self.matures_on):
            raise FixedIncomeError("bond requires positive face, nonnegative coupon, and issue before maturity")
        if not isinstance(self.frequency, CouponFrequency) or self.day_count is not DayCount.ACTUAL_ACTUAL_COUPON:
            raise FixedIncomeError("unsupported coupon frequency or day-count convention")
        months = (self.matures_on.year - self.issued_on.year) * 12 + self.matures_on.month - self.issued_on.month
        step = 12 // int(self.frequency)
        if months < step or months % step:
            raise FixedIncomeError("maturity must be on the regular coupon calendar")
        dates = [self.issued_on, *(anchored_payment_date(self.issued_on, offset)
                                   for offset in range(step, months + 1, step))]
        if dates[-1] != self.matures_on:
            raise FixedIncomeError("maturity must match the anchored coupon date")
        coupon = number(face * (rate / int(self.frequency)), "coupon payment")
        object.__setattr__(self, "face_value", face)
        object.__setattr__(self, "coupon_rate", rate)
        object.__setattr__(self, "_reference_dates", tuple(dates))
        object.__setattr__(self, "cash_flows", tuple(
            CashFlow(day, coupon, face if day == self.matures_on else 0.)
            for day in dates[1:] if coupon or day == self.matures_on
        ))

    @property
    def original_years(self):
        return (len(self._reference_dates) - 1) / self.frequency

    def accrued_interest(self, day: date) -> float:
        if type(day) is not date or day < self.issued_on:
            raise FixedIncomeError("accrual date must fall on or after issue")
        if day >= self.matures_on or not self.coupon_rate:
            return 0.
        index = bisect_right(self._reference_dates, day) - 1
        previous, following = self._reference_dates[index:index + 2]
        return self.cash_flows[0].coupon * ((day - previous).days / (following - previous).days)

    def _payment_times(self, day):
        index = bisect_right(self._reference_dates, day) - 1
        previous, following = self._reference_dates[index:index + 2]
        fraction_remaining = (following - day).days / (following - previous).days
        return {payment: (fraction_remaining + offset) / self.frequency
                for offset, payment in enumerate(self._reference_dates[index + 1:])}


@dataclass(frozen=True, slots=True)
class BondPrice:
    bond: FixedRateBond
    curve: DatedCurve
    dirty: float
    clean: float
    accrued: float
    coupon_pv: float
    principal_pv: float
    remaining_years: float
    remaining_flows: int
    used_short_end_fit: bool
    parallel_shift: float
    evaluation: Evaluation
    methodology: Revision = BOND_PRICING


def _valuation_cash_flows(bond, curve, mode):
    if not isinstance(bond, FixedRateBond) or not isinstance(curve, DatedCurve):
        raise FixedIncomeError("pricing requires a fixed-rate bond and dated curve")
    day = curve.as_of
    if curve.currency != bond.currency or day < bond.issued_on:
        raise FixedIncomeError("valuation requires matching currency and a date on or after issue")
    if mode not in (Evaluation.SUPPORTED, Evaluation.MATHEMATICAL) or not isinstance(mode, Evaluation):
        raise FixedIncomeError("bond valuation requires supported or mathematical evaluation")
    flow_mode = Evaluation.BOND_CASH_FLOW if mode is Evaluation.SUPPORTED else mode
    if day >= bond.matures_on:
        return flow_mode, ()
    if mode is Evaluation.SUPPORTED and curve.supported_tenors is not None and bond.original_years < 1:
        raise FixedIncomeError("standalone short-term exposure is outside the fitted coupon-curve policy")
    times = bond._payment_times(day)
    return flow_mode, tuple((times[cash.payment_on], cash) for cash in bond.cash_flows if cash.payment_on > day)


def check_bond_eligibility(bond: FixedRateBond, curve: DatedCurve) -> None:
    """Require empirical maturity support for every payment outstanding on the curve date."""
    mode, flows = _valuation_cash_flows(bond, curve, Evaluation.SUPPORTED)
    for time, _ in flows:
        curve.maturity(time, mode)


def _present_values(bond, curve, shift, mode):
    flow_mode, flows = _valuation_cash_flows(bond, curve, mode)
    result = []
    for t, cash in flows:
        discount = (curve.discount_factor(t, mode=flow_mode) if not shift else
                    exponential(-(curve.zero_yield(t, mode=flow_mode) + shift) * t, "shifted discount factor"))
        result.append((t, cash.coupon * discount, cash.principal * discount))
    return tuple(result)


def _split_present_value(values):
    coupon = finite_sum((pv for _, pv, _ in values), "coupon present value")
    principal = finite_sum((pv for _, _, pv in values), "principal present value")
    dirty = finite_sum((coupon, principal), "dirty price")
    if values and dirty <= 0:
        raise FixedIncomeError("future cash flows lost their positive present value")
    return coupon, principal, dirty


def price_bond(bond: FixedRateBond, curve: DatedCurve, *, mode=Evaluation.SUPPORTED, parallel_shift=0.) -> BondPrice:
    """Ex-payment dirty price on the curve date, before fees and taxes."""
    shift = number(parallel_shift, "parallel zero-rate shift")
    values = _present_values(bond, curve, shift, mode)
    coupon, principal, dirty = _split_present_value(values)
    accrued = bond.accrued_interest(curve.as_of)
    short = curve.supported_tenors is not None and any(t < 1 for t, _, _ in values)
    return BondPrice(bond, curve, dirty, dirty - accrued, accrued, coupon, principal,
                     values[-1][0] if values else 0., len(values), short, shift, mode)


@dataclass(frozen=True, slots=True)
class ParBond:
    bond: FixedRateBond
    opening_price: BondPrice


def construct_par_bond(curve: DatedCurve, matures_on: date, *, face_value=100., frequency=CouponFrequency.SEMIANNUAL,
                       mode=Evaluation.SUPPORTED) -> ParBond:
    reference = FixedRateBond(curve.currency, face_value, curve.as_of, matures_on, 0., frequency)
    if mode is Evaluation.SUPPORTED and curve.supported_tenors is not None and reference.original_years < 1:
        raise FixedIncomeError("short-term standalone empirical par bond is outside policy")
    times = reference._payment_times(curve.as_of).values()
    coupon = curve.par_yield(times, (1 / frequency,) * (len(reference._reference_dates) - 1), mode=mode)
    if coupon < 0:
        raise FixedIncomeError("negative theoretical par coupon is outside the nonnegative-coupon bond contract")
    bond = replace(reference, coupon_rate=coupon)
    return ParBond(bond, price_bond(bond, curve, mode=mode))


@dataclass(frozen=True, slots=True)
class CurveRisk:
    dirty: float
    fisher_weil_duration: float
    parallel_convexity: float
    effective_duration: float
    effective_convexity: float
    dv01: float
    shift: float
    price_down: float
    price_up: float


def _pv_moments(rows, dirty):
    if dirty <= 0:
        raise FixedIncomeError("sensitivity requires positive dirty value")
    duration = finite_sum((t * (c + p) for t, c, p in rows), "PV-weighted duration") / dirty
    convexity = finite_sum((t * t * (c + p) for t, c, p in rows), "PV-weighted convexity") / dirty
    return duration, convexity


def curve_moments(bond: FixedRateBond, curve: DatedCurve, *, mode=Evaluation.SUPPORTED) -> tuple[float, float]:
    """Return Fisher–Weil duration and parallel convexity without shock repricing."""
    rows = _present_values(bond, curve, 0., mode)
    _, _, dirty = _split_present_value(rows)
    return _pv_moments(rows, dirty)


def curve_risk(bond: FixedRateBond, curve: DatedCurve, *, shift=.0001, mode=Evaluation.SUPPORTED) -> CurveRisk:
    """Fisher–Weil moments and central dirty-price sensitivity to zero-rate shifts."""
    shock = number(shift, "sensitivity shift")
    if shock <= 0 or shock * shock == 0:
        raise FixedIncomeError("sensitivity shift must be positive and numerically usable")
    rows = _present_values(bond, curve, 0., mode)
    _, _, dirty = _split_present_value(rows)
    duration, convexity = _pv_moments(rows, dirty)
    down = price_bond(bond, curve, mode=mode, parallel_shift=-shock).dirty
    up = price_bond(bond, curve, mode=mode, parallel_shift=shock).dirty
    if shock == .0001:
        dv01 = (down - up) / 2
    else:
        dv01 = (price_bond(bond, curve, mode=mode, parallel_shift=-.0001).dirty
                - price_bond(bond, curve, mode=mode, parallel_shift=.0001).dirty) / 2
    return CurveRisk(dirty, duration, convexity, number((down - up) / dirty / (2 * shock), "effective duration"),
                     number(((down - dirty) + (up - dirty)) / dirty / shock**2, "effective convexity"),
                     dv01, shock, down, up)


@dataclass(frozen=True, slots=True)
class HoldingPeriodReturn:
    opening: BondPrice
    closing: BondPrice
    coupon_cash: float
    principal_cash: float
    closing_value: float
    total_return: float
    interim_cash: InterimCash = InterimCash.ZERO_INTEREST


def holding_period_return(bond: FixedRateBond, opening_curve: DatedCurve, closing_curve: DatedCurve,
                          *, mode=Evaluation.SUPPORTED) -> HoldingPeriodReturn:
    if opening_curve.as_of >= closing_curve.as_of:
        raise FixedIncomeError("holding period must end after it begins")
    opening = price_bond(bond, opening_curve, mode=mode)
    if opening.dirty <= 0:
        raise FixedIncomeError("holding period requires positive opening dirty value")
    closing = price_bond(bond, closing_curve, mode=mode)
    received = tuple(cash for cash in bond.cash_flows if opening_curve.as_of < cash.payment_on <= closing_curve.as_of)
    coupons = finite_sum((cash.coupon for cash in received), "coupon cash received")
    principal = finite_sum((cash.principal for cash in received), "principal cash received")
    total = finite_sum((closing.dirty, coupons, principal), "closing economic value")
    return HoldingPeriodReturn(opening, closing, coupons, principal, total,
                               number(total / opening.dirty - 1, "holding-period return"))

"""Bank-discount bill pricing and contractual effective-interest carrying values."""

from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum
from math import expm1, log, log1p

from moneylab.domain.values import Revision, currency_code

from .curves import FixedIncomeError, exponential, number


BILL_PRICING = Revision("treasury-bill-bank-discount-actual-360", "1")
BILL_CARRY = Revision("treasury-bill-effective-interest-carrying-value", "1")


class BillQuoteConvention(str, Enum):
    BANK_DISCOUNT_360 = "bank_discount_actual_360"


@dataclass(frozen=True, slots=True)
class Bill:
    currency: str
    face: float
    purchased_on: date
    matures_on: date
    discount_rate: float
    quotation: BillQuoteConvention = BillQuoteConvention.BANK_DISCOUNT_360

    def __post_init__(self):
        currency_code(self.currency)
        face = number(self.face, "bill face value")
        rate = number(self.discount_rate, "bill discount quotation")
        if face <= 0 or type(self.purchased_on) is not date or type(self.matures_on) is not date:
            raise FixedIncomeError("bill requires positive face value and calendar dates")
        if self.purchased_on >= self.matures_on:
            raise FixedIncomeError("bill maturity must follow purchase")
        if self.quotation is not BillQuoteConvention.BANK_DISCOUNT_360:
            raise FixedIncomeError("bill pricing requires an annual bank-discount quotation")
        object.__setattr__(self, "face", face)
        object.__setattr__(self, "discount_rate", rate)

    @classmethod
    def for_term(cls, currency, face, purchased_on, days, discount_rate):
        if type(purchased_on) is not date or type(days) is not int or days <= 0:
            raise FixedIncomeError("bill term must be a positive integer count of calendar days")
        try:
            maturity = purchased_on + timedelta(days=days)
        except OverflowError as exc:
            raise FixedIncomeError("bill term exceeds the supported calendar") from exc
        return cls(currency, face, purchased_on, maturity, discount_rate)

    @property
    def days(self) -> int:
        return (self.matures_on - self.purchased_on).days


def _effective_return(log_growth):
    try:
        return number(expm1(log_growth), "bill return")
    except OverflowError as exc:
        raise FixedIncomeError("bill return exceeds the supported numerical range") from exc


@dataclass(frozen=True, slots=True)
class BillPrice:
    bill: Bill
    purchase_price: float
    maturity_return: float
    daily_return: float
    annual_return_365: float
    daily_log_growth: float
    methodology: Revision = BILL_PRICING

    def carrying_value(self, day: date) -> float:
        return _carry(self.bill, self.purchase_price, self.bill.face, self.daily_log_growth, day)


def price_bill(bill: Bill) -> BillPrice:
    if not isinstance(bill, Bill):
        raise FixedIncomeError("pricing requires a bank-discount bill contract")
    discount = number(bill.discount_rate * (bill.days / 360), "discount from face")
    factor = 1 - discount
    price = number(bill.face * factor, "purchase price")
    if price <= 0:
        raise FixedIncomeError("bill purchase price must be positive")
    log_growth = -log1p(-discount)
    daily = log_growth / bill.days
    return BillPrice(bill, price, _effective_return(log_growth), _effective_return(daily),
                     _effective_return(daily * 365), daily)


def _carry(bill, cost, face, daily_log_growth, day):
    if type(day) is not date or not bill.purchased_on <= day <= bill.matures_on:
        raise FixedIncomeError("carrying date must lie between purchase and maturity")
    if day == bill.purchased_on:
        return cost
    if day == bill.matures_on:
        return face
    return exponential(log(cost) + daily_log_growth * (day - bill.purchased_on).days, "bill carrying value")


@dataclass(frozen=True, slots=True)
class BillInvestment:
    quote: BillPrice
    capital: float
    face: float

    @classmethod
    def buy(cls, quote: BillPrice, capital) -> "BillInvestment":
        amount = number(capital, "bill invested capital")
        if amount <= 0:
            raise FixedIncomeError("bill invested capital must be positive")
        face = number(amount / quote.purchase_price * quote.bill.face, "purchased face value")
        if face <= 0:
            raise FixedIncomeError("purchased face value must be positive")
        return cls(quote, amount, face)

    def carrying_value(self, day: date) -> float:
        return _carry(self.quote.bill, self.capital, self.face, self.quote.daily_log_growth, day)

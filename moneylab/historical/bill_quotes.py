"""Names and quotation conventions shared by Treasury acquisition and offline research."""

from moneylab.domain.values import Revision

from .series import Measurement


BILL_COLLECTION = "us-treasury-bill-quotes"
BILL_SOURCE = Revision(BILL_COLLECTION, "1")
QUOTE_METHOD = Revision("us-treasury-secondary-market-bill-quotations", "1")
TERMS = (28, 91, 182)
WEEKS = (4, 6, 8, 13, 17, 26, 52)
DISCOUNT = Measurement.BILL_BANK_DISCOUNT_RATE
COUPON_EQUIVALENT = Measurement.BILL_COUPON_EQUIVALENT_YIELD
CONVENTIONS = {"BANK DISCOUNT": ("discount", DISCOUNT), "COUPON EQUIVALENT": ("coupon-equivalent", COUPON_EQUIVALENT)}


def native_discount(days: int) -> str:
    return f"{days // 7} WEEKS BANK DISCOUNT"


def quote_key(native: str) -> str:
    weeks, convention = native.split(" WEEKS ")
    return f"treasury-bill-{weeks}w-{CONVENTIONS[convention][0]}"

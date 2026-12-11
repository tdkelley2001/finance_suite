"""Stable identifiers and measurement conventions for the Board's nominal curve."""

from datetime import date

from moneylab.domain.values import Revision

from .series import Measurement, Unit


FED_COLLECTION = "fed-nominal-yield-curve"
SOURCE_REVISION = Revision(FED_COLLECTION, "1")
METHODOLOGY = Revision("federal-reserve-gurkaynak-sack-wright-nominal-curve", "1")
PARAMETERS = ("BETA0", "BETA1", "BETA2", "BETA3", "TAU1", "TAU2")
TENORS = tuple(range(1, 31))
ZERO_COLUMNS = tuple(f"SVENY{tenor:02d}" for tenor in TENORS)
PAR_COLUMNS = tuple(f"SVENPY{tenor:02d}" for tenor in TENORS)
INSTANT_COLUMNS = tuple(f"SVENF{tenor:02d}" for tenor in TENORS)
FORWARD_COLUMNS = ("SVEN1F01", "SVEN1F04", "SVEN1F09")
COLUMNS = PARAMETERS + ZERO_COLUMNS + PAR_COLUMNS + INSTANT_COLUMNS + FORWARD_COLUMNS
SVENSSON_FROM = date(1980, 1, 1)


def series_key(native):
    return f"{FED_COLLECTION}-{native.lower()}"


def column_convention(native):
    if native in PARAMETERS:
        if native.startswith("TAU"):
            return Measurement.CURVE_DECAY, Unit.YEARS, "Decay time in years"
        return Measurement.CURVE_COEFFICIENT, Unit.PERCENT, "Fitted rate coefficient in percent"
    if native in ZERO_COLUMNS:
        return Measurement.FITTED_ZERO_YIELD, Unit.PERCENT, "Continuously compounded zero yield"
    if native in PAR_COLUMNS:
        return Measurement.FITTED_PAR_YIELD, Unit.PERCENT, "Semiannual coupon-equivalent par yield"
    if native in INSTANT_COLUMNS:
        return Measurement.INSTANT_FORWARD_RATE, Unit.PERCENT, "Continuously compounded instantaneous forward"
    if native in FORWARD_COLUMNS:
        return Measurement.PAR_FORWARD_RATE, Unit.PERCENT, "One-year semiannual par forward"
    raise ValueError("unrecognized Board curve column")

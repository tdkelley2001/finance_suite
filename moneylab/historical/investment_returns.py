"""Published investment-return transformations over exact historical inputs."""

from dataclasses import replace
from decimal import Context, localcontext

from moneylab.domain.values import Revision

from ._records import HistoricalDataError
from .series import (
    Distributions, Measurement, MissingReason, Normalization, NormalizedSeries, Observation, PriceBasis, Quality,
    Timing, Unit,
)


MARKET_TOTAL_RETURN = Revision("market-excess-plus-same-dataset-risk-free", "1")


def derive_market_total_return(
    excess: NormalizedSeries, risk_free: NormalizedSeries, revision: Revision, *, name: str, meaning: str,
) -> NormalizedSeries:
    """Add the same dataset's benchmark return to its published market premium."""
    market, cash = excess.definition, risk_free.definition
    if market.measurement is not Measurement.MARKET_EXCESS_RETURN or cash.measurement is not Measurement.RISK_FREE_RETURN:
        raise HistoricalDataError("market recovery requires a market excess return and a risk-free holding-period return")
    if (market.unit is not Unit.FRACTION or cash.unit is not Unit.FRACTION or market.frequency is not cash.frequency
            or market.timing is not Timing.CALENDAR_PERIOD or cash.timing is not Timing.CALENDAR_PERIOD
            or market.currency != cash.currency or market.adjustments.price_basis is PriceBasis.UNKNOWN
            or market.adjustments.distributions is not Distributions.INCLUDED
            or replace(market.adjustments, distributions=cash.adjustments.distributions) != cash.adjustments):
        raise HistoricalDataError("market recovery requires matching period, fraction, currency and return conventions")
    if (len(market.sources) != 1 or len(cash.sources) != 1 or market.sources[0].source != cash.sources[0].source
            or market.sources[0].source_series_id == cash.sources[0].source_series_id):
        raise HistoricalDataError("market recovery requires distinct native inputs from the same exact dataset source")
    if revision.id in {market.revision.id, cash.revision.id}:
        raise HistoricalDataError("derived market return must have its own series identity")
    definition = replace(
        market, revision=revision, name=name, meaning=meaning, measurement=Measurement.TOTAL_RETURN,
        sources=market.sources + cash.sources, construction=MARKET_TOTAL_RETURN,
        limitations="Simple total return derived from this dataset's reported premium and cash benchmark.",
    )
    market_rows = {row.period: row for row in excess.observations}
    cash_rows = {row.period: row for row in risk_free.observations}
    values = []
    with localcontext(Context(prec=50)):
        for period in sorted(market_rows.keys() | cash_rows.keys()):
            left, right = market_rows.get(period), cash_rows.get(period)
            if left is None or right is None:
                values.append(Observation(revision.id, period, None, MissingReason.UNREPORTED))
            elif left.value is None or right.value is None:
                values.append(Observation(revision.id, period, None, left.missing or right.missing))
            else:
                values.append(Observation(revision.id, period, left.value + right.value, quality=Quality.DERIVED))
    return NormalizedSeries(
        definition, tuple(values), Normalization(MARKET_TOTAL_RETURN, inputs=(excess.reference, risk_free.reference)),
        tuple(set(excess.artifacts) | set(risk_free.artifacts)),
    )

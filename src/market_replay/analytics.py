"""Causal indicators and defined-risk calculations over supplied observations."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from math import isfinite, isqrt, log, sqrt
from statistics import mean, stdev

GREEKS = ("delta", "gamma", "theta", "vega", "rho")


def _length(length, minimum=1):
    if type(length) is not int or length < minimum:
        raise ValueError(f"Length must be an integer of at least {minimum}")


def _series(values):
    return [float(value) if value is not None and isfinite(float(value)) else None for value in values]


def _weighted(window):
    return sum(i * value for i, value in enumerate(window, 1)) / (len(window) * (len(window) + 1) / 2)


def average(values, length, method):
    _length(length)
    values = _series(values)
    if method == "hull":
        short = average(values, max(1, length // 2), "weighted")
        long = average(values, length, "weighted")
        return average([2 * a - b if a is not None and b is not None else None
                        for a, b in zip(short, long, strict=True)], isqrt(length), "weighted")
    if method not in {"simple", "exponential", "weighted", "wilders"}:
        raise ValueError("Unsupported averaging method")
    result = []
    streak = 0
    smoothed = None
    for index, value in enumerate(values):
        if value is None:
            streak = 0
            smoothed = None
        else:
            streak += 1
            window = values[index + 1 - length:index + 1] if streak >= length else None
            if method == "exponential":
                smoothed = value if smoothed is None else smoothed + 2 * (value - smoothed) / (length + 1)
            elif window is not None:
                if method == "wilders":
                    smoothed = mean(window) if smoothed is None else smoothed + (value - smoothed) / length
                else:
                    smoothed = mean(window) if method == "simple" else _weighted(window)
        result.append(smoothed)
    return result


def _difference(a, b):
    return a - b if a is not None and b is not None else None


def _changes(values):
    return [_difference(value, values[index - 1]) if index else None for index, value in enumerate(values)]


def macd(closes, *, fast=12, slow=26, signal=9, method="exponential"):
    if not 0 < fast < slow:
        raise ValueError("Fast period must be shorter than slow period")
    closes = _series(closes)
    line = list(map(_difference, average(closes, fast, method), average(closes, slow, method)))
    trigger = average(line, signal, method)
    histogram = list(map(_difference, line, trigger))
    first = _changes(histogram)
    return list(zip(line, trigger, histogram, first, _changes(first), strict=True))


def _ranges(highs, lows, length):
    _length(length)
    highs, lows = _series(highs), _series(lows)
    if len(highs) != len(lows):
        raise ValueError("Align the price windows before calculating an indicator")
    for index in range(len(highs)):
        if index + 1 < length:
            yield None
            continue
        high = highs[index + 1 - length:index + 1]
        low = lows[index + 1 - length:index + 1]
        yield (high, low) if None not in high and None not in low else None


def stochastic_macd(closes, highs, lows, *, fast=12, slow=26, signal=9, lookback=45, method="exponential"):
    if not 0 < fast < slow:
        raise ValueError("Fast period must be shorter than slow period")
    closes = _series(closes)
    ranges = list(_ranges(highs, lows, lookback))
    if len(closes) != len(ranges):
        raise ValueError("Align the price windows before calculating an indicator")
    line = []
    for quicker, slower, window in zip(average(closes, fast, method), average(closes, slow, method), ranges, strict=True):
        if window is None or quicker is None or slower is None:
            line.append(None)
            continue
        width = max(window[0]) - min(window[1])
        line.append(100 * (quicker - slower) / width if width > 0 else None)
    return list(zip(line, average(line, signal, method), strict=True))


def aroon(highs, lows, *, lookback=25):
    _length(lookback)
    result = []
    for window in _ranges(highs, lows, lookback + 1):
        if window is None:
            result.append(None)
            continue
        high, low = window
        recent_high = max(range(lookback + 1), key=lambda i: (high[i], i))
        recent_low = min(range(lookback + 1), key=lambda i: (low[i], -i))
        result.append((100 * recent_high / lookback, 100 * recent_low / lookback))
    return result


def relative_volume(values, *, lookback):
    _length(lookback)
    volumes = _series(values)
    result = [None] * len(volumes)
    for index in range(lookback, len(volumes)):
        window = volumes[index - lookback:index + 1]
        if None not in window and min(window) >= 0 and (baseline := mean(window[:-1])) > 0:
            result[index] = window[-1] / baseline
    return result


def realized_volatility(closes, *, lookback, periods_per_year):
    _length(lookback, 2)
    if not isfinite(periods_per_year) or periods_per_year <= 0:
        raise ValueError("Supply a positive annualization frequency")
    closes = _series(closes)
    result = [None] * len(closes)
    for index in range(lookback, len(closes)):
        window = closes[index - lookback:index + 1]
        if None not in window and min(window) > 0:
            result[index] = stdev(log(b / a) for a, b in zip(window[:-1], window[1:], strict=True)) * sqrt(periods_per_year)
    return result


def volatility_slices(points):
    term, skew = defaultdict(list), defaultdict(list)
    seen = set()
    for expiry, moneyness, iv in points:
        if iv is None:
            continue
        if not isfinite(iv) or iv < 0 or not isfinite(moneyness) or moneyness <= 0:
            raise ValueError("Invalid implied volatility observation")
        if (expiry, moneyness) in seen:
            raise ValueError("Select a single eligible IV observation per expiry and moneyness")
        seen.add((expiry, moneyness))
        term[moneyness].append((expiry, iv))
        skew[expiry].append((moneyness, iv))
    return {"term": {key: tuple(sorted(term[key])) for key in sorted(term)},
            "skew": {key: tuple(sorted(skew[key])) for key in sorted(skew)}}


def _decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Missing or invalid input for an options calculation") from None
    if not number.is_finite():
        raise ValueError("Missing or invalid input for an options calculation")
    return number


def put_credit_spread(short, long, *, now, max_quote_age, total_fees):
    restrictions = ("underlying", "expiry", "multiplier", "deliverable")
    if any(not short.get(key) or short.get(key) != long.get(key) for key in restrictions):
        raise ValueError("Use matched put contracts with explicit deliverables")
    for leg in (short, long):
        quote_at = leg.get("as_of")
        if (leg.get("option_side") != "put" or leg.get("realtime") is not True or quote_at is None
                or now.utcoffset() is None or quote_at.utcoffset() is None
                or not 0 <= (now - quote_at).total_seconds() <= max_quote_age.total_seconds()):
            raise ValueError("Both legs require fresh, timestamped real-time quotes")
        bid, ask = _decimal(leg.get("bid")), _decimal(leg.get("ask"))
        if not 0 <= bid <= ask or ask <= 0:
            raise ValueError("Invalid market bid and ask")
    multiplier = _decimal(short["multiplier"])
    strike_width = _decimal(short.get("strike")) - _decimal(long.get("strike"))
    fees = _decimal(total_fees)
    gross = (_decimal(short["bid"]) - _decimal(long["ask"])) * multiplier
    exposure = strike_width * multiplier
    net = gross - fees
    if multiplier <= 0 or fees < 0 or not 0 < net <= gross < exposure:
        raise ValueError("No positive net credit within the contract width")
    return net, exposure - net


def net_greeks(positions):
    result = {greek: Decimal(0) for greek in GREEKS}
    for quantity, multiplier, values in positions:
        factor = _decimal(quantity) * _decimal(multiplier)
        if _decimal(multiplier) <= 0:
            raise ValueError("Contract multiplier must be positive")
        for greek in GREEKS:
            result[greek] += _decimal(values.get(greek)) * factor
    return result

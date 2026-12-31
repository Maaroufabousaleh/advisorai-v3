import math


def score(series, calendar, idx):
    """Time-series momentum score.

    mom = close[idx-21] / close[idx-252] - 1
    vol = sample standard deviation (ddof=1) of the 60 daily returns
        r_j = close[j] / close[j-1] - 1 for j = idx-59..idx
    score = mom / vol, or None if any required close is missing,
    non-finite, or <= 0, or vol is <= 0 or non-finite.

    Pure function: no I/O, no network, no randomness, no time, no
    module-level or global mutation.
    """
    # Insufficient index range for the momentum lookback or the signal
    # date itself (the volatility window is a subset of this range).
    if idx < 252 or idx >= len(calendar):
        return None

    # Momentum leg.
    c_fast = series.get(calendar[idx - 21])
    c_slow = series.get(calendar[idx - 252])
    if c_fast is None or c_slow is None:
        return None
    if not math.isfinite(c_fast) or not math.isfinite(c_slow):
        return None
    if c_fast <= 0 or c_slow <= 0:
        return None
    mom = c_fast / c_slow - 1.0

    # Volatility leg: 60 daily returns over closes idx-60..idx.
    rets = []
    for j in range(idx - 59, idx + 1):
        c_cur = series.get(calendar[j])
        c_prev = series.get(calendar[j - 1])
        if c_cur is None or c_prev is None:
            return None
        if not math.isfinite(c_cur) or not math.isfinite(c_prev):
            return None
        if c_cur <= 0 or c_prev <= 0:
            return None
        rets.append(c_cur / c_prev - 1.0)

    n = len(rets)
    mean = sum(rets) / n
    var = sum((r - mean) * (r - mean) for r in rets) / (n - 1)
    vol = math.sqrt(var)
    if not math.isfinite(vol) or vol <= 0.0:
        return None
    return mom / vol

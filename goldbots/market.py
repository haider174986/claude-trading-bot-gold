"""Turn one-minute bars into what the replay needs: the minutes, and at the first minute of every
15-minute bar the values the programs read there.

Nothing here looks ahead. Every value comes from bars that had closed before the minute it stands at.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

import pandas as pd

BREAKOUT_BARS = 20      # BreakoutBars, the same in all three programs
ATR_BARS = 14           # ATRPeriod, the same in all three programs


class Signal(NamedTuple):
    close: float        # close of the M15 bar that just ended          iClose(M15, 1)
    atr: float          # ATR(14) on M15 up to that bar                 iATR, shift 1
    high: float         # highest high of the 20 M15 bars before it     CopyHigh(M15, 2, 20)
    low: float          # lowest low of the same bars                   CopyLow(M15, 2, 20)
    h1_close: float     # close of the last closed H1 bar               iClose(H1, 1)
    ema50: float        # H1 EMA 50 at that bar                         iMA, shift 1
    ema200: float       # H1 EMA 200 at that bar


@dataclass
class Market:
    times: pd.DatetimeIndex     # server time of every minute
    open: list                  # bid prices
    high: list
    low: list
    spread: list                # a price, so ask = bid + spread
    signals: dict               # minute number -> Signal, at the first minute of every M15 bar


def candles(bars: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Larger bars built from the one-minute bars."""
    grouped = bars.resample(rule, label="left", closed="left")
    return grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()


def m15_values(m15: pd.DataFrame) -> pd.DataFrame:
    """What a program sees when an M15 bar opens: the values of the bars that are closed."""
    previous = m15.close.shift()
    true_range = (pd.concat([m15.high, previous], axis=1).max(axis=1)
                  - pd.concat([m15.low, previous], axis=1).min(axis=1))
    values = pd.DataFrame({
        "close": m15.close,
        "atr": true_range.rolling(ATR_BARS).mean(),             # MetaTrader's ATR is a simple mean
        "high": m15.high.rolling(BREAKOUT_BARS).max().shift(),  # the range stops before the last bar
        "low": m15.low.rolling(BREAKOUT_BARS).min().shift(),
    })
    return values.shift()                                       # shift 1: the bar now open is unknown


def h1_values(h1: pd.DataFrame) -> pd.DataFrame:
    """H1 close and the two averages, stamped with the time at which each H1 bar has closed."""
    values = pd.DataFrame({"h1_close": h1.close,
                           "ema50": h1.close.ewm(span=50, adjust=False).mean(),
                           "ema200": h1.close.ewm(span=200, adjust=False).mean()})
    values.index = h1.index + pd.Timedelta(hours=1)
    values.index = pd.DatetimeIndex(values.index.values.astype("datetime64[ns]"))
    return values


def prepare(bars: pd.DataFrame) -> Market:
    """bars: one-minute bid bars with a spread column, indexed by the broker's server time."""
    if "spread" not in bars:
        raise ValueError("The bars have no spread column. The programs buy at the ask, so the replay needs it.")
    bars = bars.copy()
    bars.index = pd.DatetimeIndex(bars.index.values.astype("datetime64[ns]"))

    values = pd.merge_asof(m15_values(candles(bars, "15min")), h1_values(candles(bars, "1h")),
                           left_index=True, right_index=True)
    quarter = bars.index.floor("15min")
    first = ~quarter.duplicated()                    # the programs enter only when a new M15 bar opens
    rows = values.reindex(quarter[first])[list(Signal._fields)]
    minutes = [i for i, is_first in enumerate(first) if is_first]
    signals = {i: Signal(*row) for i, row in zip(minutes, rows.to_numpy(dtype=float).tolist())}

    column = lambda name: bars[name].to_numpy(dtype=float).tolist()
    return Market(bars.index, column("open"), column("high"), column("low"), column("spread"), signals)

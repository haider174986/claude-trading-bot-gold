"""Read one-minute gold bars from a CSV file or from an open MetaTrader 5.

The readers come from our xauusd-rule-tests project (MIT). A table of bars has a time index on the
broker's server clock and the columns open, high, low, close and spread. The spread is a price: 0.20 means
20 cents an ounce. The three programs take their trading hours from the server clock, so the clock is
left as the broker wrote it.
"""
from __future__ import annotations

import time

import pandas as pd

PRICES = ["open", "high", "low", "close"]
FITS = {"M1": [1]}                                  # minutes between the bars the replay can work with


def _tidy(bars: pd.DataFrame) -> pd.DataFrame:
    bars = bars[bars.index.notna()].sort_index()
    return bars[~bars.index.duplicated(keep="first")]


def read_csv(path, point: float | None = None) -> pd.DataFrame:
    """Read a MetaTrader 5 export (<DATE> <TIME> <OPEN> ...) or a plain file with the columns
    time, open, high, low, close, tick_volume, spread.

    MetaTrader writes the spread in points. Whole numbers are therefore multiplied by the size of one
    point, which is read from the number of decimals in the prices unless you give it."""
    with open(path, "rb") as fh:
        encoding = "utf-16" if fh.read(2) in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    with open(path, encoding=encoding) as fh:
        head = next((line for line in fh if line.strip()), "")
    sep = max("\t;,", key=head.count)
    text = pd.read_csv(path, sep=sep, dtype=str, encoding=encoding)
    text.columns = [c.strip().strip("<>").lower() for c in text.columns]
    text = text.rename(columns={"tickvol": "tick_volume", "datetime": "time"})
    if "date" in text:
        stamp = text["date"] + " " + text["time"] if "time" in text else text["date"]
    elif "time" in text:
        stamp = text["time"]
    else:
        raise ValueError("%s has no time column" % path)
    missing = [c for c in PRICES if c not in text]
    if missing:
        raise ValueError("%s has no column: %s" % (path, ", ".join(missing)))
    stamp = stamp.str.replace(r"^(\d{4})\.(\d{2})\.(\d{2})", r"\1-\2-\3", regex=True)
    when = pd.DatetimeIndex(pd.to_datetime(stamp, utc=True)).tz_localize(None)
    keep = [c for c in PRICES + ["tick_volume", "spread"] if c in text]
    if sep != ",":                          # 4000,25 in a file made for a German or French Excel
        text[keep] = text[keep].apply(lambda column: column.str.replace(",", ".", regex=False))
    out = pd.DataFrame({c: pd.to_numeric(text[c]).to_numpy(dtype=float) for c in keep}, index=when)
    bad = ~(out[PRICES] > 0).all(axis=1).to_numpy()
    if bad.any():
        n = int(bad.sum())
        raise ValueError("%s has %d row%s with a price that is missing or not above zero, the first at %s. "
                         "Remove them and try again." % (path, n, "s" * (n != 1), out.index[bad][0]))
    if "spread" in out and (out["spread"] % 1 == 0).all():
        if point is None:
            point = 10.0 ** -int(text["close"].str.partition(".")[2].str.len().max())
        out["spread"] *= point
    return _tidy(out)


def read_mt5(symbol: str, timeframe: str, start: str, end: str, path: str | None = None) -> pd.DataFrame:
    """Read bars from the MetaTrader 5 that is open on this PC (Windows). Only reads: it places no order.
    The bars carry the broker's server clock."""
    import MetaTrader5 as mt5

    if not (mt5.initialize(path) if path else mt5.initialize()):
        raise SystemExit("MetaTrader 5 did not answer: %s. Open it and log in first." % (mt5.last_error(),))
    try:
        info = mt5.symbol_info(symbol)
        if info is None:
            raise SystemExit("This account has no symbol called %s. Copy the exact name from Market Watch "
                             "(an Exness Standard account has XAUUSDm)." % symbol)
        if not info.visible:
            mt5.symbol_select(symbol, True)
        frame = getattr(mt5, "TIMEFRAME_" + timeframe)
        step = pd.Timedelta(days={"M1": 10, "M5": 40}.get(timeframe, 4000))
        at, last, parts = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC"), []
        while at < last:
            until = min(at + step, last)
            for _ in range(8):      # the first request makes the terminal download the history
                got = mt5.copy_rates_range(symbol, frame, int(at.timestamp()), int(until.timestamp()))
                if got is not None and len(got):
                    parts.append(pd.DataFrame(got))
                    break
                time.sleep(1)
            at = until
        if not parts:
            raise SystemExit("No %s bars of %s between %s and %s." % (timeframe, symbol, start, end))
        b = pd.concat(parts)
        b.index = pd.to_datetime(b["time"], unit="s")
        b["spread"] = b["spread"] * info.point
        return _tidy(b[PRICES + ["tick_volume", "spread"]].astype(float))
    finally:
        mt5.shutdown()


def check_size(bars: pd.DataFrame, timeframe: str) -> None:
    """Refuse bars of another size: the replay follows every minute."""
    step = pd.Series(bars.index).diff().median() / pd.Timedelta(minutes=1)
    if step not in FITS[timeframe]:
        raise ValueError("The replay needs %s bars, but the bars given are %g minutes apart." % (timeframe, step))

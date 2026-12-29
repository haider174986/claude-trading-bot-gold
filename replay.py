"""Replay the three gold bots that Claude wrote on your own one-minute bars.

    python replay.py --csv XAUUSD_M1.csv --balance 1000
    python replay.py --mt5 XAUUSD --from 2025-08-01 --to 2026-07-31

It reads bars and nothing else: it never places, changes or closes an order.
"""
from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

from goldbots import bars
from goldbots.bots import BOTS
from goldbots.engine import replay
from goldbots.market import prepare

WARM_UP = pd.Timedelta(days=14)     # the H1 averages need this much history before a start


def starting_months(times: pd.DatetimeIndex) -> list:
    """(month, first minute number) for every calendar month that has a warm-up before it."""
    months = pd.date_range(times[0].normalize().replace(day=1), times[-1], freq="MS")
    found = []
    for month in months:
        at = int(times.searchsorted(month))
        if month >= times[0] + WARM_UP and at < len(times) and times[at] < month + pd.offsets.MonthBegin(1):
            found.append((month.strftime("%Y-%m"), at))
    return found


def rule_alone(result) -> dict:
    """The trading rule without the account limits, in multiples of the risk of each trade (R).
    The range is the middle 95% of 2,000 averages of the trades drawn again at random."""
    r = np.array([t.r for t in result.trades])
    if not len(r):
        return {"n": 0}
    again = np.random.default_rng(1).choice(r, (2000, len(r))).mean(axis=1)
    return {"n": len(r), "win": round(float((r > 0.02).mean() * 100), 1), "avgR": round(float(r.mean()), 3),
            "lo": round(float(np.percentile(again, 2.5)), 3), "hi": round(float(np.percentile(again, 97.5)), 3)}


def report(market, balance: float, show_rule: bool = False, out=None) -> None:
    out = out or sys.stdout
    starts = starting_months(market.times)
    if not starts:
        raise ValueError("Not enough bars. Give at least two months: the first one only warms up the averages.")
    for bot in BOTS:
        print("\nBot %d (bots/ea%d.mq5), start balance %s" % (bot.number, bot.number, format(balance, ",.2f")), file=out)
        print("start    end balance  trades  switched off  stop too wide", file=out)
        off = 0
        for name, at in starts:
            r = replay(bot, market, at, balance)
            off += r.switched_off is not None
            print("%s  %11s  %6d  %-12s  %13d" % (name, format(r.end_balance, ",.2f"), len(r.trades),
                                                  r.switched_off or "no", r.skipped), file=out)
        print("Switched itself off in %d of %d starts." % (off, len(starts)), file=out)
        if show_rule:
            s = rule_alone(replay(bot, market, starts[0][1], balance, brakes=False))
            if s["n"]:
                print("Rule alone from %s, 0.01 lot, no account limits: %d trades, %.1f%% won, "
                      "average %+.3f R (95%% range %+.3f to %+.3f)."
                      % (starts[0][0], s["n"], s["win"], s["avgR"], s["lo"], s["hi"]), file=out)


def load(args: argparse.Namespace) -> pd.DataFrame:
    if args.csv:
        if args.start or args.end:
            raise SystemExit("--from and --to work with --mt5 only. Export only the days you want to the CSV file.")
        found = bars.read_csv(args.csv, args.point)
    else:
        if not (args.start and args.end):
            raise SystemExit("--mt5 needs --from and --to, for example --from 2025-08-01 --to 2026-07-31")
        last_second = str(pd.Timestamp(args.end) + pd.Timedelta(seconds=86399))
        found = bars.read_mt5(args.mt5, "M1", args.start, last_second, args.mt5_path)
    bars.check_size(found, "M1")
    return found


def main(argv: list | None = None, out=None) -> int:
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="python replay.py",
                                     description="Replay three gold bots written by Claude on your own M1 bars.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv", metavar="FILE", help="M1 bars exported from MetaTrader 5, or a plain CSV file")
    source.add_argument("--mt5", metavar="SYMBOL", help="read from the MetaTrader 5 open on this PC, e.g. XAUUSD")
    parser.add_argument("--from", dest="start", metavar="DATE", help="first day, with --mt5")
    parser.add_argument("--to", dest="end", metavar="DATE", help="last day, with --mt5")
    parser.add_argument("--mt5-path", metavar="EXE", help="which terminal64.exe, if several are open")
    parser.add_argument("--point", type=float, help="size of one point, if the spread in a CSV file is in points")
    parser.add_argument("--balance", type=float, default=1000.0, help="start balance in USD (default 1000)")
    parser.add_argument("--rule-alone", action="store_true", help="also show the trading rule without the limits")
    args = parser.parse_args(argv)

    try:
        found = load(args)
        market = prepare(found)
        starts = starting_months(market.times)
        tested = market.spread[starts[0][1] if starts else 0:]     # without the warm-up month
        spread = float(np.median(tested))
        print("%s one-minute bars, %s to %s. Median spread of the tested months %.3f." % (
            format(len(found), ","), found.index[0].date(), found.index[-1].date(), spread), file=out)
        if spread <= 0:
            print("Warning: most bars show no spread, so the results are better than real trading would be.", file=out)
        report(market, args.balance, args.rule_alone, out)
    except (ValueError, OSError) as e:
        raise SystemExit(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())

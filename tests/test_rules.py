"""python -m unittest

Every test but the last one runs on made-up bars and needs no download.

The last one repeats the published run on the bars it was made from. Those bars belong to the broker and
are not in this repository. Set CLAUDE_BOTS_BARS to the folder that holds them; without it the test is
skipped.
"""
import gzip
import hashlib
import io
import json
import os
import pickle
import re
import tempfile
import unittest

import numpy as np
import pandas as pd

import replay as cli
from goldbots.bots import BOT1, BOT2, BOT3, BOTS
from goldbots.engine import lot_size, replay
from goldbots.market import Market, Signal, prepare

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ATR 10: bot 1 then puts the stop 15 away and the target 30 away
BUY = Signal(close=2001, atr=10, high=2000, low=1980, h1_close=2001, ema50=1990, ema200=1900)
SELL = Signal(close=1979, atr=10, high=2000, low=1980, h1_close=1979, ema50=1800, ema200=1900)
NOTHING = Signal(close=1990, atr=10, high=2000, low=1980, h1_close=2001, ema50=1990, ema200=1900)


def market(minutes, signals, spread=0.20, start="2026-01-05 10:00"):
    """minutes: (open, high, low) bid prices. 5 January 2026 is a Monday."""
    times = pd.date_range(start, periods=len(minutes), freq="min")
    columns = [[float(m[i]) for m in minutes] for i in range(3)]
    return Market(times, *columns, [spread] * len(minutes), signals)


FLAT = (2000, 2001, 1999)


class Fills(unittest.TestCase):
    def test_a_buy_pays_the_spread_on_the_way_in(self):
        r = replay(BOT1, market([FLAT, (2000, 2031, 1999)], {0: BUY}, spread=0.50))
        trade, = r.trades
        self.assertAlmostEqual(trade.entry, 2000.50)        # ask
        self.assertAlmostEqual(trade.exit, 2030.50)         # the bid reached the target
        self.assertAlmostEqual(trade.r, 2.0)

    def test_a_sell_pays_the_spread_on_the_way_out(self):
        # target 1970 for the ask. A bid low of 1969.80 is an ask of 1970.30: not yet there.
        almost = replay(BOT1, market([FLAT, (1990, 1991, 1969.80)], {0: SELL}, spread=0.50))
        self.assertEqual(almost.trades, [])
        r = replay(BOT1, market([FLAT, (1990, 1991, 1969.40)], {0: SELL}, spread=0.50))
        trade, = r.trades
        self.assertAlmostEqual(trade.entry, 2000.0)         # bid
        self.assertAlmostEqual(trade.exit, 1970.0)

    def test_a_sell_is_stopped_by_the_ask(self):
        r = replay(BOT1, market([(2000, 2014.60, 1999)], {0: SELL}, spread=0.50))
        self.assertAlmostEqual(r.trades[0].exit, 2015.0)    # stop 2015, ask high 2015.10

    def test_stop_and_target_in_one_minute_counts_the_stop(self):
        r = replay(BOT1, market([FLAT, (2000, 2040, 1980)], {0: BUY}))
        self.assertAlmostEqual(r.trades[0].r, -1.0)

    def test_a_gap_over_the_stop_fills_at_the_open(self):
        r = replay(BOT1, market([FLAT, (1975, 1976, 1974)], {0: BUY}))
        self.assertAlmostEqual(r.trades[0].exit, 1975)

    def test_friday_close(self):
        m = market([FLAT, (2003, 2004, 2002)], {0: BUY}, start="2026-01-09 19:59")     # a Friday
        self.assertAlmostEqual(replay(BOT3, m).trades[0].exit, 2003)
        self.assertEqual(replay(BOT3, m).trades[0].time.hour, 20)

    def test_no_new_trade_late_on_friday_or_at_a_wide_spread(self):
        self.assertEqual(replay(BOT1, market([FLAT], {0: BUY}, start="2026-01-09 18:00")).trades, [])
        wide = replay(BOT1, market([(2000, 2040, 1999)], {0: BUY}, spread=0.61))
        self.assertEqual((wide.trades, wide.skipped), ([], 0))

    def test_bot2_moves_the_stop_behind_the_price(self):
        # 1R is 20. At a bid of 2025 the stop goes to break-even, the ask paid at entry.
        r = replay(BOT2, market([(2000, 2025, 1999), (2010, 2011, 1998)], {0: BUY}))
        self.assertAlmostEqual(r.trades[0].exit, 2000.20)


class Size(unittest.TestCase):
    def test_lot_size_from_risk(self):
        self.assertAlmostEqual(lot_size(BOT1, 1000, 6), 0.03)       # 20 of risk / 600 per lot
        self.assertAlmostEqual(lot_size(BOT2, 1000, 3), 0.03)       # 10 / 300
        self.assertAlmostEqual(lot_size(BOT3, 1000, 7), 0.02)       # 15 / 700
        self.assertAlmostEqual(lot_size(BOT1, 100000, 6), 0.05)     # the cap
        self.assertAlmostEqual(lot_size(BOT2, 100000, 5), 2.00)     # bot 2 has no cap of its own

    def test_a_stop_too_wide_is_skipped(self):
        self.assertEqual(lot_size(BOT1, 1000, 20.01), 0)            # 0.01 lot would risk more than 2%
        self.assertEqual(lot_size(BOT3, 1000, 15.01), 0)
        self.assertAlmostEqual(lot_size(BOT2, 1000, 20), 0.01)      # bot 2 accepts up to 2%
        self.assertEqual(lot_size(BOT2, 1000, 20.01), 0)
        wide = BUY._replace(atr=14)                                 # bot 1: stop 21 away
        r = replay(BOT1, market([(2000, 2050, 1999)], {0: wide}))
        self.assertEqual((r.trades, r.skipped, r.end_balance), ([], 1, 1000))


class Brakes(unittest.TestCase):
    def test_the_daily_brake_closes_the_trade_and_stops_the_day(self):
        # ATR 3: stop 4.5 away, 0.04 lot, so a stopped buy loses 18 of 1,000. The daily floor is 960.
        small = BUY._replace(atr=3)
        r = replay(BOT1, market([(2000, 2001, 1990)] * 2 + [(2000, 2001, 1999.5)], {i: small for i in range(3)}))
        self.assertEqual([round(t.profit, 2) for t in r.trades], [-18.0, -18.0])
        # the third trade is still open: 964 + 0.04 lot x (1999.50 - 2000.20) is above the floor
        third = market([(2000, 2001, 1990)] * 2 + [(2000, 2001, 1999.5), (1999.5, 1999.8, 1997)],
                       {i: small for i in range(3)})
        r = replay(BOT1, third)
        self.assertAlmostEqual(r.trades[-1].profit, -4.0)   # cut at the floor, not at the stop 4.5 away
        self.assertAlmostEqual(r.trades[-1].exit, 1999.2)
        self.assertAlmostEqual(r.end_balance, 960.0)
        self.assertIsNone(r.switched_off)
        third.signals[4] = small                            # and nothing more that day
        for column, value in zip((third.open, third.high, third.low, third.spread), (2000, 2001, 1999, 0.2)):
            column.append(float(value))
        third.times = pd.date_range(third.times[0], periods=5, freq="min")
        self.assertEqual(len(replay(BOT1, third).trades), 3)

    def test_the_next_day_starts_again(self):
        first = [(2000, 2001, 1990)] * 4
        small = BUY._replace(atr=3)
        times = pd.date_range("2026-01-05 10:00", periods=4, freq="min").append(
            pd.date_range("2026-01-06 10:00", periods=1, freq="min"))
        m = market(first + [FLAT], {i: small for i in range(5)})
        m.times = times
        r = replay(BOT1, m)
        self.assertEqual(len(r.trades), 3)                  # minute 3 is refused
        m.low[4] = 1990.0
        self.assertEqual(len(replay(BOT1, m).trades), 4)    # the new day is not

    def test_the_drawdown_brake_switches_the_bot_off_for_good(self):
        # one buy a day, every one stopped
        times = pd.date_range("2026-01-05 10:00", periods=15, freq="D")
        times = times[times.weekday < 5]
        m = market([(2000, 2001, 1990)] * len(times), {i: BUY._replace(atr=3) for i in range(len(times))})
        m.times = times
        r = replay(BOT1, m)
        self.assertIsNotNone(r.switched_off)
        self.assertLessEqual(r.end_balance, 850.0 + 0.01)
        self.assertLess(len(r.trades), len(times))
        self.assertEqual(r.switched_off, str(r.trades[-1].time.date()))
        free = replay(BOT1, m, brakes=False)
        self.assertEqual((len(free.trades), free.switched_off), (len(times), None))


class Bars(unittest.TestCase):
    @staticmethod
    def minutes(days=60, seed=7):
        t = pd.date_range("2026-01-01", periods=days * 1440, freq="min")
        t = t[t.weekday < 5]
        rng = np.random.default_rng(seed)
        close = 2000 + np.cumsum(rng.normal(0, 0.6, len(t)))
        open_ = np.r_[2000, close[:-1]]
        return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) + 0.3,
                             "low": np.minimum(open_, close) - 0.3, "close": close, "spread": 0.2}, index=t)

    def test_no_value_comes_from_the_future(self):
        b = self.minutes(12)
        m = prepare(b)
        cut = list(m.signals)[-200]
        changed = b.copy()
        changed.iloc[cut:, :4] += 500
        again = prepare(changed)
        self.assertEqual(m.signals[cut], again.signals[cut])
        at = b.index[cut]
        closed = b[b.index < at].resample("15min").agg({"high": "max", "low": "min", "close": "last"}).dropna()
        self.assertAlmostEqual(m.signals[cut].close, closed.close.iloc[-1])
        self.assertAlmostEqual(m.signals[cut].high, closed.high.iloc[-21:-1].max())
        self.assertAlmostEqual(m.signals[cut].low, closed.low.iloc[-21:-1].min())

    def test_command_line_on_an_mt5_export(self):
        b = self.minutes(80)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "gold.csv")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n")
                for t, row in zip(b.index, b.itertuples()):
                    fh.write("%s\t%s\t%.3f\t%.3f\t%.3f\t%.3f\t10\t0\t200\n" % (
                        t.strftime("%Y.%m.%d"), t.strftime("%H:%M:%S"), row.open, row.high, row.low, row.close))
            out = io.StringIO()
            self.assertEqual(cli.main(["--csv", path, "--rule-alone"], out), 0)
        text = out.getvalue()
        self.assertIn("Median spread of the tested months 0.200", text)          # 200 points of 0.001
        self.assertEqual(text.count("Switched itself off in"), 3)
        self.assertIn("\n2026-02 ", text)
        self.assertNotIn("\n2026-01 ", text)                # the first month only warms up


class Files(unittest.TestCase):
    def test_the_settings_are_those_of_the_programs(self):
        names = {
            "risk": ("RiskPercent", "InpRiskPct"), "daily_loss": ("DailyLossPercent", "InpDailyLossPct"),
            "max_drawdown": ("MaxDDPercent", "InpMaxDDPct", "MaxDrawdownPct"),
            "max_trades_day": ("MaxTradesPerDay", "InpMaxTradesDay"),
            "breakout_bars": ("BreakoutBars", "InpBreakoutBars"), "stop_atr": ("ATRStopMult", "InpStopATR"),
            "reward_risk": ("RewardRisk", "InpRewardRisk"), "max_lots": ("MaxLots", "MaxLot"),
            "max_spread": ("MaxSpreadUSD", "MaxSpread"), "max_spread_atr": ("InpMaxSpreadATR",),
            "friday_close_hour": ("FridayCloseHour", "InpFridayClose"), "friday_stop_hour": ("FridayStopHour",),
            "min_lot_max_risk": ("InpMaxRiskPct",), "trail_atr": ("InpTrailATR",)}
        percent = {"risk", "daily_loss", "max_drawdown", "min_lot_max_risk"}
        for bot in BOTS:
            with open(os.path.join(ROOT, "bots", "ea%d.mq5" % bot.number), encoding="utf-8") as fh:
                inputs = dict(re.findall(r"^input\s+\w+\s+(\w+)\s*=\s*([\d.]+)", fh.read(), re.M))
            for ours, theirs in names.items():
                found = [float(inputs[n]) for n in theirs if n in inputs]
                if found:
                    expected = found[0] / 100 if ours in percent else found[0]
                    self.assertAlmostEqual(getattr(bot, ours), expected, msg="bot %d %s" % (bot.number, ours))

    def test_the_bot_files_are_as_published(self):
        with open(os.path.join(ROOT, "tests", "bots.sha256"), encoding="utf-8") as fh:
            for line in fh:
                digest, name = line.split()
                with open(os.path.join(ROOT, "bots", name), "rb") as bot:
                    self.assertEqual(hashlib.sha256(bot.read()).hexdigest(), digest, name)


MONTHS = ["20250801_20250831", "20250901_20251001", "20251001_20251031", "20251101_20251201",
          "20251201_20251231", "20260101_20260201", "20260201_20260301", "20260228_20260330",
          "20260330_20260429", "20260430_20260530", "20260530_20260629", "20260630_20260730",
          "20260701_20260801", "20260401_20260501"]


def private_bars():
    folder = os.environ.get("CLAUDE_BOTS_BARS", "")
    paths = [os.path.join(folder, "XAUUSDm_M1_v2_%s.pkl.gz" % m) for m in MONTHS]
    return paths if folder and all(map(os.path.isfile, paths)) else None


@unittest.skipUnless(private_bars(), "the bars of the published run are not here (CLAUDE_BOTS_BARS)")
class PublishedRun(unittest.TestCase):
    def test_all_33_starts_and_the_rule_alone(self):
        parts = []
        for path in private_bars():                 # our own cache files: never unpickle a stranger's
            with gzip.open(path, "rb") as fh:
                parts.append(pickle.load(fh))
        b = pd.concat(parts).sort_index()
        b = b[~b.index.duplicated()]
        b = b[b.index < "2026-08-01"].copy()
        b["spread"] = b["spread"] * 0.001           # points of XAUUSDm
        m = prepare(b)
        with open(os.path.join(ROOT, "results", "exness.json"), encoding="utf-8") as fh:
            published = json.load(fh)
        starts = dict(cli.starting_months(m.times))
        compared = 0
        for bot, expected in zip(BOTS, published["bots"]):
            self.assertEqual(bot.number, expected["bot"])
            self.assertEqual(list(starts), list(expected["as_written_from_each_month"]))
            for month, want in expected["as_written_from_each_month"].items():
                r = replay(bot, m, starts[month], published["start_balance"])
                where = "bot %d from %s" % (bot.number, month)
                self.assertAlmostEqual(r.end_balance, want["end_balance"], delta=0.005, msg=where)
                self.assertEqual(len(r.trades), want["trades"], where)
                self.assertEqual(r.switched_off, want["switched_off"], where)
                self.assertEqual(r.skipped, want["skipped_stop_too_wide"], where)
                compared += 1
            free = replay(bot, m, starts["2025-09"], published["start_balance"], brakes=False)
            self.assertEqual(cli.rule_alone(free), expected["rule_alone_001_lot"], "bot %d" % bot.number)
        self.assertEqual(compared, 33)


if __name__ == "__main__":
    unittest.main()

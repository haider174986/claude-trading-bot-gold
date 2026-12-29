"""The settings of the three programs, copied from the input lines of bots/ea1.mq5, ea2.mq5 and ea3.mq5.

tests/test_rules.py reads the .mq5 files and checks that the numbers here are the numbers there.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Bot:
    number: int
    risk: float                      # RiskPercent: share of the account lost if the stop is hit
    max_lots: float | None           # MaxLots / MaxLot: hard cap on the position size
    min_lot_max_risk: float          # ea2 InpMaxRiskPct: 0.01 lot is still traded up to this risk
    stop_atr: float                  # stop distance = ATR(14) of M15 times this
    reward_risk: float               # target distance = stop distance times this
    daily_loss: float                # DailyLossPercent: close and stop until tomorrow
    max_drawdown: float              # MaxDDPercent: close and switch off for good
    max_trades_day: int | None
    breakout_bars: int               # M15 bars whose high and low must be broken
    first_hour: int                  # entries from this server hour ...
    end_hour: int                    # ... up to, but not including, this one
    friday_stop_hour: int            # no new trade on Friday from this hour
    friday_close_hour: int           # close everything on Friday from this hour
    max_spread: float | None         # fixed spread limit, a price
    max_spread_atr: float | None     # or: spread limit as a share of the ATR
    trail_atr: float | None          # ea2 InpTrailATR: break-even at 1R, then trail this far behind
    trend: str                       # "ema50/200" or "close/ema200", both on the last closed H1 bar


BOT1 = Bot(number=1, risk=0.02, max_lots=0.05, min_lot_max_risk=0.0, stop_atr=1.5, reward_risk=2.0,
           daily_loss=0.04, max_drawdown=0.15, max_trades_day=3, breakout_bars=20,
           first_hour=1, end_hour=23,                    # ea1: not in the hours 23 and 0 (rollover)
           friday_stop_hour=18, friday_close_hour=21,
           max_spread=0.60, max_spread_atr=None, trail_atr=None, trend="ema50/200")

BOT2 = Bot(number=2, risk=0.01, max_lots=None, min_lot_max_risk=0.02, stop_atr=2.0, reward_risk=2.0,
           daily_loss=0.03, max_drawdown=0.15, max_trades_day=3, breakout_bars=20,
           first_hour=1, end_hour=23,
           friday_stop_hour=20, friday_close_hour=20,
           max_spread=None, max_spread_atr=0.10, trail_atr=2.5, trend="ema50/200")

BOT3 = Bot(number=3, risk=0.015, max_lots=0.05, min_lot_max_risk=0.0, stop_atr=1.5, reward_risk=2.0,
           daily_loss=0.04, max_drawdown=0.15, max_trades_day=None, breakout_bars=20,
           first_hour=0, end_hour=24,                    # ea3 has no hour filter and no trade limit
           friday_stop_hour=20, friday_close_hour=20,
           max_spread=0.60, max_spread_atr=None, trail_atr=None, trend="close/ema200")

BOTS = (BOT1, BOT2, BOT3)

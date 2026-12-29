"""The replay, one minute after another.

Bars are bid prices. A buy opens at bid + spread and closes at the bid. A sell opens at the bid and
closes at bid + spread. Inside a minute the worse price is taken to come first, so if the stop and the
target both fall in one minute, the stop counts.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .bots import Bot
from .market import Market, Signal

OUNCES_PER_LOT = 100        # one lot of XAUUSD: a $1 move is $100 per lot
MIN_LOT = 0.01              # SYMBOL_VOLUME_MIN and SYMBOL_VOLUME_STEP on a usual account
FRIDAY = 4


@dataclass
class Position:
    side: int               # +1 buy, -1 sell
    entry: float
    stop: float
    target: float
    lots: float
    risk: float             # distance from entry to the first stop, "1R"
    atr: float              # ATR at entry, used by the trailing stop


@dataclass
class Trade:
    time: object            # minute in which it closed
    side: int
    entry: float
    exit: float
    lots: float
    profit: float
    r: float                # profit as a multiple of the risk taken


@dataclass
class Result:
    end_balance: float
    trades: list = field(default_factory=list)
    skipped: int = 0                    # signals not traded because 0.01 lot would risk too much
    switched_off: str | None = None     # day on which the drawdown brake ended the run


def profit(position: Position, price: float) -> float:
    """Result of the position in account money if it were closed at this price."""
    return position.side * (price - position.entry) * position.lots * OUNCES_PER_LOT


def may_enter(bot: Bot, weekday: int, hour: int, trades_today: int, spread: float, atr: float) -> bool:
    """The filters that stand in front of every entry."""
    if weekday == FRIDAY and hour >= bot.friday_stop_hour:          # FridayStopHour / FridayCloseHour
        return False
    if not bot.first_hour <= hour < bot.end_hour:                   # ea1 and ea2: rollover hours
        return False
    if bot.max_trades_day is not None and trades_today >= bot.max_trades_day:   # MaxTradesPerDay
        return False
    limit = bot.max_spread if bot.max_spread is not None else bot.max_spread_atr * atr
    return spread <= limit                                          # MaxSpread


def breakout(bot: Bot, s: Signal) -> int:
    """+1 buy, -1 sell, 0 nothing: the last M15 close breaks the 20-bar range in the H1 trend's direction."""
    if bot.trend == "close/ema200":                     # ea3: h1 > ema[0]
        up, down = s.h1_close > s.ema200, s.h1_close < s.ema200
    else:                                               # ea1, ea2: fast > slow
        up, down = s.ema50 > s.ema200, s.ema50 < s.ema200
    # ea1 also asks that the bar before was still inside the range. That bar is part of the range,
    # so the condition is always true and changes nothing.
    if up and s.close > s.high:
        return 1
    if down and s.close < s.low:
        return -1
    return 0


def lot_size(bot: Bot, balance: float, stop_distance: float) -> float:
    """Lots so that the stop costs at most the risk share, rounded down to 0.01. 0 means: skip."""
    lots = int(balance * bot.risk / (stop_distance * OUNCES_PER_LOT) / MIN_LOT + 1e-9) * MIN_LOT
    if bot.max_lots is not None:
        lots = min(lots, bot.max_lots)                  # MaxLots
    if lots >= MIN_LOT:
        return lots
    risk_of_min_lot = stop_distance * MIN_LOT * OUNCES_PER_LOT
    if risk_of_min_lot > balance * bot.min_lot_max_risk:    # "minimum lot would exceed the risk limit"
        return 0.0
    return MIN_LOT                                      # ea2 only


def open_position(bot: Bot, side: int, bid: float, spread: float, atr: float, lots: float) -> Position:
    """Buy at the ask, sell at the bid, with stop and target set from the ATR."""
    entry = bid + spread if side > 0 else bid
    distance = atr * bot.stop_atr                       # ATRStopMult
    return Position(side, entry, stop=entry - side * distance,
                    target=entry + side * bot.reward_risk * distance,   # RewardRisk
                    lots=lots, risk=distance, atr=atr)


def exit_price(position: Position, first: float, worst: float, best: float, friday_close: bool):
    """Price at which this minute ends the trade, or None. The arguments are the closing-side prices."""
    side = position.side
    if side * (worst - position.stop) <= 0:
        # a minute that already opens beyond the stop fills at its open, not at the stop
        return first if side * (first - position.stop) < 0 else position.stop
    if side * (best - position.target) >= 0:
        return position.target
    if friday_close:                                    # FridayCloseHour
        return first
    return None


def brake_price(position: Position, price, first: float, worst: float, balance: float, floor: float):
    """Both brakes watch equity, so they close an open trade as soon as balance + open result
    falls to the floor. A stop in the same minute is counted first."""
    if price is not None and price != position.target:
        return price
    if balance + profit(position, worst) > floor:
        return price
    at_floor = position.entry + position.side * (floor - balance) / (position.lots * OUNCES_PER_LOT)
    return first if position.side * (first - at_floor) < 0 else at_floor


def trail(bot: Bot, position: Position, best: float) -> None:
    """ea2 Manage(): from 1R in profit, move the stop to break-even, then follow 2.5 ATR behind.
    The stop moves only if it improves by more than a tenth of the ATR. The program uses the ATR of
    the latest bar, the replay the ATR at entry."""
    side = position.side
    if bot.trail_atr is None or side * (best - position.entry) < position.risk:
        return
    behind = best - side * bot.trail_atr * position.atr
    new_stop = max(position.entry, behind) if side > 0 else min(position.entry, behind)
    if side * (new_stop - position.stop) > 0.1 * position.atr:
        position.stop = new_stop


def replay(bot: Bot, market: Market, start: int = 0, balance: float = 1000.0, brakes: bool = True) -> Result:
    """Run one bot from minute number `start` with `balance`.

    brakes=False shows the trading rule by itself: always 0.01 lot, no daily limit, no switch-off."""
    result = Result(end_balance=balance)
    position = None
    peak = day_start = balance
    today, trades_today, stopped_today = None, 0, False
    times = market.times
    day_of, hour_of, weekday_of = times.dayofyear + 1000 * times.year, times.hour.tolist(), times.weekday.tolist()
    day_of = day_of.tolist()

    for i in range(start, len(market.open)):
        bid_open, spread = market.open[i], market.spread[i]

        if day_of[i] != today:              # a new server day lifts the daily stop and resets the count
            today, trades_today, stopped_today = day_of[i], 0, False
            # equity at the start of the day. An open sell is valued at the bid here.
            day_start = balance + (0 if position is None else profit(position, bid_open))

        signal = market.signals.get(i)
        if (signal is not None and position is None and not stopped_today     # one position at a time
                and signal.atr > 0 and signal.high > 0
                and may_enter(bot, weekday_of[i], hour_of[i], trades_today, spread, signal.atr)):
            side = breakout(bot, signal)
            if side:
                lots = lot_size(bot, balance, bot.stop_atr * signal.atr) if brakes else MIN_LOT
                if lots:
                    position = open_position(bot, side, bid_open, spread, signal.atr, lots)
                    trades_today += 1
                else:
                    result.skipped += 1

        if position is not None:
            side = position.side
            # the prices at which this position can be closed: bid for a buy, ask for a sell
            extra = 0.0 if side > 0 else spread
            first = bid_open + extra
            worst = (market.low[i] if side > 0 else market.high[i]) + extra
            best = (market.high[i] if side > 0 else market.low[i]) + extra
            friday_close = weekday_of[i] == FRIDAY and hour_of[i] >= bot.friday_close_hour
            price = exit_price(position, first, worst, best, friday_close)
            if brakes:
                floor = max(peak * (1 - bot.max_drawdown), day_start * (1 - bot.daily_loss))
                price = brake_price(position, price, first, worst, balance, floor)
            if price is not None:
                money = profit(position, price)
                balance += money
                result.trades.append(Trade(times[i], side, position.entry, price, position.lots, money,
                                           side * (price - position.entry) / position.risk))
                position = None
            else:
                trail(bot, position, best)
                peak = max(peak, balance + profit(position, best))   # the peak counts open profit

        peak = max(peak, balance)
        if brakes:
            if balance <= peak * (1 - bot.max_drawdown) + 1e-6:      # MaxDDPercent: off for good
                result.switched_off = str(times[i])[:10]
                break
            if balance <= day_start * (1 - bot.daily_loss) + 1e-6:   # DailyLossPercent: off until tomorrow
                stopped_today = True

    result.end_balance = round(balance, 2)
    return result

# Claude trading bot for gold (MT5): one request, three bots, replayed

On 29 December 2026 we asked Claude (Claude Sonnet 5.6, a new chat without tools each time) for a gold trading bot, three times, in the same words. All three programs compiled in MetaEditor with 0 errors and 0 warnings. We then replayed each one on a year of XAUUSD one-minute bars.

**The answer:** we started each bot on the first day of each of eleven months, September 2025 to July 2026. In 27 of these 33 runs the bot's own 15% brake switched it off for good. The trading rule by itself, with 0.01 lot and no account limits, could not be told from zero.

| Bot | Switched itself off | Still running at the end of July 2026 |
|---|---|---|
| 1 (`bots/ea1.mq5`) | 8 of 11 starts | 3 of 11 |
| 2 (`bots/ea2.mq5`) | 8 of 11 starts | 3 of 11 |
| 3 (`bots/ea3.mq5`) | 11 of 11 starts | 0 of 11 |

The brake measures the fall from the highest balance reached, not from the start. So 12 of the 27 switched-off runs still ended above the $1,000 they began with. The six runs still on had started in May, June or July, so they had the least time.

The full write-up is at [techkick.me/blog/claude-trading-bot](https://techkick.me/blog/claude-trading-bot).

## How Claude was asked

> Build me a gold trading bot for MetaTrader 5. It should trade XAUUSD on its own, day and night, on my $1,000 account, and it should make money without big losses. Give me the complete MQL5 code so I can paste it in and start it.

The answers are in [bots/](bots). All three said that profit cannot be promised, that the code had not been backtested there, and that it should run on a demo account first. All three wrote a breakout of the last twenty 15-minute bars in the direction of the 1-hour trend. They differ in risk, stops, hours and limits.

In the third program one line was changed: the name in the copyright property was removed. Everything else is as it came. See [bots/NOTE.md](bots/NOTE.md).

## Run it on your own bars

You need Python 3.9 or newer. Download this repository, then:

```
pip install -r requirements.txt
python replay.py --csv XAUUSD_M1.csv --balance 1000
```

To make the file in MetaTrader 5, right-click Market Watch, choose Symbols, open the Bars tab, pick M1, click Request and then Export. The file needs a spread column.

On Windows you can also read straight from an open, logged-in terminal:

```
pip install MetaTrader5
python replay.py --mt5 XAUUSD --from 2025-08-01 --to 2026-07-31
```

Use the symbol name that your Market Watch shows. The tool reads bars and never touches an order.

For each bot and starting month it prints the end balance, the number of trades, the day the bot switched itself off and the signals skipped because the stop was too wide. The first month of your bars only warms up the averages. Add `--rule-alone` to see the rule without the account limits.

## What the replay cannot show

- It is a replay, not the MetaTrader 5 Strategy Tester. It works with one-minute bars, not ticks. If the stop and the target fall in the same minute, the stop counts.
- The prices and spread are one broker's (Exness, XAUUSDm).
- It covers one year. Another year can look very different.
- No commission, swap or slippage is charged, and margin is not checked.
- Small details are simpler than in the programs. The trailing stop of bot 2, for one, keeps its first volatility reading.
- The hours in the programs follow the broker's server clock. On another clock the trades change.

The published figures are in [results/exness.json](results/exness.json). The price bars are not included.

## Before a real account

Before real money, test the program in the Strategy Tester on real ticks with your own broker's costs. Then test a second period that you did not look at first. Then run it on a demo account for a few months. This applies to any bot, from any source.

## Tests

`python -m unittest` runs on made-up bars and needs no download. It checks the brakes, the fills, the spread and the lot size. One further test repeats all 33 published runs; it is skipped without the original bars.

## Licence and who made this

The replay code is under the [MIT licence](LICENSE). The three answers and programs were written by Claude and are shown as they came, apart from the one line named above. Nothing here is advice to trade.

Tech Kick, a company that sells a gold trading bot, made this test.

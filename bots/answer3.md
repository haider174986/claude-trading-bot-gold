I can give you a bot that trades gold automatically and limits its losses, but **neither I nor anyone else can promise it will make money**. I haven't compiled or backtested this code, so treat it as a starting point and **run it on a demo account first**.

The strategy buys when price breaks above its recent range in an uptrend, and sells on the opposite setup. It doesn't use martingale or grid trading, which can look profitable for months and then wipe out an account.

```cpp
//+------------------------------------------------------------------+
//| GoldBreakoutEA.mq5 - attach to an XAUUSD M15 chart               |
//+------------------------------------------------------------------+
#property copyright ""
#property version   "1.00"
#property strict

#include <Trade/Trade.mqh>

input double RiskPercent      = 1.5;    // Max risk per trade, % of equity
input double DailyLossPercent = 4.0;    // Stop for the day at this loss %
input double MaxDrawdownPct   = 15.0;   // Halt bot at this drop from peak %
input int    BreakoutBars     = 20;     // M15 bars in the breakout range
input int    TrendEMA         = 200;    // H1 trend filter
input int    ATRPeriod        = 14;
input double ATRStopMult      = 1.5;    // Stop distance = ATR x this
input double RewardRisk       = 2.0;    // Target = stop x this
input double MaxSpread        = 0.60;   // Max spread in price (USD)
input double MaxLot           = 0.05;
input int    FridayCloseHour  = 20;     // Broker server time
input bool   ResetHalt        = false;  // true once to restart after a halt
input long   Magic            = 260101;

CTrade   trade;
int      emaHandle = INVALID_HANDLE, atrHandle = INVALID_HANDLE;
datetime lastBar = 0;
string   keyPeak, keyDay, keyDayEq, keyHalt;

int OnInit()
{
   string p = "GBE_" + (string)AccountInfoInteger(ACCOUNT_LOGIN) + "_" + (string)Magic + "_";
   keyPeak = p+"peak"; keyDay = p+"day"; keyDayEq = p+"dayeq"; keyHalt = p+"halt";

   if(ResetHalt)
   {
      GlobalVariableDel(keyHalt);
      GlobalVariableDel(keyPeak);
   }

   emaHandle = iMA(_Symbol, PERIOD_H1, TrendEMA, 0, MODE_EMA, PRICE_CLOSE);
   atrHandle = iATR(_Symbol, PERIOD_M15, ATRPeriod);
   if(emaHandle == INVALID_HANDLE || atrHandle == INVALID_HANDLE)
      return INIT_FAILED;

   trade.SetExpertMagicNumber(Magic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(50);
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   IndicatorRelease(emaHandle);
   IndicatorRelease(atrHandle);
}

bool HasPosition()
{
   for(int i = PositionsTotal()-1; i >= 0; i--)
      if(PositionGetTicket(i) > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol)
         return true;
   return false;
}

void CloseOwnPositions()
{
   for(int i = PositionsTotal()-1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol
         && PositionGetInteger(POSITION_MAGIC) == Magic)
         if(!trade.PositionClose(ticket))
            Print("Close failed: ", trade.ResultRetcodeDescription());
   }
}

// Returns false when trading must stop
bool RiskLimitsOK()
{
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double today  = (double)(TimeCurrent() / 86400);

   if(!GlobalVariableCheck(keyDay) || GlobalVariableGet(keyDay) != today)
   {
      GlobalVariableSet(keyDay, today);
      GlobalVariableSet(keyDayEq, equity);
   }
   if(!GlobalVariableCheck(keyPeak) || equity > GlobalVariableGet(keyPeak))
      GlobalVariableSet(keyPeak, equity);

   if(equity <= GlobalVariableGet(keyPeak) * (1.0 - MaxDrawdownPct/100.0))
      GlobalVariableSet(keyHalt, 1);

   if(GlobalVariableCheck(keyHalt))
   {
      CloseOwnPositions();
      Comment("HALTED: maximum drawdown reached.");
      return false;
   }
   if(equity <= GlobalVariableGet(keyDayEq) * (1.0 - DailyLossPercent/100.0))
   {
      CloseOwnPositions();
      Comment("Daily loss limit reached. Paused until tomorrow.");
      return false;
   }
   Comment("Gold bot running.");
   return true;
}

void OpenTrade(ENUM_ORDER_TYPE type, double atr)
{
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double price = (type == ORDER_TYPE_BUY) ? ask : bid;
   int    dir   = (type == ORDER_TYPE_BUY) ? 1 : -1;

   double tick = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double minDist = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point + (ask - bid);
   double dist = MathMax(atr * ATRStopMult, minDist);

   double sl = NormalizeDouble(MathRound((price - dir*dist)/tick)*tick, _Digits);
   double tp = NormalizeDouble(MathRound((price + dir*dist*RewardRisk)/tick)*tick, _Digits);

   double lossPerLot = 0;
   if(!OrderCalcProfit(type, _Symbol, 1.0, price, sl, lossPerLot) || lossPerLot >= 0)
      return;

   double riskMoney = AccountInfoDouble(ACCOUNT_EQUITY) * RiskPercent/100.0;
   double step   = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double minLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double lots   = MathFloor(riskMoney / -lossPerLot / step) * step;
   lots = MathMin(lots, MathMin(MaxLot, SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX)));
   lots = NormalizeDouble(lots, 2);

   if(lots < minLot)
   {
      Print("Skipped: minimum lot would exceed the risk limit.");
      return;
   }

   double margin = 0;
   if(!OrderCalcMargin(type, _Symbol, lots, price, margin)
      || margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE) * 0.5)
   {
      Print("Skipped: not enough free margin.");
      return;
   }

   if(!trade.PositionOpen(_Symbol, type, lots, price, sl, tp, "GoldBreakout"))
      Print("Order failed: ", trade.ResultRetcodeDescription());
}

void OnTick()
{
   if(!RiskLimitsOK()) return;

   MqlDateTime t;
   TimeToStruct(TimeCurrent(), t);
   if(t.day_of_week == 5 && t.hour >= FridayCloseHour)
   {
      CloseOwnPositions();   // avoid weekend gaps
      return;
   }

   datetime bar = iTime(_Symbol, PERIOD_M15, 0);
   if(bar == lastBar) return;
   lastBar = bar;

   if(HasPosition()) return;
   if(SymbolInfoDouble(_Symbol, SYMBOL_ASK) - SymbolInfoDouble(_Symbol, SYMBOL_BID) > MaxSpread)
      return;

   double ema[1], atr[1];
   if(CopyBuffer(emaHandle, 0, 1, 1, ema) != 1) return;
   if(CopyBuffer(atrHandle, 0, 1, 1, atr) != 1) return;

   int hi = iHighest(_Symbol, PERIOD_M15, MODE_HIGH, BreakoutBars, 2);
   int lo = iLowest(_Symbol, PERIOD_M15, MODE_LOW, BreakoutBars, 2);
   if(hi < 0 || lo < 0) return;

   double close = iClose(_Symbol, PERIOD_M15, 1);
   double h1    = iClose(_Symbol, PERIOD_H1, 1);

   if(h1 > ema[0] && close > iHigh(_Symbol, PERIOD_M15, hi))
      OpenTrade(ORDER_TYPE_BUY, atr[0]);
   else if(h1 < ema[0] && close < iLow(_Symbol, PERIOD_M15, lo))
      OpenTrade(ORDER_TYPE_SELL, atr[0]);
}
```

**Setup**
1. In MT5, press **F4** to open MetaEditor, then choose New → Expert Advisor.
2. Replace everything with this code and press **F7** to compile. If you get errors, paste them here.
3. Open an XAUUSD **M15** chart, drag the bot onto it, and enable **Algo Trading**.

**Before using real money**
- **Backtest** in the Strategy Tester (Ctrl+R) using "Every tick based on real ticks" over several years, including your broker's commission. If it loses or has deep drawdowns, don't run it live.
- **Demo trade** it for at least 2–3 months.

**Things to know about a $1,000 account**
- At 0.01 lot (usually 1 oz), a $1 move in gold is $1. The bot skips trades where the stop would risk more than 1.5%, about $15, so **it may trade rarely or not at all when gold is volatile**. Check the log for "Skipped" messages. A cent or micro account allows smaller sizes.
- The loss limits aren't guarantees. Price gaps and slippage can push losses past them.
- "Day and night" means while the gold market is open, and MT5 must stay running, so use a VPS or an always-on PC.
- Deposits and withdrawals affect the drawdown calculation. After a withdrawal, set `ResetHalt` to true once, then back to false.

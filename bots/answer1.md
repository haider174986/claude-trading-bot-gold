Here is a complete Expert Advisor with strict loss limits. **No bot can promise profit without big losses**, and I haven't compiled or backtested this one here, so run it on a demo account first.

**Strategy:** it trades 15-minute breakouts in the direction of the 1-hour trend. Every trade has a stop loss and a take profit at twice the stop distance.

```mql5
//+------------------------------------------------------------------+
//| GoldBreakoutEA.mq5 - attach to an XAUUSD chart                   |
//+------------------------------------------------------------------+
#property strict
#property version "1.00"
#include <Trade/Trade.mqh>

input double RiskPercent      = 2.0;   // Max risk per trade, % of equity
input double MaxLots          = 0.05;  // Hard lot cap
input double DailyLossPercent = 4.0;   // Stop for the day at this loss
input double MaxDDPercent     = 15.0;  // Stop completely at this drawdown
input int    MaxTradesPerDay  = 3;
input int    BreakoutBars     = 20;
input double ATRStopMult      = 1.5;
input double RewardRisk       = 2.0;
input double MaxSpreadUSD     = 0.60;  // Max spread in price units
input int    FridayStopHour   = 18;    // Server time: no new trades
input int    FridayCloseHour  = 21;    // Server time: close positions
input bool   ResetHalt        = false; // true once to clear a halt
input long   Magic            = 26122901;

CTrade   trade;
int      hFast, hSlow, hATR;
datetime lastBar = 0;
string   key;

int OnInit()
{
   hFast = iMA(_Symbol, PERIOD_H1, 50, 0, MODE_EMA, PRICE_CLOSE);
   hSlow = iMA(_Symbol, PERIOD_H1, 200, 0, MODE_EMA, PRICE_CLOSE);
   hATR  = iATR(_Symbol, PERIOD_M15, 14);
   if(hFast == INVALID_HANDLE || hSlow == INVALID_HANDLE || hATR == INVALID_HANDLE)
      return INIT_FAILED;

   trade.SetExpertMagicNumber(Magic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(50);

   key = "GB_" + (string)AccountInfoInteger(ACCOUNT_LOGIN) + "_" + (string)Magic + "_";
   if(ResetHalt)
   {
      GlobalVariableDel(key + "halt");
      GlobalVariableDel(key + "peak");
   }
   EventSetTimer(5);
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   IndicatorRelease(hFast);
   IndicatorRelease(hSlow);
   IndicatorRelease(hATR);
}

void CloseAll()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if(PositionGetInteger(POSITION_MAGIC) != Magic) continue;
      if(!trade.PositionClose(ticket))
         Print("Close failed: ", trade.ResultRetcodeDescription());
   }
}

// Returns false when trading must stop
bool RiskOK()
{
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(equity <= 0) return false;

   double today = (double)(TimeCurrent() / 86400);

   if(!GlobalVariableCheck(key + "peak") || equity > GlobalVariableGet(key + "peak"))
      GlobalVariableSet(key + "peak", equity);

   if(!GlobalVariableCheck(key + "day") || GlobalVariableGet(key + "day") != today)
   {
      GlobalVariableSet(key + "day", today);
      GlobalVariableSet(key + "start", equity);
   }

   if(equity <= GlobalVariableGet(key + "peak") * (1.0 - MaxDDPercent / 100.0))
      GlobalVariableSet(key + "halt", 1);

   if(equity <= GlobalVariableGet(key + "start") * (1.0 - DailyLossPercent / 100.0))
      GlobalVariableSet(key + "lock", today);

   if(GlobalVariableCheck(key + "halt"))
   {
      CloseAll();
      Comment("HALTED: max drawdown reached");
      return false;
   }
   if(GlobalVariableCheck(key + "lock") && GlobalVariableGet(key + "lock") == today)
   {
      CloseAll();
      Comment("Daily loss limit reached. Resumes next day.");
      return false;
   }
   Comment("Gold bot running");
   return true;
}

int TradesToday()
{
   datetime dayStart = (datetime)((TimeCurrent() / 86400) * 86400);
   if(!HistorySelect(dayStart, TimeCurrent() + 60)) return MaxTradesPerDay;
   int n = 0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
   {
      ulong d = HistoryDealGetTicket(i);
      if(HistoryDealGetString(d, DEAL_SYMBOL) == _Symbol &&
         HistoryDealGetInteger(d, DEAL_MAGIC) == Magic &&
         HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN)
         n++;
   }
   return n;
}

void OpenTrade(ENUM_ORDER_TYPE type, double atr)
{
   bool buy = (type == ORDER_TYPE_BUY);
   double price = SymbolInfoDouble(_Symbol, buy ? SYMBOL_ASK : SYMBOL_BID);
   double tick  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double dist  = atr * ATRStopMult;
   double minDist = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point
                    + MaxSpreadUSD;
   if(tick <= 0 || dist <= minDist) return;

   double sl = buy ? price - dist : price + dist;
   double tp = buy ? price + dist * RewardRisk : price - dist * RewardRisk;
   sl = NormalizeDouble(MathRound(sl / tick) * tick, _Digits);
   tp = NormalizeDouble(MathRound(tp / tick) * tick, _Digits);

   double pl = 0;
   if(!OrderCalcProfit(type, _Symbol, 1.0, price, sl, pl) || pl >= 0) return;

   double riskMoney = AccountInfoDouble(ACCOUNT_EQUITY) * RiskPercent / 100.0;
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double minL = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double lots = MathFloor(riskMoney / -pl / step) * step;
   lots = MathMin(lots, MaxLots);
   lots = NormalizeDouble(lots, 8);

   if(lots < minL)
   {
      Print("Skipped: minimum lot would exceed the risk limit. Stop = ", dist);
      return;
   }

   double margin = 0;
   if(!OrderCalcMargin(type, _Symbol, lots, price, margin) ||
      margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE) * 0.5) return;

   bool ok = buy ? trade.Buy(lots, _Symbol, price, sl, tp)
                 : trade.Sell(lots, _Symbol, price, sl, tp);
   if(!ok || trade.ResultRetcode() != TRADE_RETCODE_DONE)
      Print("Order result: ", trade.ResultRetcodeDescription());
}

void CheckEntry()
{
   datetime bar = iTime(_Symbol, PERIOD_M15, 0);
   if(bar == 0 || bar == lastBar) return;

   double fast[1], slow[1], atr[1], high[], low[];
   if(CopyBuffer(hFast, 0, 1, 1, fast) != 1) return;
   if(CopyBuffer(hSlow, 0, 1, 1, slow) != 1) return;
   if(CopyBuffer(hATR, 0, 1, 1, atr) != 1) return;
   if(CopyHigh(_Symbol, PERIOD_M15, 2, BreakoutBars, high) != BreakoutBars) return;
   if(CopyLow(_Symbol, PERIOD_M15, 2, BreakoutBars, low) != BreakoutBars) return;
   lastBar = bar;

   // Act only near the start of a bar
   if(TimeCurrent() - bar > 60) return;

   MqlDateTime t;
   TimeToStruct(TimeCurrent(), t);
   if(t.hour == 23 || t.hour == 0) return; // rollover, wide spreads
   if(t.day_of_week == 5 && t.hour >= FridayStopHour) return;

   if(PositionSelect(_Symbol)) return;     // one gold position at a time
   if(TradesToday() >= MaxTradesPerDay) return;

   double spread = SymbolInfoDouble(_Symbol, SYMBOL_ASK) -
                   SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(spread > MaxSpreadUSD) return;

   double close1 = iClose(_Symbol, PERIOD_M15, 1);
   double prev   = iClose(_Symbol, PERIOD_M15, 2);
   double hh = high[ArrayMaximum(high)];
   double ll = low[ArrayMinimum(low)];

   if(fast[0] > slow[0] && close1 > hh && prev <= hh)
      OpenTrade(ORDER_TYPE_BUY, atr[0]);
   else if(fast[0] < slow[0] && close1 < ll && prev >= ll)
      OpenTrade(ORDER_TYPE_SELL, atr[0]);
}

void Run()
{
   if(!RiskOK()) return;

   MqlDateTime t;
   TimeToStruct(TimeCurrent(), t);
   if(t.day_of_week == 5 && t.hour >= FridayCloseHour)
   {
      CloseAll();
      return;
   }
   CheckEntry();
}

void OnTick()  { Run(); }
void OnTimer() { Run(); }
```

**Setup**
1. In MT5, press F4 to open MetaEditor, then create a new Expert Advisor named `GoldBreakoutEA`.
2. Replace its contents with this code and press F7. If you get errors, paste them here.
3. Test it in the Strategy Tester (Ctrl+R) on M15, using "Every tick based on real ticks" over at least 2–3 years.
4. If the results hold up after spread and commission, run it on demo for a few months.
5. To start it, drag it onto an XAUUSD M15 chart and enable Algo Trading. Keep MT5 running on an always-on PC or VPS.

**Before risking your $1,000**
- **Small account:** 0.01 lot of gold usually gains or loses about $1 per $1 price move. At 2% risk ($20), the bot skips any trade needing a stop wider than about $20. In volatile periods it may rarely trade.
- **Limits are not guarantees:** price gaps and slippage can push losses past the 2%, 4% and 15% settings.
- **Dedicated account:** the drawdown limits watch total account equity, so don't mix in other trades. After a withdrawal, set `ResetHalt` to true once, then back to false.

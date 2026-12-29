Here is a complete Expert Advisor with strict loss controls. **No bot can promise profit without big losses, including this one.** I haven't compiled or backtested it here, so run it on a demo account before using your $1,000.

**Strategy:** on M15 it buys or sells 20-bar breakouts, only in the direction of the H1 trend (50/200 EMA). Every trade has a stop loss and take profit. There is no martingale or grid.

## The code

```mql5
//+------------------------------------------------------------------+
//| GoldGuard.mq5 - XAUUSD trend breakout with risk limits           |
//+------------------------------------------------------------------+
#property strict
#property version "1.00"
#include <Trade/Trade.mqh>

input group "Risk"
input double InpRiskPct       = 1.0;   // Target risk per trade, %
input double InpMaxRiskPct    = 2.0;   // Hard cap if minimum lot is used, %
input double InpDailyLossPct  = 3.0;   // Daily loss limit, %
input double InpMaxDDPct      = 15.0;  // Stop bot at this drawdown, %
input int    InpMaxTradesDay  = 3;
input bool   InpResetSafety   = false; // Reset drawdown halt (then set back to false)

input group "Strategy"
input int    InpBreakoutBars  = 20;
input int    InpFastEMA       = 50;    // H1
input int    InpSlowEMA       = 200;   // H1
input int    InpATRPeriod     = 14;    // M15
input double InpStopATR       = 2.0;
input double InpRewardRisk    = 2.0;
input double InpTrailATR      = 2.5;

input group "Filters (broker server time)"
input double InpMaxSpreadATR  = 0.10;  // Max spread as fraction of ATR
input int    InpStartHour     = 1;
input int    InpEndHour       = 23;    // No new trades from this hour
input int    InpFridayClose   = 20;    // Close all on Friday at this hour
input long   InpMagic         = 26122901;

CTrade   trade;
int      hFast, hSlow, hATR;
datetime lastBar = 0;
string   key;

double GV(string n)           { return GlobalVariableGet(key+n); }
void   SV(string n, double v) { GlobalVariableSet(key+n, v); }

int OnInit()
{
   if(StringFind(_Symbol,"XAU")<0 && StringFind(_Symbol,"GOLD")<0)
   { Print("Attach to a gold chart."); return INIT_FAILED; }

   hFast = iMA(_Symbol,PERIOD_H1,InpFastEMA,0,MODE_EMA,PRICE_CLOSE);
   hSlow = iMA(_Symbol,PERIOD_H1,InpSlowEMA,0,MODE_EMA,PRICE_CLOSE);
   hATR  = iATR(_Symbol,PERIOD_M15,InpATRPeriod);
   if(hFast==INVALID_HANDLE || hSlow==INVALID_HANDLE || hATR==INVALID_HANDLE)
      return INIT_FAILED;

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints(50);

   key = "GG_"+IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))+"_"+
         IntegerToString(InpMagic)+"_";

   bool fresh = InpResetSafety || MQLInfoInteger(MQL_TESTER);
   if(fresh || !GlobalVariableCheck(key+"peak"))
   {
      SV("peak", AccountInfoDouble(ACCOUNT_EQUITY));
      SV("halt", 0);
      SV("day", 0);
   }
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   IndicatorRelease(hFast);
   IndicatorRelease(hSlow);
   IndicatorRelease(hATR);
}

void CloseAll()
{
   for(int i=PositionsTotal()-1; i>=0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t==0) continue;
      if(PositionGetString(POSITION_SYMBOL)==_Symbol &&
         PositionGetInteger(POSITION_MAGIC)==InpMagic)
         trade.PositionClose(t);
   }
}

double Buf(int handle)
{
   double b[1];
   if(CopyBuffer(handle,0,1,1,b)!=1) return 0;
   return b[0];
}

double NormPrice(double p)
{
   double ts = SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   return NormalizeDouble(MathRound(p/ts)*ts,_Digits);
}

// Move stop to break-even at 1R, then trail by ATR
void Manage(double atr)
{
   for(int i=PositionsTotal()-1; i>=0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t==0) continue;
      if(PositionGetString(POSITION_SYMBOL)!=_Symbol ||
         PositionGetInteger(POSITION_MAGIC)!=InpMagic) continue;

      bool   buy  = PositionGetInteger(POSITION_TYPE)==POSITION_TYPE_BUY;
      double open = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl   = PositionGetDouble(POSITION_SL);
      double tp   = PositionGetDouble(POSITION_TP);
      double px   = SymbolInfoDouble(_Symbol, buy ? SYMBOL_BID : SYMBOL_ASK);
      if(tp==0) continue;

      double R    = MathAbs(tp-open)/InpRewardRisk;
      double gain = buy ? px-open : open-px;
      if(gain < R) continue;

      double trail = buy ? px-InpTrailATR*atr : px+InpTrailATR*atr;
      double newSL = NormPrice(buy ? MathMax(open,trail) : MathMin(open,trail));
      bool better  = buy ? newSL > sl+0.1*atr : (sl==0 || newSL < sl-0.1*atr);
      if(better) trade.PositionModify(t,newSL,tp);
   }
}

bool SymbolBusy()
{
   for(int i=PositionsTotal()-1; i>=0; i--)
      if(PositionGetSymbol(i)==_Symbol) return true;
   return false;
}

void Open(ENUM_ORDER_TYPE type, double atr)
{
   bool   buy   = type==ORDER_TYPE_BUY;
   double price = SymbolInfoDouble(_Symbol, buy ? SYMBOL_ASK : SYMBOL_BID);
   double dist  = InpStopATR*atr;
   double minD  = SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL)*_Point;
   dist = MathMax(dist, 2*minD);

   double sl = NormPrice(buy ? price-dist : price+dist);
   double tp = NormPrice(buy ? price+dist*InpRewardRisk : price-dist*InpRewardRisk);

   double lossOneLot;
   if(!OrderCalcProfit(type,_Symbol,1.0,price,sl,lossOneLot)) return;
   lossOneLot = MathAbs(lossOneLot);
   if(lossOneLot<=0) return;

   double eq   = AccountInfoDouble(ACCOUNT_EQUITY);
   double step = SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_STEP);
   double minL = SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MIN);
   double maxL = SymbolInfoDouble(_Symbol,SYMBOL_VOLUME_MAX);
   double lots = MathFloor(eq*InpRiskPct/100.0/lossOneLot/step)*step;

   if(lots < minL)
   {
      if(minL*lossOneLot > eq*InpMaxRiskPct/100.0)
      {
         PrintFormat("Skipped: minimum lot would risk %.2f",minL*lossOneLot);
         return;
      }
      lots = minL;
   }
   lots = NormalizeDouble(MathMin(lots,maxL),8);

   double margin;
   if(!OrderCalcMargin(type,_Symbol,lots,price,margin)) return;
   if(margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE)*0.5) 
   { Print("Skipped: not enough margin"); return; }

   bool ok = buy ? trade.Buy(lots,_Symbol,price,sl,tp)
                 : trade.Sell(lots,_Symbol,price,sl,tp);
   if(ok && (trade.ResultRetcode()==TRADE_RETCODE_DONE ||
             trade.ResultRetcode()==TRADE_RETCODE_PLACED))
      SV("count", GV("count")+1);
   else
      Print("Order failed: ",trade.ResultRetcodeDescription());
}

void OnTick()
{
   MqlDateTime now;
   TimeToStruct(TimeCurrent(),now);
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   int    day = now.year*1000+now.day_of_year;

   if((int)GV("day")!=day)
   {
      SV("day",day);
      SV("start",eq);
      SV("count",0);
      SV("stopday",0);
   }
   if(eq > GV("peak")) SV("peak",eq);

   if(eq <= GV("peak")*(1-InpMaxDDPct/100.0)) SV("halt",1);
   if(eq <= GV("start")*(1-InpDailyLossPct/100.0)) SV("stopday",1);

   bool friday = now.day_of_week==5 && now.hour>=InpFridayClose;
   if(GV("halt")==1 || GV("stopday")==1 || friday)
   {
      CloseAll();
      Comment(GV("halt")==1 ? "HALTED: max drawdown" : "Paused");
      return;
   }
   Comment("GoldGuard running");

   double atr = Buf(hATR);
   if(atr<=0) return;
   Manage(atr);

   datetime bar = iTime(_Symbol,PERIOD_M15,0);
   if(bar==lastBar) return;
   lastBar = bar;

   if(now.hour<InpStartHour || now.hour>=InpEndHour) return;
   if(GV("count")>=InpMaxTradesDay || SymbolBusy()) return;

   double spread = SymbolInfoDouble(_Symbol,SYMBOL_ASK)-
                   SymbolInfoDouble(_Symbol,SYMBOL_BID);
   if(spread > InpMaxSpreadATR*atr) return;

   double fast = Buf(hFast), slow = Buf(hSlow);
   if(fast<=0 || slow<=0) return;

   double hi[], lo[];
   if(CopyHigh(_Symbol,PERIOD_M15,2,InpBreakoutBars,hi)!=InpBreakoutBars) return;
   if(CopyLow(_Symbol,PERIOD_M15,2,InpBreakoutBars,lo)!=InpBreakoutBars) return;
   double top    = hi[ArrayMaximum(hi)];
   double bottom = lo[ArrayMinimum(lo)];
   double close1 = iClose(_Symbol,PERIOD_M15,1);

   if(fast>slow && close1>top)         Open(ORDER_TYPE_BUY,atr);
   else if(fast<slow && close1<bottom) Open(ORDER_TYPE_SELL,atr);
}
//+------------------------------------------------------------------+
```

## Install

1. In MT5, press **F4** to open MetaEditor.
2. Choose **New → Expert Advisor**, name it `GoldGuard`, replace everything with the code above, and press **F7**. If you get errors, paste them here.
3. **Test first:** press **Ctrl+R**, select GoldGuard, XAUUSD, M15, a $1,000 deposit, "Every tick based on real ticks", and at least 3 years.
4. If the results hold up, drag it onto an XAUUSD chart on a **demo** account, enable **Algo Trading**, and run it for 1–3 months.

## Before using real money

- **Judge the backtest** after costs, including commission. Look for a profit factor above about 1.2, a few hundred trades, drawdown you could live with, and profits that aren't all from one period. If it fails, don't trade it.
- **Loss limits aren't guarantees.** Price gaps and slippage can take you past them.
- **Small account:** when gold is volatile, even 0.01 lot may exceed the 2% cap, so the bot skips the trade. Don't raise the cap just to get more trades.
- **Running nonstop:** your PC and MT5 must stay on, or use a VPS. It doesn't open trades around the daily rollover, and it closes positions before the weekend.
- **News:** there is no news filter, so consider turning Algo Trading off around US rate decisions and jobs reports. Open trades keep their stop loss and take profit, but trailing stops and loss limits stop working while it's off.
- **Deposits and withdrawals** affect the drawdown calculation. After one, reset with `InpResetSafety`.

Send me the backtest report and I can help you read it.

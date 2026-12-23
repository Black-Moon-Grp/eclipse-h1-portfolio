//+------------------------------------------------------------------+
//|                                          U04_XAUUSD_H1_ProBTB_HTF.mq5              |
//|        Poursamadi H1 Upgraded Strategy + TRA Deterministic Gate  |
//|        Architecture: "Rule proposes, deterministic gate decides" |
//+------------------------------------------------------------------+
#property copyright "Poursamadi + TRA H1 Portfolio"
#property version   "2.00"

#include <Trade\Trade.mqh>

//--- Inputs: Risk & TRA Deterministic Gate
input long             InpMagicNumber        = 200104;          // Unique Magic Number
input double           InpRiskPercent        = 1.00;             // Risk per trade (% of balance, 0.75-1.50 recommended)
input double           InpMaxDailyDDPercent  = 3.00;             // Max Daily Drawdown (% of UTC day-start balance)
input double           InpRR                 = 2.5;             // Reward-to-Risk Ratio (>= 2.0)
input double           InpMaxCostToSL        = 0.08;             // Gate A: Max (Spread+Comm)/SL Ratio (0.08 = 8%)
input double           InpEstCommPerLotUSD   = 7.0;       // Estimated Round-Turn Commission (USD per 1.0 lot)
input int              InpBrokerGMTOffsetHrs = 2;                // Broker GMT Offset (used ONLY in Strategy Tester)
input int              InpSlippagePoints     = 30;               // Max Execution Slippage (points)

//--- Inputs: Time Window & HTF Filter
input int              InpStartHourUTC       = 12;        // Session Start Hour (UTC)
input int              InpEndHourUTC         = 20;          // Session End Hour (UTC, exclusive; 24 = all day)
input ENUM_TIMEFRAMES  InpHTF                = PERIOD_H4;       // Gate B: Higher Timeframe for EMA(60) Regime
input bool             InpUseHTFFilter       = true;        // Enable Gate B (H4/D1 EMA60 Trend + Slope)

CTrade   g_trade;
int      g_hEma60     = INVALID_HANDLE;
int      g_hAtr14     = INVALID_HANDLE;
int      g_hHtfEma60  = INVALID_HANDLE;
datetime g_lastBar    = 0;
int      g_utcDayKey  = -1;
double   g_dayStartBal = 0.0;
bool     g_dailyLocked = false;

//+------------------------------------------------------------------+
//| Helper: Current UTC Time (handles MT5 Strategy Tester TimeGMT)   |
//+------------------------------------------------------------------+
datetime GetCurrentUTC()
{
   if(!MQLInfoInteger(MQL_TESTER))
      return TimeGMT();
   return (datetime)(TimeCurrent() - InpBrokerGMTOffsetHrs * 3600);
}

int GetUTCDayKey(datetime utcTime)
{
   MqlDateTime dt;
   TimeToStruct(utcTime, dt);
   return dt.year * 10000 + dt.mon * 100 + dt.day;
}

bool IsInSessionUTC(datetime utcTime)
{
   if(InpStartHourUTC == 0 && InpEndHourUTC >= 24)
      return true;
   MqlDateTime dt;
   TimeToStruct(utcTime, dt);
   return (dt.hour >= InpStartHourUTC && dt.hour < InpEndHourUTC);
}

//+------------------------------------------------------------------+
//| Deterministic Daily Drawdown & Cross-EA Global Lock Gate         |
//+------------------------------------------------------------------+
void UpdateDailyGate()
{
   datetime utcNow = GetCurrentUTC();
   int dayKey = GetUTCDayKey(utcNow);
   if(dayKey != g_utcDayKey)
   {
      g_utcDayKey   = dayKey;
      g_dayStartBal = AccountInfoDouble(ACCOUNT_BALANCE);
      g_dailyLocked = false;
   }

   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double floorEq = g_dayStartBal * (1.0 - InpMaxDailyDDPercent / 100.0);
   if(equity <= floorEq)
   {
      g_dailyLocked = true;
      GlobalVariableSet("TRA_DAILY_LOCK", 1.0);
   }
}

bool IsTradingHalted()
{
   UpdateDailyGate();
   if(g_dailyLocked)
      return true;
   if(GlobalVariableCheck("TRA_DAILY_LOCK") && GlobalVariableGet("TRA_DAILY_LOCK") > 0.5)
      return true;
   return false;
}

//+------------------------------------------------------------------+
//| Gate B: Strictly Causal Closed-Bar HTF EMA(60) Trend + Slope     |
//+------------------------------------------------------------------+
int GetHTFRegime()
{
   if(!InpUseHTFFilter)
      return 0; // 0 = neutral / bypassed

   double htfEma[3];
   double htfClose[2];
   if(CopyBuffer(g_hHtfEma60, 0, 1, 2, htfEma) < 2) // index 1 = last CLOSED HTF bar, index 2 = bar before it
      return 0;
   if(CopyClose(_Symbol, InpHTF, 1, 1, htfClose) < 1)
      return 0;

   // htfEma[0] = shift 2 (older), htfEma[1] = shift 1 (latest closed) in non-series CopyBuffer
   double emaClosed = htfEma[1];
   double emaPrev   = htfEma[0];
   double closeBar  = htfClose[0];

   if(closeBar > emaClosed && emaClosed > emaPrev)
      return 1;
   if(closeBar < emaClosed && emaClosed < emaPrev)
      return -1;
   return 0;
}

//+------------------------------------------------------------------+
//| Gate A: Execution Cost-to-SL Cap + Dynamic Lot Sizing            |
//+------------------------------------------------------------------+
double CalculateSafeLots(double entryPx, double slPx)
{
   double slDist = MathAbs(entryPx - slPx);
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickVal  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tickVal <= 0.0)
      tickVal = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   if(slDist <= 0.0 || tickSize <= 0.0 || tickVal <= 0.0)
      return 0.0;

   double lossPer1Lot = (slDist / tickSize) * tickVal;
   if(lossPer1Lot <= 0.0)
      return 0.0;

   // Gate A: Estimate round-turn friction (live spread + commission) vs SL loss per 1.0 lot
   double spreadPx     = SymbolInfoDouble(_Symbol, SYMBOL_ASK) - SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double spreadCost1L = (spreadPx / tickSize) * tickVal;
   double totalCost1L  = spreadCost1L + InpEstCommPerLotUSD;
   if((totalCost1L / lossPer1Lot) > InpMaxCostToSL)
      return 0.0; // Reject trade: friction exceeds MaxCostToSL cap

   double balance   = AccountInfoDouble(ACCOUNT_BALANCE);
   double floorEq   = g_dayStartBal * (1.0 - InpMaxDailyDDPercent / 100.0);
   double remBudget = balance - floorEq;
   if(remBudget <= 0.0)
      return 0.0;

   double riskUSD = MathMin(balance * (InpRiskPercent / 100.0), remBudget * 0.90);
   double rawLots = riskUSD / lossPer1Lot;

   double minLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double stepLot = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   if(stepLot <= 0.0) stepLot = 0.01;

   double normLots = MathFloor(rawLots / stepLot) * stepLot;
   if(normLots < minLot)
      return 0.0; // Refuse trade rather than silently oversizing above risk cap
   if(normLots > maxLot)
      normLots = maxLot;

   return NormalizeDouble(normLots, 2);
}

bool HasOpenPositionOrOrder()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      if(PositionGetTicket(i) > 0 &&
         PositionGetString(POSITION_SYMBOL) == _Symbol &&
         PositionGetInteger(POSITION_MAGIC) == InpMagicNumber)
         return true;
   }
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      if(OrderGetTicket(i) > 0 &&
         OrderGetString(ORDER_SYMBOL) == _Symbol &&
         OrderGetInteger(ORDER_MAGIC) == InpMagicNumber)
         return true;
   }
   return false;
}

void CancelExpiredPendingOrders(int maxBars)
{
   datetime barTime = iTime(_Symbol, PERIOD_H1, 0);
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong ticket = OrderGetTicket(i);
      if(ticket > 0 &&
         OrderGetString(ORDER_SYMBOL) == _Symbol &&
         OrderGetInteger(ORDER_MAGIC) == InpMagicNumber)
      {
         datetime setupTime = (datetime)OrderGetInteger(ORDER_TIME_SETUP);
         if((barTime - setupTime) >= maxBars * 3600)
            g_trade.OrderDelete(ticket);
      }
   }
}

//+------------------------------------------------------------------+
//| Expert Initialization                                            |
//+------------------------------------------------------------------+
int OnInit()
{
   g_trade.SetExpertMagicNumber(InpMagicNumber);
   g_trade.SetDeviationInPoints(InpSlippagePoints);
   g_hEma60    = iMA(_Symbol, PERIOD_H1, 60, 0, MODE_EMA, PRICE_CLOSE);
   g_hAtr14    = iATR(_Symbol, PERIOD_H1, 14);
   g_hHtfEma60 = iMA(_Symbol, InpHTF, 60, 0, MODE_EMA, PRICE_CLOSE);
   if(g_hEma60 == INVALID_HANDLE || g_hAtr14 == INVALID_HANDLE || g_hHtfEma60 == INVALID_HANDLE)
      return INIT_FAILED;
   UpdateDailyGate();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(g_hEma60 != INVALID_HANDLE)    IndicatorRelease(g_hEma60);
   if(g_hAtr14 != INVALID_HANDLE)    IndicatorRelease(g_hAtr14);
   if(g_hHtfEma60 != INVALID_HANDLE) IndicatorRelease(g_hHtfEma60);
}

//+------------------------------------------------------------------+
//| Signal Engine: Pro BTB (20-Bar Breakout Origin Retest, H1)       |
//+------------------------------------------------------------------+
int      g_boDir           = 0;
double   g_boLevel         = 0.0;
double   g_boOriginExtreme = 0.0;
datetime g_boBarTime       = 0;
bool     g_boExtended      = false;

void OnTick()
{
   if(IsTradingHalted())
      return;

   datetime curBar = iTime(_Symbol, PERIOD_H1, 0);
   if(curBar == g_lastBar)
      return;
   g_lastBar = curBar;

   MqlRates r[];
   ArraySetAsSeries(r, true);
   if(CopyRates(_Symbol, PERIOD_H1, 1, 22, r) < 22)
      return;

   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_hAtr14, 0, 1, 2, atr) < 2 || atr[0] <= 0.0)
      return;

   // Compute 20-bar rolling HH/LL excluding r[0]
   double hh20 = r[1].high;
   double ll20 = r[1].low;
   for(int k = 2; k <= 20; k++)
   {
      if(r[k].high > hh20) hh20 = r[k].high;
      if(r[k].low  < ll20) ll20 = r[k].low;
   }

   double rng0  = MathMax(r[0].high - r[0].low, _Point);
   double body0 = MathAbs(r[0].close - r[0].open);

   // 1. Detect fresh 20-bar breakout on r[0]
   if(r[0].close > r[0].open && r[0].close > hh20 && rng0 >= 1.1 * atr[0] && body0 >= 0.5 * rng0)
   {
      g_boDir           = 1;
      g_boLevel         = hh20;
      g_boOriginExtreme = r[0].low;
      g_boBarTime       = r[0].time;
      g_boExtended      = ((r[0].high - g_boLevel) >= 1.0 * atr[0]);
      return;
   }
   else if(r[0].close < r[0].open && r[0].close < ll20 && rng0 >= 1.1 * atr[0] && body0 >= 0.5 * rng0)
   {
      g_boDir           = -1;
      g_boLevel         = ll20;
      g_boOriginExtreme = r[0].high;
      g_boBarTime       = r[0].time;
      g_boExtended      = ((g_boLevel - r[0].low) >= 1.0 * atr[0]);
      return;
   }

   if(g_boDir == 0)
      return;

   int ageBars = (int)((r[0].time - g_boBarTime) / 3600);
   if(ageBars > 24)
   {
      g_boDir = 0;
      return;
   }

   if(g_boDir == 1 && (r[0].high - g_boLevel) >= 1.0 * atr[0])
      g_boExtended = true;
   if(g_boDir == -1 && (g_boLevel - r[0].low) >= 1.0 * atr[0])
      g_boExtended = true;

   if(!g_boExtended || ageBars < 3 || HasOpenPositionOrOrder() || !IsInSessionUTC(GetCurrentUTC()))
      return;

   int htfReg = GetHTFRegime();
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);

   // 2. Retest of Breakout Origin Zone + Confirmation Close
   if(g_boDir == 1 && (!InpUseHTFFilter || htfReg == 1))
   {
      if(r[0].low <= g_boLevel + 0.25 * atr[0] &&
         r[0].low >= g_boOriginExtreme - 0.50 * atr[0] &&
         r[0].close > r[0].open && r[0].close > g_boLevel)
      {
         double ask  = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
         double slPx = NormalizeDouble(MathMin(r[0].low, g_boOriginExtreme) - 0.15 * atr[0], digits);
         double risk = ask - slPx;
         if(risk >= 0.4 * atr[0] && risk <= 3.5 * atr[0])
         {
            double lots = CalculateSafeLots(ask, slPx);
            double tpPx = NormalizeDouble(ask + risk * InpRR, digits);
            if(lots > 0.0)
               g_trade.Buy(lots, _Symbol, ask, slPx, tpPx, "U_ProBTB_L");
         }
         g_boDir = 0; // consume setup
      }
   }
   else if(g_boDir == -1 && (!InpUseHTFFilter || htfReg == -1))
   {
      if(r[0].high >= g_boLevel - 0.25 * atr[0] &&
         r[0].high <= g_boOriginExtreme + 0.50 * atr[0] &&
         r[0].close < r[0].open && r[0].close < g_boLevel)
      {
         double bid  = SymbolInfoDouble(_Symbol, SYMBOL_BID);
         double slPx = NormalizeDouble(MathMax(r[0].high, g_boOriginExtreme) + 0.15 * atr[0], digits);
         double risk = slPx - bid;
         if(risk >= 0.4 * atr[0] && risk <= 3.5 * atr[0])
         {
            double lots = CalculateSafeLots(bid, slPx);
            double tpPx = NormalizeDouble(bid - risk * InpRR, digits);
            if(lots > 0.0)
               g_trade.Sell(lots, _Symbol, bid, slPx, tpPx, "U_ProBTB_S");
         }
         g_boDir = 0;
      }
   }
}

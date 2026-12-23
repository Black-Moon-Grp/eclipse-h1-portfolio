//+------------------------------------------------------------------+
//|                                   EmergencyAccountProtector.mq5  |
//|         Standalone TRA Deterministic Account Protection EA       |
//|  - Force-closes any position with floating loss > 2% of balance  |
//|  - Locks all trading for UTC day when daily DD >= 3%             |
//+------------------------------------------------------------------+
#property copyright "Poursamadi + TRA H1 Portfolio"
#property version   "2.00"

#include <Trade\Trade.mqh>

input double InpMaxPosLossPercent  = 2.00; // Max Floating Loss per Position (% of Balance)
input double InpMaxDailyDDPercent  = 3.00; // Max Daily Drawdown (% of UTC Day-Start Balance)
input int    InpBrokerGMTOffsetHrs = 2;    // Broker GMT Offset (used ONLY in Strategy Tester)
input int    InpMaxCloseRetries    = 5;    // Retry Count on Failed Close
input int    InpSlippagePoints     = 50;   // Emergency Close Slippage (points)

CTrade   g_trade;
int      g_utcDayKey   = -1;
double   g_dayStartBal = 0.0;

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

bool ClosePositionWithRetry(ulong ticket)
{
   for(int attempt = 0; attempt < InpMaxCloseRetries; attempt++)
   {
      if(!PositionSelectByTicket(ticket))
         return true;
      if(g_trade.PositionClose(ticket, InpSlippagePoints))
         return true;
      Sleep(150);
   }
   return false;
}

void FlattenAllPositionsAndOrders()
{
   for(int i = OrdersTotal() - 1; i >= 0; i--)
   {
      ulong ot = OrderGetTicket(i);
      if(ot > 0)
         g_trade.OrderDelete(ot);
   }
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong pt = PositionGetTicket(i);
      if(pt > 0)
         ClosePositionWithRetry(pt);
   }
}

int OnInit()
{
   g_trade.SetDeviationInPoints(InpSlippagePoints);
   int today = GetUTCDayKey(GetCurrentUTC());
   if(GlobalVariableCheck("TRA_PROTECT_UTC_DAY") && (int)GlobalVariableGet("TRA_PROTECT_UTC_DAY") == today &&
      GlobalVariableCheck("TRA_PROTECT_DAY_BAL"))
   {
      g_utcDayKey   = today;
      g_dayStartBal = GlobalVariableGet("TRA_PROTECT_DAY_BAL");
   }
   else
   {
      g_utcDayKey   = today;
      g_dayStartBal = AccountInfoDouble(ACCOUNT_BALANCE);
      GlobalVariableSet("TRA_PROTECT_UTC_DAY", (double)today);
      GlobalVariableSet("TRA_PROTECT_DAY_BAL", g_dayStartBal);
      GlobalVariableSet("TRA_DAILY_LOCK", 0.0);
   }
   return INIT_SUCCEEDED;
}

void OnTick()
{
   int today = GetUTCDayKey(GetCurrentUTC());
   if(today != g_utcDayKey)
   {
      g_utcDayKey   = today;
      g_dayStartBal = AccountInfoDouble(ACCOUNT_BALANCE);
      GlobalVariableSet("TRA_PROTECT_UTC_DAY", (double)today);
      GlobalVariableSet("TRA_PROTECT_DAY_BAL", g_dayStartBal);
      GlobalVariableSet("TRA_DAILY_LOCK", 0.0);
   }

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);

   // 1. Check 3% Daily Drawdown Gate across all symbols/magics
   double dailyFloor = g_dayStartBal * (1.0 - InpMaxDailyDDPercent / 100.0);
   if(equity <= dailyFloor || (GlobalVariableCheck("TRA_DAILY_LOCK") && GlobalVariableGet("TRA_DAILY_LOCK") > 0.5))
   {
      GlobalVariableSet("TRA_DAILY_LOCK", 1.0);
      if(PositionsTotal() > 0 || OrdersTotal() > 0)
         FlattenAllPositionsAndOrders();
      return;
   }

   // 2. Check 2% Per-Position Emergency Loss Cap (gap/slippage protection)
   double maxPosLossUSD = balance * (InpMaxPosLossPercent / 100.0);
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket > 0)
      {
         double netFloat = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
         if(netFloat <= -maxPosLossUSD)
            ClosePositionWithRetry(ticket);
      }
   }
}

//+------------------------------------------------------------------+
//|                                          GoldBot_Pro_XAUUSD.mq5  |
//|            Expert Advisor multi-analyse pour l'or (XAUUSD) - MT5 |
//|                                                                  |
//|  ANALYSE                                                         |
//|   - Tendance de fond H4 + tendance H1 (EMA 50/200 + pente)       |
//|   - Force de tendance ADX + direction DI+/DI- (H1)               |
//|   - Structure de marché M15 (sommets/creux montants/descendants) |
//|   - Momentum RSI + MACD (M15), position vs pivot du jour         |
//|   - Régime de volatilité (ATR vs moyenne), spread, sessions      |
//|   - Calendrier économique : pas d'entrée autour des news USD     |
//|  STRATÉGIES                                                      |
//|   A. Pullback dans la tendance (retour sur l'EMA 21 + reprise)   |
//|   B. Cassure du range asiatique à l'ouverture de Londres         |
//|  GESTION                                                         |
//|   - Lot calculé selon le % de risque, stop sous la structure     |
//|   - TP partiel à 1R, break-even, trailing ATR, TP final à 3R     |
//|   - Limites : perte du jour, pertes de suite, drawdown max       |
//|   - Petit capital : lot minimum si le risque reste acceptable    |
//|  NOTIFICATIONS                                                   |
//|   - Push sur l'appli MT5 du téléphone (entrées, sorties, pauses) |
//+------------------------------------------------------------------+
#property copyright "Francisco"
#property version   "2.10"
#property description "GoldBot Pro - XAUUSD : analyse multi-unités de temps,"
#property description "pullback + cassure asiatique, filtre news, TP partiel,"
#property description "break-even, trailing, protections du capital"
#property description "et notifications sur le téléphone."

#include <Trade/Trade.mqh>
CTrade trade;

//+------------------------------------------------------------------+
//| PARAMÈTRES                                                       |
//+------------------------------------------------------------------+
input group "=== 1. Stratégies ==="
input bool            InpUsePullback = true;       // Stratégie A : pullback dans la tendance
input bool            InpUseBreakout = true;       // Stratégie B : cassure du range asiatique
input bool            InpAllowBuy    = true;       // Autoriser les achats
input bool            InpAllowSell   = true;       // Autoriser les ventes
input ENUM_TIMEFRAMES InpEntryTF     = PERIOD_M15; // UT d'entrée
input ENUM_TIMEFRAMES InpMidTF       = PERIOD_H1;  // UT intermédiaire (tendance)
input ENUM_TIMEFRAMES InpHighTF      = PERIOD_H4;  // UT supérieure (tendance de fond)
input int             InpMinScorePB  = 7;          // Score minimum pullback (sur 10)
input int             InpMinScoreBO  = 6;          // Score minimum cassure (sur 10)

input group "=== 2. Indicateurs ==="
input int    InpEmaFast       = 21;   // EMA rapide (UT d'entrée)
input int    InpEmaSlow       = 50;   // EMA lente (UT d'entrée)
input int    InpEmaTrendFast  = 50;   // EMA tendance rapide (H1/H4)
input int    InpEmaTrendSlow  = 200;  // EMA tendance lente (H1/H4)
input int    InpRSIPeriod     = 14;   // Période RSI
input int    InpADXPeriod     = 14;   // Période ADX
input double InpADXMin        = 22.0; // ADX minimum (tendance forte)
input int    InpATRPeriod     = 14;   // Période ATR
input int    InpPullbackBars  = 8;    // Bougies max pour le pullback
input int    InpSwingStrength = 3;    // Force des swings (structure)

input group "=== 3. Gestion du risque ==="
input double InpRiskPercent     = 1.0;  // Risque par trade (% du capital, max 3)
input bool   InpReduceAfterLoss = true; // Risque divisé par 2 après 2 pertes de suite
input double InpMinSL_ATR       = 1.0;  // Stop loss minimum (x ATR)
input double InpMaxSL_ATR       = 3.0;  // Stop loss maximum (x ATR), sinon trade ignoré
input double InpTP1_R           = 1.0;  // TP partiel à x R (R = distance du stop)
input double InpTP1_ClosePct    = 50.0; // % de la position fermé au TP partiel
input double InpTP2_R           = 3.0;  // TP final à x R
input double InpBE_R            = 0.1;  // Break-even : stop déplacé à entrée + x R
input double InpTrailATR        = 2.0;  // Trailing après TP partiel (x ATR, 0 = off)
input int    InpMaxBarsInTrade  = 48;   // Sortie si TP partiel non atteint après x bougies (0 = off)
input double InpMaxDailyLossPct = 3.0;  // Perte max du jour (% du capital)
input double InpMaxDDPct        = 12.0; // Drawdown max depuis le plus haut (% - arrêt total)
input int    InpMaxTradesPerDay = 3;    // Trades max par jour
input int    InpMaxLossesPerDay = 2;    // Pertes max par jour
input double InpMaxRiskMinLot   = 2.0;  // Petit capital : risque max accepté avec le lot minimum (%)

input group "=== 4. Filtres marché ==="
input double InpMaxSpread        = 0.80; // Spread max en prix (ex : 0.80 $ sur l'or)
input double InpVolMin           = 0.5;  // Volatilité min (ATR / moyenne ATR)
input double InpVolMax           = 2.5;  // Volatilité max (ATR / moyenne ATR)
input int    InpServerGMTOffset  = 2;    // Décalage GMT du serveur (utilisé dans le testeur)
input int    InpSessionStartGMT  = 7;    // Début du trading (heure GMT)
input int    InpSessionEndGMT    = 19;   // Fin du trading (heure GMT)
input int    InpAsiaStartGMT     = 0;    // Début du range asiatique (GMT)
input int    InpAsiaEndGMT       = 7;    // Fin du range asiatique (GMT)
input int    InpBreakoutEndGMT   = 11;   // Fin de la fenêtre de cassure (GMT)
input double InpRangeMinD1       = 0.15; // Range asiatique min (x ATR journalier)
input double InpRangeMaxD1       = 0.60; // Range asiatique max (x ATR journalier)
input int    InpFridayNoTradeGMT = 16;   // Vendredi : plus de nouveau trade après (GMT)
input bool   InpCloseFriday      = true; // Tout fermer le vendredi soir
input int    InpFridayCloseGMT   = 20;   // Vendredi : heure de fermeture (GMT)

input group "=== 5. Filtre news ==="
input bool   InpUseNews       = true; // Bloquer les entrées autour des news USD fortes
input int    InpNewsBeforeMin = 45;   // Minutes avant la news
input int    InpNewsAfterMin  = 45;   // Minutes après la news

input group "=== 6. Divers ==="
input ulong  InpMagic     = 260427; // Numéro magique
input bool   InpShowPanel = true;   // Afficher le panneau d'analyse
input bool   InpResetPeak = false;  // Réinitialiser le plus haut du capital (après arrêt DD)

input group "=== 7. Notifications téléphone ==="
input bool   InpPushNotify = true;  // Notifications push sur l'appli MT5 du téléphone

//+------------------------------------------------------------------+
//| VARIABLES GLOBALES                                               |
//+------------------------------------------------------------------+
int hEmaFastE = INVALID_HANDLE;
int hEmaSlowE = INVALID_HANDLE;
int hRsiE     = INVALID_HANDLE;
int hMacdE    = INVALID_HANDLE;
int hAtrE     = INVALID_HANDLE;
int hEmaFM    = INVALID_HANDLE;
int hEmaSM    = INVALID_HANDLE;
int hAdxM     = INVALID_HANDLE;
int hEmaFH    = INVALID_HANDLE;
int hEmaSH    = INVALID_HANDLE;
int hAtrD     = INVALID_HANDLE;

datetime g_lastBar   = 0;
int      g_gmtOffset = 2;
bool     g_isTester  = false;

// État du risque (mis à jour à chaque nouvelle bougie)
double g_dailyPnLPct  = 0.0;
double g_ddPct        = 0.0;
double g_peak         = 0.0;
int    g_tradesToday  = 0;
int    g_lossesToday  = 0;
int    g_consecLosses = 0;
double g_riskMult     = 1.0;
string g_peakGV       = "";

// News
datetime g_newsTimes[];
string   g_newsNames[];
datetime g_newsLastRefresh = 0;
bool     g_newsOk          = false;

// Divers
datetime g_lastBreakoutDay = 0;
string   g_status          = "initialisation";
string   g_lastSignal      = "aucun";
ulong    g_pfTicket        = 0;
string   g_riskAlert       = "";
datetime g_capAlertDay     = 0;
int      g_pfCount         = 0;

struct PosInit
{
   ulong  ticket;
   double initSL;
   double initVol;
};
PosInit g_posCache[];

struct Analysis
{
   int    trendH;
   int    trendM;
   double adx;
   double diPlus;
   double diMinus;
   int    structure;
   double rsi1;
   double rsi2;
   double macdH1;
   double macdH2;
   double pivot;
   double close1;
   double atr;
   double atrD;
   double volRatio;
   int    scoreBuy;
   int    scoreSell;
   bool   valid;
};
Analysis g_lastAnalysis;
bool     g_hasAnalysis = false;

//+------------------------------------------------------------------+
//| OUTILS                                                           |
//+------------------------------------------------------------------+
bool Val(const int handle, const int buffer, const int shift, double &value)
{
   double buf[];
   if(CopyBuffer(handle, buffer, shift, 1, buf) != 1)
      return false;
   value = buf[0];
   return true;
}

datetime ServerToGMT(const datetime t)
{
   return (datetime)(t - g_gmtOffset * 3600);
}

bool HourInWindow(const int h, const int start, const int end)
{
   if(start == end)
      return true;
   if(start < end)
      return (h >= start && h < end);
   return (h >= start || h < end);
}

datetime GMTDayStart()
{
   datetime g = ServerToGMT(TimeCurrent());
   MqlDateTime d;
   TimeToStruct(g, d);
   return (datetime)(g - (d.hour * 3600 + d.min * 60 + d.sec));
}

void DetectGMTOffset()
{
   if(g_isTester)
   {
      g_gmtOffset = InpServerGMTOffset;
      return;
   }
   datetime srv = TimeTradeServer();
   datetime gmt = TimeGMT();
   if(srv == 0 || gmt == 0)
   {
      g_gmtOffset = InpServerGMTOffset;
      return;
   }
   g_gmtOffset = (int)MathRound((double)(srv - gmt) / 3600.0);
}

string TFName(const ENUM_TIMEFRAMES tf)
{
   string s = EnumToString(tf);
   if(StringFind(s, "PERIOD_") == 0)
      s = StringSubstr(s, 7);
   return s;
}

string TrendTxt(const int t)
{
   if(t == 1)
      return "HAUSSIÈRE";
   if(t == -1)
      return "BAISSIÈRE";
   return "NEUTRE";
}

string StructTxt(const int s)
{
   if(s == 1)
      return "HAUSSIÈRE (sommets et creux montants)";
   if(s == -1)
      return "BAISSIÈRE (sommets et creux descendants)";
   return "NEUTRE / range";
}

double NormalizeLots(const double lots)
{
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   if(step <= 0)
      step = 0.01;
   int digits = (int)MathMax(0.0, MathCeil(-MathLog10(step) - 1e-9));
   return NormalizeDouble(lots, digits);
}

// Message dans le Journal + notification push sur le téléphone
void Notify(const string msg)
{
   Print(msg);
   if(!InpPushNotify || g_isTester)
      return;
   if(!TerminalInfoInteger(TERMINAL_NOTIFICATIONS_ENABLED))
      return;
   string text = "GoldBot " + _Symbol + " : " + msg;
   if(StringLen(text) > 255)
      text = StringSubstr(text, 0, 255);
   SendNotification(text);
}

// Alerte de pause (envoyée une seule fois par motif)
void RiskAlert(const string why)
{
   if(why == g_riskAlert)
      return;
   g_riskAlert = why;
   Notify("PAUSE - " + why);
}

int CountMyPositions()
{
   int n = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t == 0)
         continue;
      if(PositionGetString(POSITION_SYMBOL) == _Symbol &&
         (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic)
         n++;
   }
   return n;
}

//+------------------------------------------------------------------+
//| ANALYSE DU MARCHÉ                                                |
//+------------------------------------------------------------------+
// Tendance : EMA50 > EMA200, prix au-dessus de l'EMA200, EMA50 en pente
int TrendOf(const int hFast, const int hSlow, const ENUM_TIMEFRAMES tf)
{
   double f1, f4, s1;
   if(!Val(hFast, 0, 1, f1) || !Val(hFast, 0, 4, f4) || !Val(hSlow, 0, 1, s1))
      return 0;
   double c1 = iClose(_Symbol, tf, 1);
   if(c1 <= 0)
      return 0;
   if(f1 > s1 && c1 > s1 && f1 > f4)
      return 1;
   if(f1 < s1 && c1 < s1 && f1 < f4)
      return -1;
   return 0;
}

// Structure : compare les 2 derniers sommets et les 2 derniers creux
int StructureOf(const ENUM_TIMEFRAMES tf, const int strength, const int lookback)
{
   double hi[];
   double lo[];
   ArraySetAsSeries(hi, true);
   ArraySetAsSeries(lo, true);
   if(CopyHigh(_Symbol, tf, 0, lookback, hi) < lookback)
      return 0;
   if(CopyLow(_Symbol, tf, 0, lookback, lo) < lookback)
      return 0;

   double sh[2] = {0.0, 0.0};
   double sl[2] = {0.0, 0.0};
   int nh = 0;
   int nl = 0;
   for(int i = strength + 1; i < lookback - strength; i++)
   {
      bool isH = true;
      bool isL = true;
      for(int k = 1; k <= strength; k++)
      {
         if(hi[i] <= hi[i - k] || hi[i] < hi[i + k])
            isH = false;
         if(lo[i] >= lo[i - k] || lo[i] > lo[i + k])
            isL = false;
      }
      if(isH && nh < 2)
      {
         sh[nh] = hi[i];
         nh++;
      }
      if(isL && nl < 2)
      {
         sl[nl] = lo[i];
         nl++;
      }
      if(nh >= 2 && nl >= 2)
         break;
   }
   if(nh < 2 || nl < 2)
      return 0;
   if(sh[0] > sh[1] && sl[0] > sl[1])
      return 1;
   if(sh[0] < sh[1] && sl[0] < sl[1])
      return -1;
   return 0;
}

// Volatilité actuelle comparée à sa moyenne des 100 dernières bougies
double VolatilityRatio()
{
   double a[];
   ArraySetAsSeries(a, true);
   int n = CopyBuffer(hAtrE, 0, 1, 100, a);
   if(n < 20)
      return 1.0;
   double sum = 0.0;
   for(int i = 0; i < n; i++)
      sum += a[i];
   double avg = sum / n;
   if(avg <= 0)
      return 1.0;
   return a[0] / avg;
}

// Score de confluence sur 10 pour une direction (1 = achat, -1 = vente)
int Score(const int dir, const Analysis &a)
{
   int s = 0;
   s += (a.trendH == dir) ? 2 : ((a.trendH == 0) ? 1 : 0);
   s += (a.trendM == dir) ? 2 : ((a.trendM == 0) ? 1 : 0);
   if(a.adx >= InpADXMin)
      s++;
   if((dir == 1 && a.diPlus > a.diMinus) || (dir == -1 && a.diMinus > a.diPlus))
      s++;
   if(a.structure == dir)
      s++;
   if(dir == 1 && a.rsi1 > 50.0 && a.rsi1 < 75.0 && a.rsi1 > a.rsi2)
      s++;
   if(dir == -1 && a.rsi1 < 50.0 && a.rsi1 > 25.0 && a.rsi1 < a.rsi2)
      s++;
   if((dir == 1 && a.macdH1 > a.macdH2) || (dir == -1 && a.macdH1 < a.macdH2))
      s++;
   if(a.pivot > 0 && ((dir == 1 && a.close1 > a.pivot) || (dir == -1 && a.close1 < a.pivot)))
      s++;
   return s;
}

void Analyze(Analysis &a)
{
   a.valid  = false;
   a.trendH = TrendOf(hEmaFH, hEmaSH, InpHighTF);
   a.trendM = TrendOf(hEmaFM, hEmaSM, InpMidTF);
   if(!Val(hAdxM, 0, 1, a.adx) || !Val(hAdxM, 1, 1, a.diPlus) || !Val(hAdxM, 2, 1, a.diMinus))
      return;
   if(!Val(hRsiE, 0, 1, a.rsi1) || !Val(hRsiE, 0, 2, a.rsi2))
      return;
   double m1, s1, m2, s2;
   if(!Val(hMacdE, 0, 1, m1) || !Val(hMacdE, 1, 1, s1) ||
      !Val(hMacdE, 0, 2, m2) || !Val(hMacdE, 1, 2, s2))
      return;
   a.macdH1 = m1 - s1;
   a.macdH2 = m2 - s2;
   if(!Val(hAtrE, 0, 1, a.atr) || a.atr <= 0)
      return;
   if(!Val(hAtrD, 0, 1, a.atrD))
      a.atrD = 0.0;
   a.structure = StructureOf(InpEntryTF, InpSwingStrength, 120);
   double ph = iHigh(_Symbol, PERIOD_D1, 1);
   double pl = iLow(_Symbol, PERIOD_D1, 1);
   double pc = iClose(_Symbol, PERIOD_D1, 1);
   a.pivot     = (ph > 0 && pl > 0 && pc > 0) ? (ph + pl + pc) / 3.0 : 0.0;
   a.close1    = iClose(_Symbol, InpEntryTF, 1);
   a.volRatio  = VolatilityRatio();
   a.scoreBuy  = Score(1, a);
   a.scoreSell = Score(-1, a);
   a.valid     = true;
}

// Filtres obligatoires : jamais contre la tendance H4/H1, volatilité normale
bool DirectionAllowed(const int dir, const Analysis &a)
{
   if(dir == 1 && !InpAllowBuy)
      return false;
   if(dir == -1 && !InpAllowSell)
      return false;
   if(a.trendH == -dir || a.trendM == -dir)
      return false;
   if(a.volRatio < InpVolMin || a.volRatio > InpVolMax)
      return false;
   return true;
}

//+------------------------------------------------------------------+
//| FILTRE NEWS (calendrier économique MT5)                          |
//+------------------------------------------------------------------+
void RefreshNews()
{
   g_newsLastRefresh = TimeCurrent();
   ArrayResize(g_newsTimes, 0);
   ArrayResize(g_newsNames, 0);
   g_newsOk = false;
   MqlCalendarValue vals[];
   datetime now = TimeTradeServer();
   if(!CalendarValueHistory(vals, now - 3 * 3600, now + 24 * 3600, NULL, "USD"))
      return;
   g_newsOk = true;
   int n = ArraySize(vals);
   for(int i = 0; i < n; i++)
   {
      MqlCalendarEvent ev;
      if(!CalendarEventById(vals[i].event_id, ev))
         continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH)
         continue;
      int k = ArraySize(g_newsTimes);
      ArrayResize(g_newsTimes, k + 1);
      ArrayResize(g_newsNames, k + 1);
      g_newsTimes[k] = vals[i].time;
      g_newsNames[k] = ev.name;
   }
}

bool NewsBlocked(string &info)
{
   if(!InpUseNews)
   {
      info = "filtre désactivé";
      return false;
   }
   if(g_isTester)
   {
      info = "non disponible dans le testeur";
      return false;
   }
   if(g_newsLastRefresh == 0 || TimeCurrent() - g_newsLastRefresh > 900)
      RefreshNews();
   if(!g_newsOk)
   {
      info = "calendrier indisponible";
      return false;
   }
   datetime now   = TimeTradeServer();
   datetime nextT = 0;
   string   nextN = "";
   int n = ArraySize(g_newsTimes);
   for(int i = 0; i < n; i++)
   {
      datetime t = g_newsTimes[i];
      if(now >= t - InpNewsBeforeMin * 60 && now <= t + InpNewsAfterMin * 60)
      {
         info = "BLOQUÉ - " + g_newsNames[i] + " à " + TimeToString(t, TIME_MINUTES);
         return true;
      }
      if(t > now && (nextT == 0 || t < nextT))
      {
         nextT = t;
         nextN = g_newsNames[i];
      }
   }
   if(nextT > 0)
      info = "prochaine : " + nextN + " à " + TimeToString(nextT, TIME_MINUTES);
   else
      info = "aucune news forte dans les 24 h";
   return false;
}

//+------------------------------------------------------------------+
//| FILTRES ET ÉTAT DU RISQUE                                        |
//+------------------------------------------------------------------+
bool SessionOK()
{
   MqlDateTime g;
   TimeToStruct(ServerToGMT(TimeCurrent()), g);
   if(g.day_of_week == 0 || g.day_of_week == 6)
      return false;
   if(g.day_of_week == 5 && g.hour >= InpFridayNoTradeGMT)
      return false;
   return HourInWindow(g.hour, InpSessionStartGMT, InpSessionEndGMT);
}

bool SpreadOK()
{
   double spread = SymbolInfoDouble(_Symbol, SYMBOL_ASK) - SymbolInfoDouble(_Symbol, SYMBOL_BID);
   return (spread > 0 && spread <= InpMaxSpread);
}

// Pertes de suite et pertes du jour (par position, fermetures partielles cumulées)
void ComputeLossStats(const datetime dayStart)
{
   g_consecLosses = 0;
   g_lossesToday  = 0;
   if(!HistorySelect(TimeCurrent() - 30 * 86400, TimeCurrent() + 60))
      return;
   int total = HistoryDealsTotal();
   ulong    ids[];
   double   pnl[];
   datetime last[];
   int count = 0;
   for(int i = 0; i < total; i++)
   {
      ulong d = HistoryDealGetTicket(i);
      if(d == 0)
         continue;
      if(HistoryDealGetString(d, DEAL_SYMBOL) != _Symbol)
         continue;
      if((ulong)HistoryDealGetInteger(d, DEAL_MAGIC) != InpMagic)
         continue;
      long entry = HistoryDealGetInteger(d, DEAL_ENTRY);
      if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY && entry != DEAL_ENTRY_INOUT)
         continue;
      ulong    pid = (ulong)HistoryDealGetInteger(d, DEAL_POSITION_ID);
      double   p   = HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) +
                     HistoryDealGetDouble(d, DEAL_COMMISSION);
      datetime t   = (datetime)HistoryDealGetInteger(d, DEAL_TIME);
      int idx = -1;
      for(int j = 0; j < count; j++)
      {
         if(ids[j] == pid)
         {
            idx = j;
            break;
         }
      }
      if(idx < 0)
      {
         count++;
         ArrayResize(ids, count);
         ArrayResize(pnl, count);
         ArrayResize(last, count);
         idx = count - 1;
         ids[idx]  = pid;
         pnl[idx]  = 0.0;
         last[idx] = t;
      }
      pnl[idx] += p;
      if(t > last[idx])
         last[idx] = t;
   }
   // Tri par date de clôture
   for(int i = 1; i < count; i++)
   {
      ulong    id0 = ids[i];
      double   p0  = pnl[i];
      datetime t0  = last[i];
      int j = i - 1;
      while(j >= 0 && last[j] > t0)
      {
         ids[j + 1]  = ids[j];
         pnl[j + 1]  = pnl[j];
         last[j + 1] = last[j];
         j--;
      }
      ids[j + 1]  = id0;
      pnl[j + 1]  = p0;
      last[j + 1] = t0;
   }
   for(int i = count - 1; i >= 0; i--)
   {
      if(PositionSelectByTicket(ids[i]))
         continue; // encore ouverte (seulement fermée en partie)
      if(pnl[i] < 0)
         g_consecLosses++;
      else
         break;
   }
   for(int i = 0; i < count; i++)
   {
      if(last[i] >= dayStart && pnl[i] < 0 && !PositionSelectByTicket(ids[i]))
         g_lossesToday++;
   }
}

void UpdateRiskState()
{
   datetime dayStart = iTime(_Symbol, PERIOD_D1, 0);
   if(dayStart == 0)
      dayStart = (datetime)(TimeCurrent() - 86400);

   double closedToday = 0.0;
   g_tradesToday = 0;
   if(HistorySelect(dayStart, TimeCurrent() + 60))
   {
      int total = HistoryDealsTotal();
      for(int i = 0; i < total; i++)
      {
         ulong d = HistoryDealGetTicket(i);
         if(d == 0)
            continue;
         long type = HistoryDealGetInteger(d, DEAL_TYPE);
         if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL)
            continue;
         closedToday += HistoryDealGetDouble(d, DEAL_PROFIT) + HistoryDealGetDouble(d, DEAL_SWAP) +
                        HistoryDealGetDouble(d, DEAL_COMMISSION);
         if(HistoryDealGetString(d, DEAL_SYMBOL) == _Symbol &&
            (ulong)HistoryDealGetInteger(d, DEAL_MAGIC) == InpMagic &&
            HistoryDealGetInteger(d, DEAL_ENTRY) == DEAL_ENTRY_IN)
            g_tradesToday++;
      }
   }
   double balance      = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity       = AccountInfoDouble(ACCOUNT_EQUITY);
   double startBalance = balance - closedToday;
   if(startBalance <= 0)
      startBalance = balance;
   g_dailyPnLPct = (startBalance > 0) ? (closedToday + (equity - balance)) / startBalance * 100.0 : 0.0;

   // Plus haut du capital et drawdown
   if(equity > g_peak)
      g_peak = equity;
   if(!g_isTester)
      GlobalVariableSet(g_peakGV, g_peak);
   g_ddPct = (g_peak > 0) ? (g_peak - equity) / g_peak * 100.0 : 0.0;

   ComputeLossStats(dayStart);
   g_riskMult = (InpReduceAfterLoss && g_consecLosses >= 2) ? 0.5 : 1.0;
}

bool CanTrade(string &why)
{
   if(!g_isTester && !TerminalInfoInteger(TERMINAL_TRADE_ALLOWED))
   {
      why = "bouton Algo Trading désactivé";
      return false;
   }
   if(!MQLInfoInteger(MQL_TRADE_ALLOWED))
   {
      why = "trading auto non autorisé pour l'EA";
      return false;
   }
   if(g_ddPct >= InpMaxDDPct)
   {
      why = "ARRÊT : drawdown max atteint (" + DoubleToString(g_ddPct, 1) + "%)";
      RiskAlert("ARRÊT : drawdown max atteint, le bot ne prend plus de trades");
      return false;
   }
   if(g_dailyPnLPct <= -InpMaxDailyLossPct)
   {
      why = "perte max du jour atteinte";
      RiskAlert("perte max du jour atteinte, reprise demain");
      return false;
   }
   if(g_lossesToday >= InpMaxLossesPerDay)
   {
      why = "pertes max du jour atteintes";
      RiskAlert(IntegerToString(g_lossesToday) + " pertes aujourd'hui, reprise demain");
      return false;
   }
   g_riskAlert = ""; // plus de pause de sécurité en cours
   if(g_tradesToday >= InpMaxTradesPerDay)
   {
      why = "nombre max de trades du jour atteint";
      return false;
   }
   if(!SessionOK())
   {
      why = "hors session de trading";
      return false;
   }
   if(!SpreadOK())
   {
      why = "spread trop élevé";
      return false;
   }
   string ninfo = "";
   if(NewsBlocked(ninfo))
   {
      why = "news : " + ninfo;
      return false;
   }
   return true;
}

//+------------------------------------------------------------------+
//| SIGNAUX                                                          |
//+------------------------------------------------------------------+
// A. Pullback : retour sur l'EMA rapide puis bougie de reprise
bool PullbackSignal(const int dir, const double atr, double &slLevel)
{
   int n = InpPullbackBars + 1;
   double ef[];
   double es[];
   double hi[];
   double lo[];
   double op[];
   double cl[];
   ArraySetAsSeries(ef, true);
   ArraySetAsSeries(es, true);
   ArraySetAsSeries(hi, true);
   ArraySetAsSeries(lo, true);
   ArraySetAsSeries(op, true);
   ArraySetAsSeries(cl, true);
   if(CopyBuffer(hEmaFastE, 0, 1, n, ef) < n)
      return false;
   if(CopyBuffer(hEmaSlowE, 0, 1, n, es) < n)
      return false;
   if(CopyHigh(_Symbol, InpEntryTF, 1, n, hi) < n)
      return false;
   if(CopyLow(_Symbol, InpEntryTF, 1, n, lo) < n)
      return false;
   if(CopyOpen(_Symbol, InpEntryTF, 1, n, op) < n)
      return false;
   if(CopyClose(_Symbol, InpEntryTF, 1, n, cl) < n)
      return false;

   // Bougie déclencheuse = index 0 (dernière bougie clôturée)
   double range = hi[0] - lo[0];
   if(range <= 0 || range > 2.5 * atr)
      return false; // bougie trop grosse : on ne court pas après le prix
   double body = MathAbs(cl[0] - op[0]);
   if(body < 0.4 * range)
      return false; // bougie d'indécision

   bool   touched = false;
   double extreme = (dir == 1) ? lo[0] : hi[0];
   for(int i = 0; i < n - 1; i++)
   {
      if(dir == 1)
      {
         if(lo[i] <= ef[i])
            touched = true;
         extreme = MathMin(extreme, lo[i]);
      }
      else
      {
         if(hi[i] >= ef[i])
            touched = true;
         extreme = MathMax(extreme, hi[i]);
      }
   }
   if(!touched)
      return false;

   if(dir == 1)
   {
      if(!(cl[0] > op[0] && cl[0] > ef[0] && cl[0] > es[0] && cl[0] > hi[1]))
         return false;
      slLevel = extreme - 0.2 * atr; // stop sous le creux du pullback
   }
   else
   {
      if(!(cl[0] < op[0] && cl[0] < ef[0] && cl[0] < es[0] && cl[0] < lo[1]))
         return false;
      slLevel = extreme + 0.2 * atr; // stop au-dessus du sommet du pullback
   }
   return true;
}

// B. Cassure du range asiatique (première clôture hors du range)
bool BreakoutSignal(const double atr, const double atrD, int &dir, double &slLevel)
{
   dir = 0;
   if(atrD <= 0)
      return false;
   datetime gmtNow = ServerToGMT(TimeCurrent());
   MqlDateTime g;
   TimeToStruct(gmtNow, g);
   if(g.hour < InpAsiaEndGMT || g.hour >= InpBreakoutEndGMT)
      return false;
   datetime gmtDay = GMTDayStart();
   if(g_lastBreakoutDay == gmtDay)
      return false; // une seule cassure par jour

   datetime from = (datetime)(gmtDay + InpAsiaStartGMT * 3600 + g_gmtOffset * 3600);
   datetime to   = (datetime)(gmtDay + InpAsiaEndGMT * 3600 + g_gmtOffset * 3600 - 1);
   double hi[];
   double lo[];
   int nh = CopyHigh(_Symbol, InpEntryTF, from, to, hi);
   int nl = CopyLow(_Symbol, InpEntryTF, from, to, lo);
   if(nh < 8 || nl < 8)
      return false;
   double rH     = hi[ArrayMaximum(hi)];
   double rL     = lo[ArrayMinimum(lo)];
   double height = rH - rL;
   if(height < InpRangeMinD1 * atrD || height > InpRangeMaxD1 * atrD)
      return false;

   double buf = 0.1 * atr;
   double c1  = iClose(_Symbol, InpEntryTF, 1);
   double c2  = iClose(_Symbol, InpEntryTF, 2);
   double mid = (rH + rL) / 2.0;
   if(c1 > rH + buf && c2 <= rH + buf)
   {
      dir     = 1;
      slLevel = mid - 0.1 * atr;
      return true;
   }
   if(c1 < rL - buf && c2 >= rL - buf)
   {
      dir     = -1;
      slLevel = mid + 0.1 * atr;
      return true;
   }
   return false;
}

//+------------------------------------------------------------------+
//| ORDRES                                                           |
//+------------------------------------------------------------------+
// Perte en devise du compte pour 1 lot si le stop est touché
double LossPerLot(const double slDist)
{
   double tickSize  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tickValue <= 0)
      tickValue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   if(tickSize <= 0 || tickValue <= 0 || slDist <= 0)
      return 0.0;
   return slDist / tickSize * tickValue;
}

double CalcLots(const double slDist, const double riskPct)
{
   double equity     = AccountInfoDouble(ACCOUNT_EQUITY);
   double lossPerLot = LossPerLot(slDist);
   if(equity <= 0 || lossPerLot <= 0)
      return 0.0;
   double lots = (equity * riskPct / 100.0) / lossPerLot;

   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double minL = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxL = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   if(step <= 0)
      step = 0.01;
   lots = MathFloor(lots / step + 1e-9) * step;
   if(lots < minL)
   {
      // Petit capital : lot minimum seulement si le risque réel reste acceptable
      double riskAtMin = minL * lossPerLot / equity * 100.0;
      if(riskAtMin <= InpMaxRiskMinLot)
      {
         Print("Petit capital : lot minimum utilisé (risque réel ", DoubleToString(riskAtMin, 2), "%).");
         lots = minL;
      }
      else
      {
         double capPct = (InpMaxRiskMinLot > 0) ? InpMaxRiskMinLot : riskPct;
         double need   = minL * lossPerLot / (capPct / 100.0);
         string msg  = "trade sauté : capital trop faible pour ce stop (il faudrait environ " +
                       DoubleToString(need, 0) + " " + AccountInfoString(ACCOUNT_CURRENCY) + ")";
         datetime today = iTime(_Symbol, PERIOD_D1, 0);
         if(g_capAlertDay != today)
         {
            g_capAlertDay = today;
            Notify(msg);
         }
         else
            Print(msg);
         return 0.0;
      }
   }
   if(maxL > 0)
      lots = MathMin(lots, maxL);
   return NormalizeLots(lots);
}

bool OpenTrade(const int dir, const double slLevel, const double atr, const string tag, const int score)
{
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(ask <= 0 || bid <= 0)
      return false;
   double price     = (dir == 1) ? ask : bid;
   double stopLevel = (double)SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;

   double slDist  = (dir == 1) ? price - slLevel : slLevel - price;
   double minDist = MathMax(InpMinSL_ATR * atr, stopLevel + 5 * _Point);
   if(slDist < minDist)
      slDist = minDist;
   if(slDist > InpMaxSL_ATR * atr)
   {
      Print(tag, " : stop trop large (", DoubleToString(slDist / atr, 1), " ATR) - trade ignoré.");
      return false;
   }

   double riskPct = InpRiskPercent * g_riskMult;
   double lots    = CalcLots(slDist, riskPct);
   if(lots <= 0)
      return false;

   double sl = NormalizeDouble((dir == 1) ? price - slDist : price + slDist, _Digits);
   double tp = NormalizeDouble((dir == 1) ? price + InpTP2_R * slDist : price - InpTP2_R * slDist, _Digits);

   ENUM_ORDER_TYPE type = (dir == 1) ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   double margin = 0.0;
   if(OrderCalcMargin(type, _Symbol, lots, price, margin) &&
      margin > AccountInfoDouble(ACCOUNT_MARGIN_FREE) * 0.9)
   {
      Print(tag, " : marge insuffisante pour ", DoubleToString(lots, 2), " lot(s).");
      return false;
   }

   string comment = StringFormat("GB-%s S%d", tag, score);
   bool ok = (dir == 1) ? trade.Buy(lots, _Symbol, price, sl, tp, comment)
                        : trade.Sell(lots, _Symbol, price, sl, tp, comment);
   uint rc = trade.ResultRetcode();
   if(ok && (rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_DONE_PARTIAL || rc == TRADE_RETCODE_PLACED))
   {
      double equity   = AccountInfoDouble(ACCOUNT_EQUITY);
      double realRisk = (equity > 0) ? lots * LossPerLot(slDist) / equity * 100.0 : riskPct;
      Notify(StringFormat("%s (%s) %s lot(s) à %s | SL %s | TP %s | score %d/10 | risque %.2f%%",
                          (dir == 1) ? "ACHAT" : "VENTE", (tag == "PB") ? "pullback" : "cassure",
                          DoubleToString(lots, 2), DoubleToString(price, _Digits),
                          DoubleToString(sl, _Digits), DoubleToString(tp, _Digits), score, realRisk));
      return true;
   }
   Print(tag, " : ordre refusé - ", trade.ResultRetcodeDescription());
   return false;
}

bool ClosePartial(const ulong ticket, const double vol)
{
   if((ENUM_ACCOUNT_MARGIN_MODE)AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
      return trade.PositionClosePartial(ticket, vol);
   return trade.PositionClosePartial(_Symbol, vol);
}

// Stop et volume d'origine d'une position (lus dans l'historique, survit aux redémarrages)
bool GetInitInfo(const ulong ticket, const ulong posId, double &initSL, double &initVol)
{
   int n = ArraySize(g_posCache);
   for(int i = 0; i < n; i++)
   {
      if(g_posCache[i].ticket == ticket)
      {
         initSL  = g_posCache[i].initSL;
         initVol = g_posCache[i].initVol;
         return true;
      }
   }
   if(!HistorySelectByPosition(posId))
      return false;
   int   total     = HistoryOrdersTotal();
   ulong first     = 0;
   long  firstTime = 0;
   for(int i = 0; i < total; i++)
   {
      ulong o = HistoryOrderGetTicket(i);
      if(o == 0)
         continue;
      if(o == posId)
      {
         first = o;
         break;
      }
      long t = HistoryOrderGetInteger(o, ORDER_TIME_SETUP_MSC);
      if(first == 0 || t < firstTime)
      {
         first     = o;
         firstTime = t;
      }
   }
   if(first == 0)
      return false;
   initSL  = HistoryOrderGetDouble(first, ORDER_SL);
   initVol = HistoryOrderGetDouble(first, ORDER_VOLUME_INITIAL);
   if(initSL <= 0 || initVol <= 0)
      return false;
   ArrayResize(g_posCache, n + 1);
   g_posCache[n].ticket  = ticket;
   g_posCache[n].initSL  = initSL;
   g_posCache[n].initVol = initVol;
   return true;
}

// TP partiel, break-even, trailing, sortie par le temps, fermeture du vendredi
void ManagePositions()
{
   double atr;
   if(!Val(hAtrE, 0, 1, atr) || atr <= 0)
      return;
   double bid       = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask       = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double stopLevel = (double)SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
   double freeze    = (double)SymbolInfoInteger(_Symbol, SYMBOL_TRADE_FREEZE_LEVEL) * _Point;
   double minGap    = MathMax(stopLevel, freeze) + _Point;
   double step      = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double minL      = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   if(step <= 0)
      step = 0.01;

   bool fridayClose = false;
   if(InpCloseFriday)
   {
      MqlDateTime g;
      TimeToStruct(ServerToGMT(TimeCurrent()), g);
      fridayClose = (g.day_of_week == 5 && g.hour >= InpFridayCloseGMT);
   }

   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol)
         continue;
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;

      bool     isBuy    = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
      double   open     = PositionGetDouble(POSITION_PRICE_OPEN);
      double   sl       = PositionGetDouble(POSITION_SL);
      double   tp       = PositionGetDouble(POSITION_TP);
      double   vol      = PositionGetDouble(POSITION_VOLUME);
      ulong    posId    = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
      datetime openTime = (datetime)PositionGetInteger(POSITION_TIME);
      double   profit   = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      string   money    = DoubleToString(profit, 2) + " " + AccountInfoString(ACCOUNT_CURRENCY);

      if(fridayClose)
      {
         if(trade.PositionClose(ticket))
            Notify("fermeture avant le week-end | résultat " + money);
         continue;
      }

      double initSL  = 0.0;
      double initVol = 0.0;
      if(!GetInitInfo(ticket, posId, initSL, initVol))
      {
         initSL  = sl;
         initVol = vol;
      }
      double R = isBuy ? open - initSL : initSL - open;
      if(R <= 0)
         continue;

      double gain        = isBuy ? bid - open : open - ask;
      bool   partialDone = (vol < initVol - step / 2.0);
      bool   slSecured   = isBuy ? (sl >= open) : (sl > 0 && sl <= open);
      bool   tp1Hit      = (gain >= InpTP1_R * R);
      bool   active      = tp1Hit || partialDone || slSecured;

      // 1) TP partiel
      if(tp1Hit && !partialDone && InpTP1_ClosePct > 0 && !(ticket == g_pfTicket && g_pfCount >= 3))
      {
         double closeVol = NormalizeLots(MathFloor(initVol * InpTP1_ClosePct / 100.0 / step + 1e-9) * step);
         if(closeVol >= minL && vol - closeVol >= minL - 1e-9)
         {
            if(ClosePartial(ticket, closeVol))
            {
               Notify("TP partiel : " + DoubleToString(closeVol, 2) + " lot(s) encaissé(s) à +" +
                      DoubleToString(gain / R, 1) + "R");
               continue;
            }
            if(g_pfTicket != ticket)
            {
               g_pfTicket = ticket;
               g_pfCount  = 0;
            }
            g_pfCount++;
         }
      }

      // 2) Break-even
      if(active)
      {
         double be     = NormalizeDouble(isBuy ? open + InpBE_R * R : open - InpBE_R * R, _Digits);
         bool   need   = isBuy ? (sl < be - _Point) : (sl == 0 || sl > be + _Point);
         bool   okDist = isBuy ? (bid - be >= minGap) : (be - ask >= minGap);
         if(need && okDist)
         {
            if(trade.PositionModify(ticket, be, tp))
            {
               Notify("stop remonté au point d'entrée : trade sécurisé");
               sl = be;
            }
         }
      }

      // 3) Trailing stop (seulement au-delà du point d'entrée)
      if(active && InpTrailATR > 0)
      {
         double nsl      = NormalizeDouble(isBuy ? bid - InpTrailATR * atr : ask + InpTrailATR * atr, _Digits);
         bool   better   = isBuy ? (nsl > sl + 0.1 * atr) : (sl == 0 || nsl < sl - 0.1 * atr);
         bool   beyondBE = isBuy ? (nsl >= open) : (nsl <= open);
         bool   okDist   = isBuy ? (bid - nsl >= minGap) : (nsl - ask >= minGap);
         if(better && beyondBE && okDist)
            trade.PositionModify(ticket, nsl, tp);
      }

      // 4) Sortie par le temps si le trade ne décolle pas
      if(InpMaxBarsInTrade > 0 && !active)
      {
         int bars = iBarShift(_Symbol, InpEntryTF, openTime);
         if(bars >= InpMaxBarsInTrade)
         {
            if(trade.PositionClose(ticket))
               Notify("sortie par le temps (" + IntegerToString(bars) + " bougies sans décoller) | résultat " + money);
         }
      }
   }
}

//+------------------------------------------------------------------+
//| DÉCISION D'ENTRÉE                                                |
//+------------------------------------------------------------------+
void CheckEntries(const Analysis &a)
{
   string why = "";
   if(!CanTrade(why))
   {
      g_status = why;
      return;
   }
   if(CountMyPositions() > 0)
   {
      g_status = "position en cours de gestion";
      return;
   }
   g_status = "analyse OK - en attente d'un signal";
   string stamp = TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES);

   // Stratégie B : cassure du range asiatique
   if(InpUseBreakout)
   {
      int    dir     = 0;
      double slLevel = 0.0;
      if(BreakoutSignal(a.atr, a.atrD, dir, slLevel))
      {
         int    sc   = (dir == 1) ? a.scoreBuy : a.scoreSell;
         string side = (dir == 1) ? "achat" : "vente";
         if(!DirectionAllowed(dir, a))
            g_lastSignal = stamp + " cassure " + side + " refusée (tendance/volatilité)";
         else if(sc < InpMinScoreBO)
            g_lastSignal = stamp + " cassure " + side + " refusée (score " + IntegerToString(sc) + "/10)";
         else if(OpenTrade(dir, slLevel, a.atr, "BO", sc))
         {
            g_lastBreakoutDay = GMTDayStart();
            g_lastSignal      = stamp + " cassure " + side + " EXÉCUTÉE (score " + IntegerToString(sc) + "/10)";
            g_status          = "position ouverte";
            return;
         }
         else
            g_lastSignal = stamp + " cassure " + side + " valide mais ordre non passé (voir Journal)";
      }
   }

   // Stratégie A : pullback dans la tendance
   if(InpUsePullback)
   {
      for(int k = 0; k < 2; k++)
      {
         int    dir     = (k == 0) ? 1 : -1;
         double slLevel = 0.0;
         if(!PullbackSignal(dir, a.atr, slLevel))
            continue;
         int    sc   = (dir == 1) ? a.scoreBuy : a.scoreSell;
         string side = (dir == 1) ? "achat" : "vente";
         if(!DirectionAllowed(dir, a))
         {
            g_lastSignal = stamp + " pullback " + side + " refusé (tendance/volatilité)";
            continue;
         }
         if(sc < InpMinScorePB)
         {
            g_lastSignal = stamp + " pullback " + side + " refusé (score " + IntegerToString(sc) + "/10)";
            continue;
         }
         if(OpenTrade(dir, slLevel, a.atr, "PB", sc))
         {
            g_lastSignal = stamp + " pullback " + side + " EXÉCUTÉ (score " + IntegerToString(sc) + "/10)";
            g_status     = "position ouverte";
            return;
         }
         g_lastSignal = stamp + " pullback " + side + " valide mais ordre non passé (voir Journal)";
      }
   }
}

//+------------------------------------------------------------------+
//| PANNEAU D'ANALYSE SUR LE GRAPHIQUE                               |
//+------------------------------------------------------------------+
void DrawPanel(const Analysis &a)
{
   if(!InpShowPanel)
      return;
   if(g_isTester && !MQLInfoInteger(MQL_VISUAL_MODE))
      return;
   string news = "";
   NewsBlocked(news);
   double spread = SymbolInfoDouble(_Symbol, SYMBOL_ASK) - SymbolInfoDouble(_Symbol, SYMBOL_BID);
   MqlDateTime g;
   TimeToStruct(ServerToGMT(TimeCurrent()), g);
   string volTxt = "normale";
   if(a.volRatio < InpVolMin)
      volTxt = "trop calme";
   if(a.volRatio > InpVolMax)
      volTxt = "trop agitée";

   string s = "";
   s += "=========== GOLDBOT PRO v2.1 ===========\n";
   s += StringFormat("Tendance %s : %s   |   Tendance %s : %s\n",
                     TFName(InpHighTF), TrendTxt(a.trendH), TFName(InpMidTF), TrendTxt(a.trendM));
   s += StringFormat("ADX %s : %.1f (%s)   DI+ %.1f / DI- %.1f\n", TFName(InpMidTF), a.adx,
                     (a.adx >= InpADXMin) ? "tendance forte" : "tendance faible", a.diPlus, a.diMinus);
   s += StringFormat("Structure %s : %s\n", TFName(InpEntryTF), StructTxt(a.structure));
   s += StringFormat("RSI : %.1f   |   MACD : %s\n", a.rsi1,
                     (a.macdH1 > a.macdH2) ? "momentum haussier" : "momentum baissier");
   s += StringFormat("Pivot du jour : %s (prix %s)\n", DoubleToString(a.pivot, _Digits),
                     (a.close1 > a.pivot) ? "au-dessus" : "en dessous");
   s += StringFormat("Volatilité : %.2fx (%s)   |   Spread : %s\n", a.volRatio, volTxt,
                     DoubleToString(spread, _Digits));
   s += StringFormat("Session : %s (GMT %02d:%02d)\n", SessionOK() ? "OUVERTE" : "FERMÉE", g.hour, g.min);
   s += "News USD : " + news + "\n";
   s += "----------------------------------------\n";
   s += StringFormat("SCORE ACHAT : %d/10   |   SCORE VENTE : %d/10\n", a.scoreBuy, a.scoreSell);
   s += "Statut : " + g_status + "\n";
   s += "Dernier signal : " + g_lastSignal + "\n";
   s += "----------------------------------------\n";
   s += StringFormat("Risque par trade : %.2f%%%s\n", InpRiskPercent * g_riskMult,
                     (g_riskMult < 1.0) ? " (réduit après des pertes)" : "");
   s += StringFormat("Jour : %+.2f%%   |   Drawdown : %.2f%% (max %.1f%%)\n", g_dailyPnLPct, g_ddPct, InpMaxDDPct);
   s += StringFormat("Trades du jour : %d/%d   |   Pertes du jour : %d/%d   |   Pertes de suite : %d\n",
                     g_tradesToday, InpMaxTradesPerDay, g_lossesToday, InpMaxLossesPerDay, g_consecLosses);
   s += "Notifications téléphone : ";
   if(!InpPushNotify)
      s += "désactivées\n";
   else if(TerminalInfoInteger(TERMINAL_NOTIFICATIONS_ENABLED))
      s += "actives\n";
   else
      s += "NON CONFIGURÉES (Outils > Options > Notifications)\n";
   Comment(s);
}

//+------------------------------------------------------------------+
//| ÉVÉNEMENTS                                                       |
//+------------------------------------------------------------------+
int OnInit()
{
   g_isTester = (bool)MQLInfoInteger(MQL_TESTER);

   if(InpRiskPercent <= 0 || InpRiskPercent > 3.0)
   {
      Alert("GoldBot : le risque par trade doit être compris entre 0.1 et 3 %.");
      return INIT_PARAMETERS_INCORRECT;
   }
   if(InpTP2_R <= InpTP1_R || InpTP1_R <= 0)
   {
      Alert("GoldBot : le TP final doit être plus loin que le TP partiel.");
      return INIT_PARAMETERS_INCORRECT;
   }
   if(InpMinSL_ATR <= 0 || InpMaxSL_ATR <= InpMinSL_ATR || InpPullbackBars < 2 || InpSwingStrength < 1)
   {
      Alert("GoldBot : paramètres de stop ou de structure incorrects.");
      return INIT_PARAMETERS_INCORRECT;
   }
   if(InpMaxRiskMinLot < 0 || InpMaxRiskMinLot > 3.0)
   {
      Alert("GoldBot : le risque max avec le lot minimum doit être compris entre 0 et 3 %.");
      return INIT_PARAMETERS_INCORRECT;
   }

   hEmaFastE = iMA(_Symbol, InpEntryTF, InpEmaFast, 0, MODE_EMA, PRICE_CLOSE);
   hEmaSlowE = iMA(_Symbol, InpEntryTF, InpEmaSlow, 0, MODE_EMA, PRICE_CLOSE);
   hRsiE     = iRSI(_Symbol, InpEntryTF, InpRSIPeriod, PRICE_CLOSE);
   hMacdE    = iMACD(_Symbol, InpEntryTF, 12, 26, 9, PRICE_CLOSE);
   hAtrE     = iATR(_Symbol, InpEntryTF, InpATRPeriod);
   hEmaFM    = iMA(_Symbol, InpMidTF, InpEmaTrendFast, 0, MODE_EMA, PRICE_CLOSE);
   hEmaSM    = iMA(_Symbol, InpMidTF, InpEmaTrendSlow, 0, MODE_EMA, PRICE_CLOSE);
   hAdxM     = iADX(_Symbol, InpMidTF, InpADXPeriod);
   hEmaFH    = iMA(_Symbol, InpHighTF, InpEmaTrendFast, 0, MODE_EMA, PRICE_CLOSE);
   hEmaSH    = iMA(_Symbol, InpHighTF, InpEmaTrendSlow, 0, MODE_EMA, PRICE_CLOSE);
   hAtrD     = iATR(_Symbol, PERIOD_D1, InpATRPeriod);

   if(hEmaFastE == INVALID_HANDLE || hEmaSlowE == INVALID_HANDLE || hRsiE == INVALID_HANDLE ||
      hMacdE == INVALID_HANDLE || hAtrE == INVALID_HANDLE || hEmaFM == INVALID_HANDLE ||
      hEmaSM == INVALID_HANDLE || hAdxM == INVALID_HANDLE || hEmaFH == INVALID_HANDLE ||
      hEmaSH == INVALID_HANDLE || hAtrD == INVALID_HANDLE)
   {
      Print("GoldBot : erreur de création des indicateurs.");
      return INIT_FAILED;
   }

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   trade.SetDeviationInPoints((ulong)MathMax(10.0, MathRound(0.30 / _Point)));
   trade.LogLevel(LOG_LEVEL_ERRORS);

   // Plus haut du capital (gardé entre les redémarrages, sauf dans le testeur)
   g_peakGV = "GoldBot_Peak_" + IntegerToString((long)InpMagic);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   g_peak = equity;
   if(!g_isTester && !InpResetPeak && GlobalVariableCheck(g_peakGV))
      g_peak = MathMax(equity, GlobalVariableGet(g_peakGV));
   if(!g_isTester)
      GlobalVariableSet(g_peakGV, g_peak);

   DetectGMTOffset();
   g_lastBar = iTime(_Symbol, InpEntryTF, 0); // attend la prochaine bougie avant d'entrer
   UpdateRiskState();

   string up = _Symbol;
   StringToUpper(up);
   if(StringFind(up, "XAU") < 0 && StringFind(up, "GOLD") < 0)
      Print("Attention : GoldBot est conçu pour l'or (XAUUSD). Symbole actuel : ", _Symbol);

   Print("GoldBot Pro démarré sur ", _Symbol, " | décalage GMT du serveur : ", g_gmtOffset,
         " h | risque ", DoubleToString(InpRiskPercent, 2), "% par trade");

   if(InpPushNotify && !g_isTester)
   {
      if(!TerminalInfoInteger(TERMINAL_NOTIFICATIONS_ENABLED))
         Print("Notifications téléphone non configurées : Outils > Options > Notifications, "
               "coche l'option et entre ton MetaQuotes ID (appli MT5 du téléphone > Paramètres).");
      else
      {
         bool demo = (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO);
         Notify(StringFormat("démarré sur compte %s | capital %s %s | risque %.2f%% par trade",
                             demo ? "DÉMO" : "RÉEL", DoubleToString(equity, 2),
                             AccountInfoString(ACCOUNT_CURRENCY), InpRiskPercent));
      }
   }
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(hEmaFastE != INVALID_HANDLE) IndicatorRelease(hEmaFastE);
   if(hEmaSlowE != INVALID_HANDLE) IndicatorRelease(hEmaSlowE);
   if(hRsiE != INVALID_HANDLE)     IndicatorRelease(hRsiE);
   if(hMacdE != INVALID_HANDLE)    IndicatorRelease(hMacdE);
   if(hAtrE != INVALID_HANDLE)     IndicatorRelease(hAtrE);
   if(hEmaFM != INVALID_HANDLE)    IndicatorRelease(hEmaFM);
   if(hEmaSM != INVALID_HANDLE)    IndicatorRelease(hEmaSM);
   if(hAdxM != INVALID_HANDLE)     IndicatorRelease(hAdxM);
   if(hEmaFH != INVALID_HANDLE)    IndicatorRelease(hEmaFH);
   if(hEmaSH != INVALID_HANDLE)    IndicatorRelease(hEmaSH);
   if(hAtrD != INVALID_HANDLE)     IndicatorRelease(hAtrD);
   Comment("");

   // Prévenir sur le téléphone si le bot s'arrête (sauf changement de réglages ou d'UT)
   string why = "";
   if(reason == REASON_REMOVE)
      why = "retiré du graphique";
   else if(reason == REASON_CHARTCLOSE)
      why = "graphique fermé";
   else if(reason == REASON_CLOSE)
      why = "MetaTrader fermé";
   else if(reason == REASON_ACCOUNT)
      why = "changement de compte";
   else if(reason == REASON_TEMPLATE)
      why = "modèle de graphique changé";
   if(why != "")
      Notify("ARRÊTÉ (" + why + ") : le bot ne surveille plus le marché");
}

// Notifie les sorties faites par le courtier (stop, objectif) ou à la main
void OnTradeTransaction(const MqlTradeTransaction &trans, const MqlTradeRequest &request,
                        const MqlTradeResult &result)
{
   if(trans.type != TRADE_TRANSACTION_DEAL_ADD || trans.deal == 0)
      return;
   if(!HistoryDealSelect(trans.deal))
      return;
   if(HistoryDealGetString(trans.deal, DEAL_SYMBOL) != _Symbol)
      return;
   if((ulong)HistoryDealGetInteger(trans.deal, DEAL_MAGIC) != InpMagic)
      return;
   long entry = HistoryDealGetInteger(trans.deal, DEAL_ENTRY);
   if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY)
      return;
   long reason = HistoryDealGetInteger(trans.deal, DEAL_REASON);
   if(reason == DEAL_REASON_EXPERT)
      return; // sorties décidées par le bot : déjà notifiées

   double p = HistoryDealGetDouble(trans.deal, DEAL_PROFIT) + HistoryDealGetDouble(trans.deal, DEAL_SWAP) +
              HistoryDealGetDouble(trans.deal, DEAL_COMMISSION);
   string what = "position fermée";
   if(reason == DEAL_REASON_SL)
      what = (p >= 0) ? "stop suiveur touché (gain sécurisé)" : "stop loss touché";
   else if(reason == DEAL_REASON_TP)
      what = "objectif final atteint";
   else if(reason == DEAL_REASON_SO)
      what = "stop out du courtier";
   else if(reason == DEAL_REASON_CLIENT || reason == DEAL_REASON_MOBILE || reason == DEAL_REASON_WEB)
      what = "fermeture manuelle";
   Notify(what + " | résultat " + DoubleToString(p, 2) + " " + AccountInfoString(ACCOUNT_CURRENCY));
}

void OnTick()
{
   // Gestion des positions à chaque tick
   ManagePositions();

   // Analyse et entrées à chaque nouvelle bougie
   datetime bar = iTime(_Symbol, InpEntryTF, 0);
   if(bar != 0 && bar != g_lastBar)
   {
      g_lastBar = bar;
      DetectGMTOffset();
      ArrayResize(g_posCache, 0);
      UpdateRiskState();
      Analysis a;
      Analyze(a);
      if(a.valid)
      {
         g_lastAnalysis = a;
         g_hasAnalysis  = true;
         CheckEntries(a);
      }
   }

   // Panneau (au plus une fois par seconde)
   if(!g_hasAnalysis)
   {
      Analysis b;
      Analyze(b);
      if(b.valid)
      {
         g_lastAnalysis = b;
         g_hasAnalysis  = true;
      }
   }
   static datetime lastPanel = 0;
   if(g_hasAnalysis && TimeCurrent() != lastPanel)
   {
      lastPanel = TimeCurrent();
      DrawPanel(g_lastAnalysis);
   }
}

// Critère personnalisé pour l'optimisation (profit factor x nb de trades x drawdown)
double OnTester()
{
   double trades = TesterStatistics(STAT_TRADES);
   double pf     = TesterStatistics(STAT_PROFIT_FACTOR);
   double dd     = TesterStatistics(STAT_EQUITY_DDREL_PERCENT);
   double profit = TesterStatistics(STAT_PROFIT);
   if(trades < 30 || profit <= 0)
      return 0.0;
   return (pf - 1.0) * MathSqrt(trades) * (1.0 - MathMin(dd, 99.0) / 100.0);
}
//+------------------------------------------------------------------+

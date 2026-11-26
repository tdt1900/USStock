# USStock Core Moat & Free-Roll Swing HUD for thinkorswim (ToS)
# Usage: Charts -> Studies -> Edit Studies -> Create -> Paste & Save as "USStock_Swing_HUD"

declare upper;

input AccountEquity = 100000;
input RiskPct = 0.85;
input MaxSinglePosPct = 30.0;
input LockProfitR = 2.0;
input MinAdrPct = 2.2;
input ShowMovingAverages = yes;
input ShowRSBlueDot = yes;

# --- 1. Moving Averages ---
plot EMA10 = ExpAverage(close, 10);
plot EMA20 = ExpAverage(close, 20);
plot EMA21 = ExpAverage(close, 21);
plot SMA50 = Average(close, 50);
plot SMA200 = Average(close, 200);

EMA10.SetHiding(!ShowMovingAverages);
EMA20.SetHiding(!ShowMovingAverages);
EMA21.SetHiding(!ShowMovingAverages);
SMA50.SetHiding(!ShowMovingAverages);
SMA200.SetHiding(!ShowMovingAverages);

EMA10.SetDefaultColor(Color.CYAN);
EMA20.SetDefaultColor(Color.YELLOW);
EMA21.SetDefaultColor(Color.DARK_ORANGE);
SMA50.SetDefaultColor(Color.MAGENTA);
SMA200.SetDefaultColor(Color.WHITE);
SMA50.SetLineWeight(2);
SMA200.SetLineWeight(2);

# --- 2. Core Volatility, RVOL & Extension Metrics ---
def dailyRangePct = if low > 0 then (high / low - 1.0) * 100.0 else 0;
def adr20 = Average(dailyRangePct, 20);
def adr5 = Average(dailyRangePct, 5);
def tightRatio = if adr20 > 0 then adr5 / adr20 else 1.0;

def atr14 = ATR(14);
def dist20Atr = if atr14 > 0 then (close - EMA20) / atr14 else 0;

def volSma20 = Average(volume, 20);
def rvol = if volSma20 > 0 then volume / volSma20 else 0;
def dvol20M = Average(close * volume, 20) / 1000000.0;

# --- 3. RS Blue Dot vs SPY (60-Day RS New High Before Price Breakout) ---
def spyClose = close("SPY");
def rsLine = if spyClose > 0 then close / spyClose else 0;
def rsHigh60 = Highest(rsLine, 60);
def priceHigh60 = Highest(high, 60);
def isRsNewHigh = rsLine >= rsHigh60 * 0.998;
def isRsBlueDot = ShowRSBlueDot and isRsNewHigh and (close < priceHigh60 * 0.99);

plot RSBlueDot = if isRsBlueDot then low * 0.988 else Double.NaN;
RSBlueDot.SetPaintingStrategy(PaintingStrategy.POINTS);
RSBlueDot.SetLineWeight(4);
RSBlueDot.SetDefaultColor(CreateColor(56, 189, 248));

# --- 4. Position Sizing & +2.0R Free-Roll Target ---
def low3 = Lowest(low, 3);
def baseStop = if close > EMA20 then Min(low3, EMA20) * 0.995 else low3 * 0.995;
def structStop = if baseStop < close then baseStop else close * (1.0 - adr20 / 100.0);
def riskPerShare = Max(0.01, close - structStop);
def stopVsAdr = if adr20 > 0 then ((riskPerShare / close) * 100.0) / adr20 else 1.0;

def riskDollars = AccountEquity * (RiskPct / 100.0);
def rawShares = Floor(riskDollars / riskPerShare);
def maxCapShares = Floor((AccountEquity * (MaxSinglePosPct / 100.0)) / close);
def recShares = Min(rawShares, maxCapShares);
def freeRollTarget = close + LockProfitR * riskPerShare;

# --- 5. Top-Left HUD Labels ---
AddLabel(yes,
    "ADR20: " + Round(adr20, 2) + "% | DVol: $" + Round(dvol20M, 0) + "M | Tight: " + Round(tightRatio, 2),
    if adr20 >= MinAdrPct and dvol20M >= 80 then Color.GREEN else Color.GRAY
);

AddLabel(yes,
    "RVOL: " + Round(rvol, 2) + "x | Dist20E: " + (if dist20Atr >= 0 then "+" else "") + Round(dist20Atr, 2) + "x ATR",
    if dist20Atr > 2.0 then Color.RED else if dist20Atr >= 1.5 then Color.YELLOW else Color.GREEN
);

AddLabel(yes,
    "ToS (" + RiskPct + "% Risk): " + recShares + " sh | Stop: $" + Round(structStop, 2) + " (" + Round(stopVsAdr, 2) + "x ADR) | +" + LockProfitR + "R FreeRoll: $" + Round(freeRollTarget, 2),
    if stopVsAdr <= 1.2 and dist20Atr <= 2.0 then Color.CYAN else Color.ORANGE
);

AddLabel(isRsBlueDot, "★ RS BLUE DOT (60D RS High)", CreateColor(56, 189, 248));

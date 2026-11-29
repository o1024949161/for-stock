# -*- coding: utf-8 -*-
"""enh_signal3.py — 국장 추가 신호 «조합» 검증(일봉 볼린저 스퀴즈 돌파·일봉/주봉 MACD 골든크로스)."""
import os, sys, numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest")); os.chdir(ROOT)
import yf_adapter as Y, enh_variants as EV, enh_signal2 as E2
kr_now, us150, allkr, PX = EV.load()
k = PX["^KS11"].index
dates = pd.DatetimeIndex(sorted({k[k <= f][-1] for f in pd.date_range("2017-11-03", "2026-11-27", freq="W-FRI") if (k <= f).any()}))
E2.ES_DATES = list(dates)
P = E2.panel(allkr, PX, dates); P = P[(P.vol20 >= 200_000) & (P.close >= 1000) & (P.amt20 >= 10e8)].copy()
g = P.groupby("t"); P["mom"] = (g["m12_1"].rank(pct=True) + g["m6_1"].rank(pct=True) + g["slope"].rank(pct=True)) / 3; P["ok"] = P["ok2"]
P["macd_gc_any"] = ((P["macd_gc_d"] + P["macd_gc_w"]) > 0).astype(int)
b4 = ["s_hi", "s_cloud", "s_gc", "s_px"]
V = [("기준안", b4, 2), ("+일봉 볼린저 스퀴즈", b4 + ["bb_sq_d"], 2), ("+일봉 MACD GC", b4 + ["macd_gc_d"], 2),
     ("+일봉 볼린저 스퀴즈 +일봉 MACD GC", b4 + ["bb_sq_d", "macd_gc_d"], 2), ("+일봉 볼린저 스퀴즈 +일봉 MACD GC (≥3)", b4 + ["bb_sq_d", "macd_gc_d"], 3),
     ("+일봉 볼린저 스퀴즈 +MACD GC(일·주 중 하나)", b4 + ["bb_sq_d", "macd_gc_any"], 2),
     ("+일봉 볼린저 스퀴즈 +일봉·주봉 MACD GC 각각", b4 + ["bb_sq_d", "macd_gc_d", "macd_gc_w"], 2),
     ("+일봉 볼린저 스퀴즈 +일봉 MACD GC +주봉 볼린저 상단", b4 + ["bb_sq_d", "macd_gc_d", "bb_up_w"], 2)]
L = []
for nm, cols, kmin in V:
    Q = P.copy(); s = Q[cols].sum(axis=1); Q["score"] = np.where(s >= kmin, s + Q["mom"] * 0.99, np.nan)
    for stp in (0.15,):
        R = E2.simulate(Q, PX, PX["^KS11"]["Close"], .0025, stop=stp)
        L.append("  " + E2._fmt(nm, R))
        yrs = {str(y): round(((1 + gg.r).prod() - 1) * 100) for y, gg in R.groupby(R.index.year)}
        L.append("      연도별: " + " · ".join(f"{y} {v:+d}%" for y, v in yrs.items()))
txt = "국장 추가 신호 조합 — 손절 −15% · 2주 · 3종\n" + "\n".join(L)
open(os.path.join(ROOT, "backtest", "enh_signal3_report.txt"), "w").write(txt); print(txt)

# -*- coding: utf-8 -*-
"""enh_final.py — ★v71 최종안 안정성(3종 vs 5종) 검증.
  국장: 풀(20일 평균 거래량 20만·주가 1,000원·거래대금 10억) · 필터 2개 · 5신호(52주/전고점·20선 구름·20×60·캔들 구름·일봉 MACD GC) 개수 순(≥2) · 손절 −15%
  미장: 거래대금 상위 300 · 필터 2개 · 합성 모멘텀 순위 · 손절 −25%"""
import os, sys, numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest")); os.chdir(ROOT)
import yf_adapter as Y, enh_variants as EV, enh_signal as ES, enh_signal2 as E2
kr_now, us150, allkr, PX = EV.load()
usall = ES.us300(None)
for s in usall:
    if s not in PX:
        try:
            d = Y._tz_naive(Y._chart_raw(s, EV.RNG, "1d"))
            if d is not None and len(d) > 300: PX[s] = d[["Open", "High", "Low", "Close", "Volume"]].astype(float)
        except Exception: pass
amt = {s: float((PX[s]["Close"] * PX[s]["Volume"]).tail(20).mean()) for s in usall if s in PX}
us_top = dict(sorted(((s, s) for s in amt), key=lambda kv: -amt[kv[0]])[:300])
k = PX["^KS11"].index
dates = pd.DatetimeIndex(sorted({k[k <= f][-1] for f in pd.date_range("2017-11-03", "2026-11-27", freq="W-FRI") if (k <= f).any()}))
E2.ES_DATES = list(dates)
P = E2.panel(allkr, PX, dates); P = P[(P.vol20 >= 200_000) & (P.close >= 1000) & (P.amt20 >= 10e8)].copy()
U = E2.panel(us_top, PX, dates)
for Q in (P, U):
    g = Q.groupby("t"); Q["mom"] = (g["m12_1"].rank(pct=True) + g["m6_1"].rank(pct=True) + g["slope"].rank(pct=True)) / 3; Q["ok"] = Q["ok2"]
s5 = P[["s_hi", "s_cloud", "s_gc", "s_px", "macd_gc_d"]].sum(axis=1)
P["score"] = np.where(s5 >= 2, s5 + P["mom"] * 0.99, np.nan)
U["score"] = U["mom"]
L = []
for mk, Q, b, cost, stp in (("국장", P, PX["^KS11"]["Close"], .0025, .15), ("미장", U, PX["^GSPC"]["Close"], .001, .25)):
    L.append(f"\n■ {mk}")
    for N, buf in ((3, 10), (5, 10), (5, 15), (7, 20)):
        R = E2.simulate(Q, PX, b, cost, N=N, buf=buf, stop=stp)
        yrs = {str(y): round(((1 + gg.r).prod() - 1) * 100) for y, gg in R.groupby(R.index.year)}
        neg = sum(1 for v in yrs.values() if v < 0)
        L.append("  " + E2._fmt(f"{N}종 · 버퍼 {buf}", R) + f" · 평균 {R.n.mean():.1f}종 · 손실 연도 {neg}")
        L.append("      연도별: " + " · ".join(f"{y} {v:+d}%" for y, v in yrs.items()))
txt = "★v71 최종안 안정성 — 2017-11 ~ 2026-11 · 2주 점검 · 지수 200일선 가동 조건\n" + "\n".join(L)
open(os.path.join(ROOT, "backtest", "enh_final_report.txt"), "w").write(txt); print(txt)

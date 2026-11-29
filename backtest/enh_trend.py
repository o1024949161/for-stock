# -*- coding: utf-8 -*-
"""enh_trend.py — ★v71 «추세 확인 필터» 검증(2026-11-27 사용자 지적: 20일선 하락·이평 하향 이탈 종목이 선정됨)
  T1 20일선 상승(5일 전보다 높음) · T2 +종가 ≥ 20일선 · T3 +주봉 종가 ≥ 20주선·20주선 상승 · T4 +종가 ≥ 일봉 구름 하단 · T5 +20일선 ≥ 60일선 또는 20일선 구름 위"""
import os, sys, numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest")); os.chdir(ROOT)
import yf_adapter as Y, enh_variants as EV, enh_signal as ES, enh_signal2 as E2
from lib_ind import ichimoku_raw, cloud_at_today


def trend_cols(df):
    F = E2.features2(df)
    c = df["Close"].astype(float); ma20, ma60 = c.rolling(20).mean(), c.rolling(60).mean()
    _, _, sa, sb = ichimoku_raw(df); a, b = cloud_at_today(sa, sb)
    ct, cb = pd.concat([a, b], axis=1).max(axis=1), pd.concat([a, b], axis=1).min(axis=1)
    w = df.resample("W-FRI").agg({"Close": "last"}).dropna()
    w20 = w["Close"].rolling(20).mean()
    W = pd.DataFrame({"w_above": w["Close"] >= w20, "w_up": w20 > w20.shift(1)}).reindex(F.index, method="ffill").fillna(False)
    F["t_up20"] = ma20 > ma20.shift(5)
    F["t_c20"] = c >= ma20
    F["t_w"] = W["w_above"].astype(bool) & W["w_up"].astype(bool)
    F["t_cb"] = c >= cb
    F["t_struct"] = (ma20 >= ma60) | (ma20 >= ct)
    return F


def panel(names2tk, PX, dates):
    rows = []
    for nm, tk in names2tk.items():
        if tk not in PX: continue
        F = trend_cols(PX[tk]); G = F.reindex(dates, method="ffill"); G = G[G.index >= F.index[0]]
        G["name"], G["tk"] = nm, tk; G = G.reset_index(); rows.append(G.rename(columns={G.columns[0]: "t"}))
    return pd.concat(rows, ignore_index=True)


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
P = panel(allkr, PX, dates); P = P[(P.vol20 >= 200_000) & (P.close >= 1000) & (P.amt20 >= 10e8)].copy()
U = panel(us_top, PX, dates)
for Q in (P, U):
    g = Q.groupby("t"); Q["mom"] = (g["m12_1"].rank(pct=True) + g["m6_1"].rank(pct=True) + g["slope"].rank(pct=True)) / 3
s5 = P[["s_hi", "s_cloud", "s_gc", "s_px", "macd_gc_d"]].sum(axis=1)
P["score"] = np.where(s5 >= 2, s5 + P["mom"] * 0.99, np.nan); U["score"] = U["mom"]
T = [("필터 2개(현 시험안)", []), ("T1 +20일선 상승", ["t_up20"]), ("T2 +종가≥20일선", ["t_up20", "t_c20"]),
     ("T3 +주봉 종가≥20주선·20주선 상승", ["t_up20", "t_c20", "t_w"]), ("T4 +종가≥구름 하단", ["t_up20", "t_c20", "t_w", "t_cb"]),
     ("T5 +20선≥60선 또는 20선 구름 위", ["t_up20", "t_c20", "t_w", "t_cb", "t_struct"])]
L = []
for mk, Q, b, cost, stp, Ns in (("국장(5신호 개수 순·손절 −15%)", P, PX["^KS11"]["Close"], .0025, .15, (3, 5)), ("미장(모멘텀 순위·손절 −25%)", U, PX["^GSPC"]["Close"], .001, .25, (5,))):
    L.append(f"\n■ {mk}")
    for nm, cols in T:
        ok = Q["ok2"].astype(bool)
        for c_ in cols: ok &= Q[c_].astype(bool)
        Z = Q.copy(); Z["ok"] = ok
        for N in Ns:
            R = E2.simulate(Z, PX, b, cost, N=N, buf=10, stop=stp)
            yrs = {str(y): round(((1 + gg.r).prod() - 1) * 100) for y, gg in R.groupby(R.index.year)}
            L.append("  " + E2._fmt(f"{nm} · {N}종", R) + f" · 손실 연도 {sum(v < 0 for v in yrs.values())}")
txt = "추세 확인 필터 검증 — 2017-11 ~ 2026-11 · 2주 · 지수 200일선 가동 조건\n" + "\n".join(L)
open(os.path.join(ROOT, "backtest", "enh_trend_report.txt"), "w").write(txt); print(txt)

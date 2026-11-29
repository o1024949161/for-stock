# -*- coding: utf-8 -*-
"""
backtest/enh_signal2.py — ★v71 추가 차트 신호(볼린저·MACD·주봉 가중·거래량) 효과 검증 (2026-11-27 사용자 요청)
  국장 기준안 = 필터 2개 + 4기준 신호 개수 순(≥2) + 손절 −15%   ·   미장 기준안 = 필터 2개 + 모멘텀 순위 + 손절 −25%
  추가 후보를 하나씩 넣어 기준안과 비교한다(2017-11 ~ 2026-11 · 2주 점검 · 3종 · 버퍼 10 · 지수 200일선 가동 조건).
"""
import os, sys, json, time, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest")); os.chdir(ROOT)
import yf_adapter as Y
import enh_variants as EV
import enh_signal as ES


def _extra_tf(df, n_recent):
    c, v = df["Close"].astype(float), df["Volume"].astype(float)
    mid = c.rolling(20).mean(); sd = c.rolling(20).std()
    up, lo = mid + 2 * sd, mid - 2 * sd
    bw = (up - lo) / mid
    squeeze = bw <= bw.rolling(120 if n_recent > 2 else 52, min_periods=40).quantile(0.2)
    brk_up = (c > up) & (c.shift(1) <= up.shift(1))
    bb_sq = (brk_up & squeeze.shift(1).fillna(False).astype(bool)).astype(float).rolling(n_recent, min_periods=1).max() > 0   # 스퀴즈 후 상단 돌파
    bb_up = (c > up).astype(float).rolling(n_recent, min_periods=1).max() > 0                                              # 상단 밴드 돌파(최근)
    bb_mid = (c > mid) & (mid > mid.shift(2))                                                                              # 중심선 위 + 중심선 상승
    e12, e26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    m = e12 - e26; s = m.ewm(span=9, adjust=False).mean(); h = m - s
    gc = ((m > s) & (m.shift(1) <= s.shift(1))).astype(float).rolling(n_recent, min_periods=1).max() > 0                  # MACD 골든크로스(최근)
    macd_up = (m > s) & (h > h.shift(1))                                                                                   # MACD > 시그널 + 히스토그램 증가
    macd0 = m > 0
    volx = (v >= v.rolling(20).mean() * 1.5).astype(float).rolling(n_recent, min_periods=1).max() > 0
    return pd.DataFrame({"bb_sq": bb_sq, "bb_up": bb_up, "bb_mid": bb_mid, "macd_gc": gc, "macd_up": macd_up, "macd0": macd0, "volx": volx}, index=df.index)


def features2(df):
    F = ES.sig_features(df)
    d = _extra_tf(df, 5)
    w = df.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    wx = _extra_tf(w, 2).reindex(F.index, method="ffill").fillna(False)
    for k in d.columns:
        F[k + "_d"] = d[k].astype(int); F[k + "_w"] = wx[k].astype(int)
    return F


def panel(names2tk, PX, dates):
    rows = []
    for nm, tk in names2tk.items():
        if tk not in PX:
            continue
        F = features2(PX[tk])
        G = F.reindex(dates, method="ffill"); G = G[G.index >= F.index[0]]
        G["name"], G["tk"] = nm, tk
        G = G.reset_index(); G = G.rename(columns={G.columns[0]: "t"})
        rows.append(G)
    return pd.concat(rows, ignore_index=True)


def simulate(P, PX, bench, cost, N=3, buf=10, step=2, regime=200, stop=0.25):
    """EV.simulate와 같은 규칙 — 날짜별 그룹을 미리 만들어 빠르게."""
    bma = bench.rolling(regime).mean()
    at = lambda s, t: s.iloc[s.index.searchsorted(t, side="right") - 1]
    P = P[P.ok.astype(bool) & P.score.notna()]
    by = {t: g.sort_values("score", ascending=False) for t, g in P.groupby("t")}
    ts = sorted(set(P.t.unique()) | set()); allts = sorted(P.t.unique())
    ts = sorted(pd.DatetimeIndex(sorted(set(ES_DATES))))[::step]
    hold, ent, out = [], {}, []
    for a, c in zip(ts[:-1], ts[1:]):
        G = by.get(a)
        names = list(G.name) if G is not None else []
        tk = dict(zip(G.name, G.tk)) if G is not None else {}
        rk = {n: i + 1 for i, n in enumerate(names)}
        on = at(bench, a) > at(bma, a)
        keep = [h for h in hold if rk.get(h, 999) <= buf] if on else []
        new = (keep + [n for n in names if n not in keep][:max(0, N - len(keep))]) if on else []
        for n in new:
            if n not in keep:
                ent[n] = (tk[n], at(PX[tk[n]]["Close"], a))
        cst = cost / 2 * len(set(new) ^ set(hold)) / N
        rets = []
        for n in new:
            t_, e = ent[n]; s = PX[t_]
            p0 = at(s["Close"], a); seg = s.loc[a:c].iloc[1:]
            sp = e * (1 - stop)
            if len(seg) and seg["Low"].min() <= sp:
                rets.append(min(sp, p0) / p0 - 1)
            else:
                rets.append(at(s["Close"], c) / p0 - 1)
        out.append((c, (sum(rets) / N if rets else 0.0) - cst, at(bench, c) / at(bench, a) - 1, len(new)))
        hold = new
    return pd.DataFrame(out, columns=["t", "r", "br", "n"]).set_index("t")


ES_DATES = []


def main():
    global ES_DATES
    kr_now, us150, allkr, PX = EV.load()
    usall = ES.us300(None)
    for s in usall:
        if s not in PX:
            try:
                d = Y._tz_naive(Y._chart_raw(s, EV.RNG, "1d"))
                if d is not None and len(d) > 300:
                    PX[s] = d[["Open", "High", "Low", "Close", "Volume"]].astype(float)
            except Exception:
                pass
    amt = {s: float((PX[s]["Close"] * PX[s]["Volume"]).tail(20).mean()) for s in usall if s in PX}
    us_top = dict(sorted(((s, s) for s in amt), key=lambda kv: -amt[kv[0]])[:300])
    k = PX["^KS11"].index
    dates = pd.DatetimeIndex(sorted({k[k <= f][-1] for f in pd.date_range("2017-11-03", "2026-11-27", freq="W-FRI") if (k <= f).any()}))
    ES_DATES = list(dates)
    t0 = time.time()
    P_all = panel(allkr, PX, dates)
    P_kr = P_all[(P_all.vol20 >= 200_000) & (P_all.close >= 1000) & (P_all.amt20 >= 10e8)].copy()
    P_us = panel(us_top, PX, dates)
    print(f"패널 {time.time()-t0:.0f}s", flush=True)
    for P in (P_kr, P_us):
        g = P.groupby("t")
        P["mom"] = (g["m12_1"].rank(pct=True) + g["m6_1"].rank(pct=True) + g["slope"].rank(pct=True)) / 3
        P["ok"] = P["ok2"]
    W = lambda P, cols: P[cols].sum(axis=1)
    base4 = ["s_hi", "s_cloud", "s_gc", "s_px"]
    KRV = [("기준안(4기준 개수 순·손절 −15%)", base4, 2, None),
           ("+ 주봉 볼린저 상단 돌파", base4 + ["bb_up_w"], 2, None),
           ("+ 주봉 볼린저 스퀴즈 후 상단 돌파", base4 + ["bb_sq_w"], 2, None),
           ("+ 일봉 볼린저 스퀴즈 후 상단 돌파", base4 + ["bb_sq_d"], 2, None),
           ("+ 주봉 볼린저 중심선 위·상승", base4 + ["bb_mid_w"], 2, None),
           ("+ 일봉 MACD 골든크로스", base4 + ["macd_gc_d"], 2, None),
           ("+ 주봉 MACD 골든크로스", base4 + ["macd_gc_w"], 2, None),
           ("+ 주봉 MACD 시그널 위·히스토그램 증가", base4 + ["macd_up_w"], 2, None),
           ("+ 거래량 급증(20일 평균 1.5배)", base4 + ["volx_d"], 2, None),
           ("주봉 신호 2배 가중", ["s_hi", "s_cloud_d", "s_gc_d", "s_px_d", "s_cloud_w", "s_cloud_w", "s_gc_w", "s_gc_w", "s_px_w", "s_px_w"], 3, None),
           ("필터 추가: 주봉 MACD > 시그널", base4, 2, "macd_up_w"),
           ("필터 추가: 주봉 종가 > 볼린저 중심선", base4, 2, "bb_mid_w"),
           ("+ 주봉 볼린저 중심·주봉 MACD·거래량 3종", base4 + ["bb_mid_w", "macd_up_w", "volx_d"], 3, None)]
    L = ["\n■ 국장(거래량 20만·1,000원·거래대금 10억 · 필터 2개 · 손절 −15%) — 신호 개수 순, 동점 모멘텀"]
    for nm, cols, kmin, filt in KRV:
        P = P_kr.copy(); s = W(P, cols)
        P["score"] = np.where(s >= kmin, s + P["mom"] * 0.99, np.nan)
        if filt:
            P["ok"] = P["ok2"] & P[filt].astype(bool)
        R = simulate(P, PX, PX["^KS11"]["Close"], .0025, stop=0.15)
        L.append("  " + _fmt(nm, R))
    USV = [("기준안(모멘텀 순위·손절 −25%)", None, None),
           ("필터: 주봉 MACD > 시그널", "macd_up_w", None), ("필터: 주봉 종가 > 볼린저 중심선", "bb_mid_w", None),
           ("필터: 일봉 MACD > 0", "macd0_d", None), ("필터: 4기준 신호 1개 이상", None, ("sig", 1)),
           ("동점 처리: 모멘텀 + 신호 개수 가산(0.05/개)", None, ("tie", 0.05))]
    L.append("\n■ 미장(거래대금 상위 300 · 필터 2개 · 손절 −25%) — 모멘텀 순위")
    for nm, filt, mod in USV:
        P = P_us.copy(); P["score"] = P["mom"]
        if filt:
            P["ok"] = P["ok2"] & P[filt].astype(bool)
        if mod and mod[0] == "sig":
            P["ok"] = P["ok2"] & (W(P, base4) >= mod[1])
        if mod and mod[0] == "tie":
            P["score"] = P["mom"] + mod[1] * W(P, base4)
        R = simulate(P, PX, PX["^GSPC"]["Close"], .001, stop=0.25)
        L.append("  " + _fmt(nm, R))
    txt = "추가 차트 신호 검증 — 2017-11 ~ 2026-11 · 2주 점검 · 3종 · 버퍼 10 · 지수 200일선 가동 조건\n" + "\n".join(L)
    open(os.path.join(ROOT, "backtest", "enh_signal2_report.txt"), "w", encoding="utf-8").write(txt)
    print(txt)


def _fmt(nm, R):
    out = []
    for lab, a_, z_ in (("전체", "2017", "2027"), ("17~21", "2017", "2021-12-31"), ("22~26", "2022", "2027")):
        s = EV.stats(R[(R.index >= a_) & (R.index <= z_)], 26)
        out.append(f"{lab} {s['ann']:+6.1f}%(지수 {s['bench']:+5.1f}, 낙폭 {s['mdd']:4.0f})")
    return f"{nm:<34} " + " · ".join(out)


if __name__ == "__main__":
    main()

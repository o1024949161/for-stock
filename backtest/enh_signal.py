# -*- coding: utf-8 -*-
"""
backtest/enh_signal.py — ★v71 강화 카드 «신호 점수» 선정안 백테스트 (2026-11-27 사용자 지정)

  후보 풀   국장: 코스피+코스닥 전 종목 중 «그 시점» 20일 평균 거래량 ≥ 20만 주 (우선주·스팩·리츠·ETF 제외)
            미장: S&P500+대형 ADR 중 현재 20일 거래대금 상위 300(시총 대용 — 생존 편향 있음)
  필터      종가 > 200일선 · 50일선 > 200일선 (주봉 60주선·주봉 구름 조건 삭제)
  신호 점수 (일봉 d / 주봉 w — 주봉은 그 주 금요일 종가 기준)
   ① 52주 신고가 경신(최근 5일) 3 · 전고점(52주 고가, 최근 5일 제외) 5% 이내 접근 또는 최근 3일 돌파 2
   ② 20일선(20주선)이 구름 상단을 상향 돌파(일 5일·주 2주) 3 · 구름 안 + 이평 상승 1  — 이평 하락이면 0
   ③ 20일선×60일선(20주×60주) 골든크로스(일 5일·주 2주) 2 · 크로스 임박(60선 아래 2% 이내 + 20선 상승) 1
   ④ 종가가 구름 상단 상향 돌파(일 3일·주 1주) 2 · 돌파 임박(상단 아래 3% 이내, 구름 하단 위) 1
   점수 ≥ MIN_SCORE 인 종목만, 점수 높은 순(동점은 합성 모멘텀 순)
  운용      기존과 같음 — 3종 · 버퍼 10위(점수 순위) · 2주 점검 · 지수 200일선 가동 조건 · 비상 손절
  (패턴 감지는 종목·시점마다 무거워 백테스트하지 않는다 — 라이브에서 가산점·판독 맥락으로만)
"""
import os, sys, json, time, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest")); os.chdir(ROOT)
import yf_adapter as Y
import screen_plus as SP
import enh_variants as EV
from lib_ind import ichimoku_raw, cloud_at_today


def _sig_tf(df, cross_n, near_n, slope_n, hi=True):
    """한 시간축(일봉 또는 주봉)의 신호 점수 컬럼들."""
    c, h = df["Close"].astype(float), df["High"].astype(float)
    ma20, ma60 = c.rolling(20).mean(), c.rolling(60).mean()
    _, _, sa, sb = ichimoku_raw(df); a, b = cloud_at_today(sa, sb)
    ct = pd.concat([a, b], axis=1).max(axis=1, skipna=False); cb = pd.concat([a, b], axis=1).min(axis=1, skipna=False)
    up20 = ma20 > ma20.shift(slope_n)
    def crossed(x, lvl, n):
        ab = (x > lvl) & lvl.notna() & x.notna()
        be = ((x <= lvl) & lvl.notna() & x.notna()).astype(float)
        return ab & (be.shift(1).rolling(n, min_periods=1).max() > 0)
    s_cloud = ((crossed(ma20, ct, cross_n) | ((ma20 <= ct) & (ma20 >= cb))) & up20).astype(int)   # 돌파 또는 구름 안 — 이평 상승일 때만
    s_gc = ((crossed(ma20, ma60, cross_n) | ((ma20 < ma60) & (ma20 >= ma60 * 0.98))) & up20).astype(int)   # 골든크로스 또는 임박 — 20선 상승
    s_px = (crossed(c, ct, near_n) | ((c <= ct) & (c >= ct * 0.97) & (c >= cb))).astype(int)              # 캔들 구름 돌파 또는 임박
    out = pd.DataFrame({"s_cloud": s_cloud, "s_gc": s_gc, "s_px": s_px}, index=df.index)
    if hi:
        hi52 = h.rolling(252, min_periods=120).max()
        new_hi = (h >= hi52) & hi52.notna()
        new5 = new_hi.astype(float).rolling(5, min_periods=1).max() > 0
        prior = h.shift(5).rolling(247, min_periods=60).max()
        near = prior.notna() & (((c < prior) & (c >= prior * 0.95)) | ((c >= prior) & (c.shift(3) < prior)))
        out["s_hi"] = (new5 | near).astype(int)                                                            # 52주 신고가 또는 전고점 접근·돌파
    return out


def sig_features(df):
    F = EV.features(df)
    d = _sig_tf(df, 5, 3, 5, hi=True)
    w = df.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    ws = _sig_tf(w, 2, 1, 2, hi=False).reindex(F.index, method="ffill").fillna(0)
    F["s_hi"] = d["s_hi"]
    for k in ("s_cloud", "s_gc", "s_px"):
        F[k + "_d"], F[k + "_w"] = d[k], ws[k]
        F[k] = np.maximum(d[k], ws[k])
    F["sig4"] = F[["s_hi", "s_cloud", "s_gc", "s_px"]].sum(axis=1)                       # 4가지 기준 중 몇 개
    F["sig7"] = F[["s_hi", "s_cloud_d", "s_cloud_w", "s_gc_d", "s_gc_w", "s_px_d", "s_px_w"]].sum(axis=1)   # 일·주 따로 7개
    c = df["Close"].astype(float)
    F["hot"] = (c / c.rolling(20).mean() - 1 >= 0.40) | (c / c.shift(21) - 1 >= 0.80)    # 과열(20일선 +40%↑ 또는 1개월 +80%↑)
    F["vol20"] = df["Volume"].astype(float).rolling(20).mean()
    F["ok2"] = F["a200"] & F["g50"]
    return F


def panel(names2tk, PX, dates):
    rows = []
    for nm, tk in names2tk.items():
        if tk not in PX:
            continue
        F = sig_features(PX[tk])
        G = F.reindex(dates, method="ffill"); G = G[G.index >= F.index[0]]
        G["name"], G["tk"] = nm, tk
        G = G.reset_index(); G = G.rename(columns={G.columns[0]: "t"})
        rows.append(G)
    return pd.concat(rows, ignore_index=True)


def us300(PX_keys):
    try:
        import FinanceDataReader as fdr
        sp = list(fdr.StockListing("S&P500")["Symbol"])
    except Exception:                               # 위키백과 429 → GitHub datasets 구성종목 CSV
        sp = list(pd.read_csv("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv")["Symbol"])
    syms = [str(s).replace(".", "-") for s in sp] + [s for s in __import__("universe").US_EXTRA]
    return {s: s for s in dict.fromkeys(syms)}


def main():
    kr_now, us150, allkr, PX = EV.load()
    usall = us300(None)
    Y.prefetch_many([(s, EV.RNG, "1d") for s in usall if s not in PX])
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
    t0 = time.time()
    P_all = panel(allkr, PX, dates)
    P_kr = P_all[(P_all.vol20 >= 200_000) & (P_all.close >= 1000) & (P_all.amt20 >= 10e8)].copy()   # 그 시점 20일 평균 거래량 ≥ 20만 주 · 주가 ≥ 1,000원 · 20일 평균 거래대금 ≥ 10억
    P_kr["arank"] = P_kr.groupby("t")["amt20"].rank(ascending=False)
    P_pit150 = P_kr[P_kr.arank <= 150].copy()                        # 비교용: 그 시점 거래대금 150
    P_us = panel(us_top, PX, dates)
    P_us150 = panel(us150, PX, dates)
    print(f"패널 {time.time()-t0:.0f}s · 국장 거래량≥20만 평균 {P_kr.groupby('t').size().mean():.0f}종/주 · 미장 300", flush=True)

    def prep(P, mode, col="sig4", k=2):
        P = P.copy(); g = P.groupby("t")
        mom = (g["m12_1"].rank(pct=True) + g["m6_1"].rank(pct=True) + g["slope"].rank(pct=True)) / 3
        if mode == "old":
            P["score"] = mom
        elif mode == "rank":                       # 신호 개수 많은 순 → 동점은 모멘텀
            P["score"] = np.where(P[col] >= k, P[col] + mom * 0.99, np.nan)
        elif mode == "gate":                       # 신호 k개 이상 통과 → 모멘텀 순
            P["score"] = np.where(P[col] >= k, mom, np.nan)
        return P
    V = [("① 현행 v66(필터 4개·모멘텀 순위)", "old", {}, {}, "ok"),
         ("② 필터 2개 + 모멘텀 순위", "old", {}, {}, "ok2"),
         ("③ 필터 2개 + 4기준 개수 순(≥2)", "rank", {"col": "sig4", "k": 2}, {}, "ok2"),
         ("④ 필터 2개 + 4기준 ≥2 통과 → 모멘텀", "gate", {"col": "sig4", "k": 2}, {}, "ok2"),
         ("⑤ 필터 2개 + 일·주 7신호 개수 순(≥3)", "rank", {"col": "sig7", "k": 3}, {}, "ok2"),
         ("⑥ 필터 2개 + 7신호 ≥3 통과 → 모멘텀", "gate", {"col": "sig7", "k": 3}, {}, "ok2"),
         ("⑦ ③ + 과열 제외", "rank", {"col": "sig4", "k": 2}, {}, "ok2h"),
         ("⑧ ④ + 과열 제외", "gate", {"col": "sig4", "k": 2}, {}, "ok2h"),
         ("⑨ ③ + 손절 −15%", "rank", {"col": "sig4", "k": 2}, {"stop": 0.15}, "ok2"),
         ("⑩ ④ + 손절 −15%", "gate", {"col": "sig4", "k": 2}, {"stop": 0.15}, "ok2"),
         ("⑪ ⑦ + 손절 −15%", "rank", {"col": "sig4", "k": 2}, {"stop": 0.15}, "ok2h"),
         ("⑫ 4기준 3개 이상 + 모멘텀", "gate", {"col": "sig4", "k": 3}, {}, "ok2")]
    L, RES = [], {}
    for uni, P0, bench, cost in (("국장 거래량≥20만(사용자 지정 풀)", P_kr, PX["^KS11"]["Close"], .0025),
                                 ("국장 그 시점 거래대금 150(비교)", P_pit150, PX["^KS11"]["Close"], .0025),
                                 ("미장 거래대금 상위 300(사용자 지정 풀)", P_us, PX["^GSPC"]["Close"], .001),
                                 ("미장 현행 150(비교)", P_us150, PX["^GSPC"]["Close"], .001)):
        L.append(f"\n■ {uni}"); RES[uni] = {}
        for nm, mode, pk, kw, okcol in V:
            P = prep(P0, mode, **pk)
            P["ok"] = (P["ok2"] & ~P["hot"].fillna(False).astype(bool)) if okcol == "ok2h" else P[okcol]
            R = EV.simulate(P, PX, bench, cost, step=2, **kw)
            P_last = P
            row = []
            for lab, a_, z_ in (("전체", "2017", "2027"), ("17~21", "2017", "2021-12-31"), ("22~26", "2022", "2027")):
                s = EV.stats(R[(R.index >= a_) & (R.index <= z_)], 26)
                row.append(f"{lab} {s['ann']:+6.1f}%(지수 {s['bench']:+5.1f}, 낙폭 {s['mdd']:4.0f})")
            s = EV.stats(R, 26); RES[uni][nm] = s
            L.append(f"  {nm:<34} " + " · ".join(row) + f" · 평균 {s['avg_n']}종")
    txt = "강화 카드 신호안 백테스트 — 2017-11 ~ 2026-11 · 2주 점검 · 3종 · 버퍼 10 · 지수 200일선 가동 조건 · 비상 손절 −25%(⑨⑩⑪ −15%)\n" + "\n".join(L)
    open(os.path.join(ROOT, "backtest", "enh_signal_report.txt"), "w", encoding="utf-8").write(txt)
    json.dump(RES, open(os.path.join(ROOT, "backtest", "enh_signal.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(txt)


if __name__ == "__main__":
    main()

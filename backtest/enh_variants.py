# -*- coding: utf-8 -*-
"""
backtest/enh_variants.py — 강화 카드 선정·운용 규칙 변경안 비교 (2026-11-27 사용자 요청)

  현행(v66) = 차트 망가짐 필터(200일선·50>200·주봉 60주선 하락 아님·주봉 양운 구름 위) → 합성 모멘텀(12-1·6-1·6개월 기울기 백분위 평균)
              → 상위 3종 · 버퍼 10위 · 2주 점검 · 지수 200일선 가동 조건 · 비상 손절 −25% · 비용 왕복 0.25%(국장)/0.10%(미장)
  유니버스  U_now = «현재» 시총 상위 150(현행 — 생존 편향) · U_pit = «그 시점» 코스피+코스닥 20일 평균 거래대금 상위 150(편향 완화)
  변경안은 한 번에 하나씩만 바꿔 효과를 분리한다. 10년 일봉(야후) · 2016-11 ~ 2026-11.
  산출: backtest/enh_variants_report.txt · enh_variants.json
"""
import os, sys, json, time, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
import yf_adapter as Y
import screen_plus as SP
from lib_ind import ichimoku_raw, cloud_at_today

COST = {"kr": 0.0025, "us": 0.0010}
RNG = "10y"


def roll_slope(y, n=126):
    """로그가격 n봉 선형회귀 기울기(연율) — 합으로 벡터화."""
    y = np.asarray(y, float); out = np.full(len(y), np.nan)
    if len(y) < n:
        return out
    x = np.arange(n); sx, sxx = x.sum(), (x * x).sum()
    sy = np.convolve(y, np.ones(n), "valid")
    sxy = np.convolve(y, x[::-1].astype(float), "valid")
    out[n - 1:] = (n * sxy - sx * sy) / (n * sxx - sx * sx) * 252
    return out


def features(df):
    c, h, l, v = (df[k].astype(float) for k in ("Close", "High", "Low", "Volume"))
    F = pd.DataFrame(index=df.index)
    F["close"], F["low"] = c, l
    F["m12_1"] = c.shift(21) / c.shift(252) - 1
    F["m6_1"] = c.shift(21) / c.shift(126) - 1
    F["m3_1"] = c.shift(21) / c.shift(63) - 1
    F["slope"] = roll_slope(np.log(c.values))
    ma50, ma200 = c.rolling(50).mean(), c.rolling(200).mean()
    F["a200"], F["g50"] = c > ma200, ma50 > ma200
    F["hi52"] = c / h.rolling(252).max()
    F["vol"] = np.log(c).diff().rolling(126).std() * np.sqrt(252)
    F["amt20"] = (c * v).rolling(20).mean()
    w = df.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    _, _, sa, sb = ichimoku_raw(w); a, b = cloud_at_today(sa, sb)
    ma60 = w["Close"].rolling(60).mean()
    W = pd.DataFrame({"wcloud": (w["Close"] > pd.concat([a, b], axis=1).max(axis=1)) & (a > b),
                      "wdown": (w["Close"] < ma60) & (ma60 < ma60.shift(8))}, index=w.index)
    W = W.reindex(F.index, method="ffill")          # 그 주 금요일 라벨 → 같은 주 일봉에 (점검일 = 금요일 종가 → 미래 정보 없음)
    F["wcloud"], F["wdown"] = W["wcloud"].fillna(False), W["wdown"].fillna(True)
    F["ok"] = F["a200"] & F["g50"] & F["wcloud"] & ~F["wdown"]
    return F


def load():
    import FinanceDataReader as fdr
    U = json.load(open(os.path.join(ROOT, "universe_cache.json")))
    kr_now = {n: t for n, t in U["kr"].items()}
    us = {n: t for n, t in U["us"].items()}
    allkr = []
    for m, sfx in (("KOSPI", ".KS"), ("KOSDAQ", ".KQ")):
        d = SP._clean(SP._listing(m))
        allkr += [(r["Name"], r["Code"] + sfx) for _, r in d.iterrows()]
    syms = sorted(set(t for _, t in allkr) | set(kr_now.values()) | set(us.values()) | {"^KS11", "^KQ11", "^GSPC"})
    t0 = time.time(); Y.prefetch_many([(s, RNG, "1d") for s in syms]); print(f"가격 {len(syms)}종 {time.time()-t0:.0f}s", flush=True)
    PX = {}
    for s in syms:
        try:
            d = Y._tz_naive(Y._chart_raw(s, RNG, "1d"))
            if d is not None and len(d) > 300:
                PX[s] = d[["Open", "High", "Low", "Close", "Volume"]].astype(float)
        except Exception:
            pass
    return kr_now, us, dict(allkr), PX


def panel(names2tk, PX, dates):
    rows = []
    for nm, tk in names2tk.items():
        if tk not in PX:
            continue
        F = features(PX[tk])
        G = F.reindex(dates, method="ffill")
        G = G[G.index >= F.index[0]]
        G["name"], G["tk"] = nm, tk
        rows.append(G.reset_index().rename(columns={"index": "t", "Date": "t"}))
    P = pd.concat(rows, ignore_index=True)
    P = P.rename(columns={P.columns[0]: "t"})
    return P


def rank(P, how):
    P = P.copy()
    g = P.groupby("t")
    pr = lambda col: g[col].rank(pct=True)
    if how == "base":
        P["score"] = (pr("m12_1") + pr("m6_1") + pr("slope")) / 3
    elif how == "hi52":
        P["score"] = (pr("m12_1") + pr("m6_1") + pr("slope") + pr("hi52")) / 4
    elif how == "riskadj":
        P["ra"] = P["m12_1"] / P["vol"]
        P["score"] = (g["ra"].rank(pct=True) + pr("m6_1") + pr("slope")) / 3 if False else (P.groupby("t")["ra"].rank(pct=True) + pr("m6_1") + pr("slope")) / 3
    elif how == "m12":
        P["score"] = pr("m12_1")
    elif how == "short":
        P["score"] = (pr("m6_1") + pr("m3_1") + pr("slope")) / 3
    return P


def simulate(P, PX, bench, cost, N=3, buf=10, step=1, regime=200, stop=0.25, use_filter=True, dates=None):
    bc = bench
    bma = bc.rolling(regime).mean() if regime else None
    at = lambda s, t: s.iloc[s.index.searchsorted(t, side="right") - 1]
    ts = sorted(P.t.unique())[::step]
    hold, ent, out = [], {}, []
    for a, c in zip(ts[:-1], ts[1:]):
        G = P[(P.t == a) & P.score.notna() & P.m12_1.notna()]
        if use_filter:
            G = G[G.ok.astype(bool)]
        G = G.sort_values("score", ascending=False)
        rk = {n: i + 1 for i, n in enumerate(G.name)}
        tk = dict(zip(G.name, G.tk))
        on = (not regime) or at(bc, a) > at(bma, a)
        keep = [h for h in hold if rk.get(h, 999) <= buf] if on else []
        new = (keep + [n for n in G.name if n not in keep][:max(0, N - len(keep))]) if on else []
        for n in new:
            if n not in keep:
                ent[n] = (tk[n], at(PX[tk[n]]["Close"], a))
        cst = cost / 2 * len(set(new) ^ set(hold)) / N
        rets = []
        for n in new:
            t_, e = ent[n]; s = PX[t_]
            p0 = at(s["Close"], a); seg = s.loc[a:c].iloc[1:]
            sp = e * (1 - stop) if stop else 0
            if stop and len(seg) and seg["Low"].min() <= sp:
                rets.append(min(sp, p0) / p0 - 1)
            else:
                rets.append(at(s["Close"], c) / p0 - 1)
        out.append((c, (sum(rets) / N if rets else 0.0) - cst, at(bc, c) / at(bc, a) - 1, len(new)))
        hold = new
    return pd.DataFrame(out, columns=["t", "r", "br", "n"]).set_index("t")


def stats(R, ppy):
    if len(R) < 5:
        return None
    eq, beq = (1 + R.r).cumprod(), (1 + R.br).cumprod()
    ann = lambda x: ((1 + x).prod() ** (ppy / len(x)) - 1) * 100
    yrs = {str(y): round(((1 + g.r).prod() - 1) * 100, 1) for y, g in R.groupby(R.index.year)}
    byrs = {str(y): round(((1 + g.br).prod() - 1) * 100, 1) for y, g in R.groupby(R.index.year)}
    return {"ann": round(ann(R.r), 1), "bench": round(ann(R.br), 1), "excess": round(ann(R.r) - ann(R.br), 1),
            "mdd": round(float((eq / eq.cummax() - 1).min() * 100), 1), "bmdd": round(float((beq / beq.cummax() - 1).min() * 100), 1),
            "avg_n": round(float(R.n.mean()), 1), "years": yrs, "byears": byrs}


def main():
    kr_now, us, allkr, PX = load()
    k = PX["^KS11"].index
    dates = pd.DatetimeIndex(sorted({k[k <= f][-1] for f in pd.date_range("2017-11-03", "2026-11-27", freq="W-FRI") if (k <= f).any()}))
    t0 = time.time()
    P_now = panel(kr_now, PX, dates)
    P_all = panel(allkr, PX, dates)
    # U_pit: 그 시점 20일 평균 거래대금 상위 150(코스피+코스닥) — 생존 편향 완화(상장폐지 종목은 여전히 없음)
    P_all["arank"] = P_all.groupby("t")["amt20"].rank(ascending=False)
    P_pit = P_all[P_all.arank <= 150].copy()
    P_us = panel(us, PX, dates)
    print(f"패널 {time.time()-t0:.0f}s · now {len(P_now):,} · pit {len(P_pit):,} · us {len(P_us):,}", flush=True)
    bk, bu = PX["^KS11"]["Close"], PX["^GSPC"]["Close"]
    V = [("현행(v66)", {}, "base"),
         ("가동 조건 없음", {"regime": 0}, "base"),
         ("필터 없음(모멘텀만)", {"use_filter": False}, "base"),
         ("5종 보유", {"N": 5}, "base"),
         ("10종 보유", {"N": 10, "buf": 20}, "base"),
         ("1주 점검", {"step": 1}, "base"),
         ("4주 점검", {"step": 4}, "base"),
         ("비상 손절 −15%", {"stop": 0.15}, "base"),
         ("비상 손절 없음", {"stop": 0}, "base"),
         ("+52주 고점 근접도", {}, "hi52"),
         ("변동성 조정 모멘텀", {}, "riskadj"),
         ("단기형(6-1·3-1·기울기)", {}, "short"),
         ("12-1개월만", {}, "m12"),
         ("100일선 가동 조건", {"regime": 100}, "base")]
    RES, L = {}, []
    for uni, P0, bench, cost in (("국장 U_now(현재 시총 150)", P_now, bk, COST["kr"]), ("국장 U_pit(그 시점 거래대금 150)", P_pit, bk, COST["kr"]),
                                 ("미장(현재 시총 150)", P_us, bu, COST["us"])):
        L.append(f"\n■ {uni}")
        RES[uni] = {}
        cache = {}
        for name, kw, how in V:
            P = cache.setdefault(how, rank(P0, how))
            kw2 = dict(kw); step = kw2.pop("step", 2)      # 점검 주기(주) — 날짜 격자가 매주
            R = simulate(P, PX, bench, cost, step=step, **kw2)
            s = stats(R, 52 / step)
            RES[uni][name] = s
            if s:
                L.append(f"  {name:<22} 연 {s['ann']:+6.1f}% (지수 {s['bench']:+5.1f}% · 초과 {s['excess']:+6.1f}%p) · 최대낙폭 {s['mdd']:6.1f}% (지수 {s['bmdd']:.1f}%) · 평균 {s['avg_n']}종")
        b = RES[uni]["현행(v66)"]
        L.append("  연도별(현행 vs 지수): " + " · ".join(f"{y} {b['years'][y]:+.0f}/{b['byears'][y]:+.0f}" for y in b["years"]))
    txt = "강화 카드 규칙 변경안 비교 — 2017-11 ~ 2026-11 (매주 격자, 기본 2주 점검)\n" + "\n".join(L)
    open(os.path.join(ROOT, "backtest", "enh_variants_report.txt"), "w", encoding="utf-8").write(txt)
    json.dump(RES, open(os.path.join(ROOT, "backtest", "enh_variants.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(txt)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
backtest/screen_variants.py — 돌파 레이더 규칙 변경안 비교 (2026-11-27 사용자 요청)

  V0 현행      : 시총 상위 200+200 · ② 돌파(5일)/임박(3%) · ④ 52주 고점 5% 이내/첫 돌파
  V1 유니버스  : 전 종목 중 «그 시점» 20일 평균 거래대금 ≥ 30억 · 조건은 V0
  V2 + 돌파 후 유지 : V1 + ② 20일선이 구름 위로 올라선 지 20거래일 이내(주봉은 4주 이내)이고 아직 위
  V3 + 60일 고점 : V2 + ④ 60일 고점(최근 5일 제외) 5% 이내/첫 돌파도 인정
  V0b 현행 유니버스 + 새 조건 : 시총 상위 200+200 · 조건은 V3
  등급 A = ①②③④ · B = ① + 2개. 매주 마지막 거래일 판정 → 다음 날 종가 진입 → 5·20·60거래일 뒤 시장 지수 대비 초과수익.
"""
import os, sys, json, warnings, time
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
import yf_adapter as Y
import screen_plus as SP
from lib_ind import ichimoku_raw, cloud_at_today

HZ = (5, 20, 60)
AMT_MIN = 30e8
HOLD_D, HOLD_W = 20, 4


def listing():
    import FinanceDataReader as fdr
    out = []
    for m, sfx in (("KOSPI", ".KS"), ("KOSDAQ", ".KQ")):
        d = SP._clean(SP._listing(m)).reset_index(drop=True)
        for i, r in d.iterrows():
            out.append((m, r["Name"], r["Code"] + sfx, i + 1))
    return out


def held(ma, ct, n):
    ok = ma.notna() & ct.notna()
    above = ok & (ma > ct)
    below = (ok & (ma <= ct)).astype(float)
    return above & (below.shift(1).rolling(n, min_periods=1).max() > 0)


def frames(df):
    f = SP.daily_frame(df)
    c, h = f["close"], df["High"].astype(float)
    _, _, sa, sb = ichimoku_raw(df); a, b = cloud_at_today(sa, sb)
    ct = pd.concat([a, b], axis=1).max(axis=1, skipna=False)
    f["held_d"] = held(f["ma20"], ct, HOLD_D)
    hi60 = h.shift(5).rolling(55, min_periods=40).max()
    f["c4_60"] = hi60.notna() & (((c < hi60) & (c >= hi60 * 0.95)) | ((c >= hi60) & (c.shift(3) < hi60)))
    f["amt20"] = (df["Close"] * df["Volume"]).rolling(20).mean()
    w = SP.weekly_frame(df)
    w["held_w"] = held(w["ma20w"], w["ctop_w"], HOLD_W)
    return f, w


def main():
    L = listing()
    top = {s for m in ("KOSPI", "KOSDAQ") for (mm, n, s, r) in L if mm == m and r <= 200}
    print(f"전 종목 {len(L)} · 시총 상위 400 {len(top)}", flush=True)
    t0 = time.time()
    Y.prefetch_many([(s, "5y", "1d") for _, _, s, _ in L])
    print(f"가격 수집 {time.time()-t0:.0f}s", flush=True)
    idx = {m: Y._tz_naive(Y._chart_raw(s, "5y", "1d"))["Close"].astype(float) for m, s in (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11"))}
    rec = []
    for m, name, s, rank in L:
        df, _ = Y.kr_daily(s, rng="5y")
        if df is None or len(df) < 300:
            continue
        f, w = frames(df)
        c = f["close"]; ix = idx[m].reindex(c.index).ffill()
        dates = pd.Series(c.index, index=c.index)
        wk = dates.groupby(dates.index.to_period("W-FRI")).max()
        n = len(c)
        for per, d in wk.items():
            i = c.index.get_loc(d)
            if i < 260:
                continue
            lab = per.end_time.normalize()
            if lab not in w.index:
                continue
            r = f.iloc[i]; wr = w.loc[lab]
            c1, c3 = bool(r["c1"]), bool(r["c3"])
            c2o = bool(r["st_d"] or wr["st_w"])
            c2n = c2o or bool(r["held_d"]) or bool(wr["held_w"])
            c4o = bool(r["c4"]); c4n = c4o or bool(r["c4_60"])
            fwd = [float(c.iloc[i + 1 + h] / c.iloc[i + 1] - ix.iloc[i + 1 + h] / ix.iloc[i + 1]) if i + 1 + h < n else np.nan for h in HZ]
            rec.append((d, m, name, s in top, float(r["amt20"]) if pd.notna(r["amt20"]) else 0.0, c1, c2o, c2n, c3, c4o, c4n, *fwd))
    R = pd.DataFrame(rec, columns=["date", "mkt", "name", "top", "amt", "c1", "c2o", "c2n", "c3", "c4o", "c4n", "ex5", "ex20", "ex60"])
    R.to_pickle(os.path.join(ROOT, "backtest", "variants_rec.pkl"))

    def tier(df, c2, c4):
        k = df["c1"].astype(int) + df[c2].astype(int) + df["c3"].astype(int) + df[c4].astype(int)
        return np.where(k == 4, "A", np.where(df["c1"] & (k == 3), "B", ""))
    V = {"V0 현행": (R["top"], "c2o", "c4o"), "V1 유니버스(거래대금≥30억)": (R["amt"] >= AMT_MIN, "c2o", "c4o"),
         "V2 V1+돌파 후 유지": (R["amt"] >= AMT_MIN, "c2n", "c4o"), "V3 V2+60일 고점": (R["amt"] >= AMT_MIN, "c2n", "c4n"),
         "V0b 시총400+새 조건": (R["top"], "c2n", "c4n")}
    last = R["date"].max()
    out, L2 = {}, []
    for k, (u, c2, c4) in V.items():
        g = R[u].copy(); g["tier"] = tier(g, c2, c4)
        nweeks = g["date"].nunique()
        res = {"universe_avg": round(len(g) / max(1, nweeks))}
        for tname, sel in (("A", g["tier"] == "A"), ("B", g["tier"] == "B"), ("AB", g["tier"] != ""), ("ALL", g["tier"].notna())):
            x = g[sel]
            res[tname] = {"per_week": round(len(x) / max(1, nweeks), 1)}
            for h in HZ:
                v = x[f"ex{h}"].dropna()
                res[tname][str(h)] = {"n": int(len(v)), "mean": float(v.mean()) if len(v) else None,
                                      "med": float(v.median()) if len(v) else None, "win": float((v > 0).mean()) if len(v) else None}
            v = x["ex20"].dropna()
            res[tname]["mkt"] = {mk: float(v[x.loc[v.index, "mkt"] == mk].mean()) if (x.loc[v.index, "mkt"] == mk).any() else None for mk in ("KOSPI", "KOSDAQ")}
            res[tname]["year"] = {str(y): (float(vv["ex20"].dropna().mean()) if vv["ex20"].notna().any() else None) for y, vv in x.groupby(x["date"].dt.year)}
        now = g[(g["date"] == last) & (g["tier"] != "")]
        res["now"] = sorted(f'{t}:{n}' for t, n in zip(now["tier"], now["name"]))
        out[k] = res
        L2.append(f"\n[{k}] 주당 스캔 {res['universe_avg']}종 · A {res['A']['per_week']}/주 · B {res['B']['per_week']}/주 · {last:%Y-%m-%d} 해당 {len(res['now'])}종")
        for tname in ("A", "B", "AB", "ALL"):
            t = res[tname]
            L2.append(f"  {tname:3} " + " | ".join(f"{h}일 n={t[str(h)]['n']:>6,} 평균 {(t[str(h)]['mean'] or 0)*100:+6.2f}% 중앙 {(t[str(h)]['med'] or 0)*100:+6.2f}% 승률 {(t[str(h)]['win'] or 0)*100:3.0f}%" for h in HZ))
        L2.append("  AB 20일 시장별: " + " · ".join(f"{mk} {(v or 0)*100:+.2f}%" for mk, v in res["AB"]["mkt"].items()))
        L2.append("  AB 20일 연도별: " + " · ".join(f"{y} {(v or 0)*100:+.2f}%" for y, v in res["AB"]["year"].items()))
    json.dump(out, open(os.path.join(ROOT, "backtest", "variants_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    txt = f"돌파 레이더 변경안 비교 — {R['date'].min():%Y-%m} ~ {R['date'].max():%Y-%m} · 표본 {len(R):,}건" + "\n".join(L2)
    open(os.path.join(ROOT, "backtest", "variants_report.txt"), "w", encoding="utf-8").write(txt)
    print(txt)


if __name__ == "__main__":
    main()

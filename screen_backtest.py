# -*- coding: utf-8 -*-
"""
backtest/screen_backtest.py — ★v69 «돌파 레이더»(screen_plus.py) 백테스트

  python3 backtest/screen_backtest.py          (저장소 루트에서 · 약 2~4분)
  · 유니버스 = screen_universe.json(직전 screen_plus 실행의 코스피 200 + 코스닥 200) — 없으면 screen_plus.universe()로 새로 받는다
  · 일봉 5년(yf_adapter.kr_daily — 라이브와 같은 경로) · 지수 = 코스피 ^KS11 / 코스닥 ^KQ11
  · 매주 마지막 거래일 종가로 판정(screen_plus.daily_frame·weekly_frame — 라이브와 «같은 함수») → 다음 거래일 종가 진입
    → 5·20·60거래일 뒤 수익 − 같은 기간 해당 시장 지수 수익 = 초과수익
  · 등급 A·B, 조건별(① + ②/③/④ 단독), 스캔 전체(기준)를 비교
  → backtest/screen_summary.json (screen_html ⑦ 페이지 근거) · backtest/screen_report.txt
  한계: 유니버스가 «현재» 시총 상위(생존 편향) → 절대 수치는 상한선. «스캔 전체» 대비 차이로 읽는다.
"""
import os, sys, json, datetime as dt, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
import yf_adapter as Y
import screen_plus as SP

HERE = os.path.join(ROOT, "backtest")
HZ = (5, 20, 60)


def _universe():
    p = os.path.join(ROOT, "screen_universe.json")
    if os.path.exists(p):
        return json.load(open(p))["u"]
    U, _ = SP.universe([])
    return U


def _stats(x):
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)])
    if len(x) == 0:
        return {"n": 0}
    return {"n": int(len(x)), "ex_mean": float(x.mean()), "ex_med": float(np.median(x)), "win": float((x > 0).mean())}


def main():
    U = _universe()
    idx = {}
    for m, s in (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11")):
        d = Y._tz_naive(Y._chart_raw(s, "5y", "1d"))
        idx[m] = d["Close"].astype(float)
    items = [(m, x) for m in ("KOSPI", "KOSDAQ") for x in U[m]]
    Y.prefetch_many([(x["sym"], "5y", "1d") for _, x in items])
    rec = []                                  # (date, mkt, tier, c1..c4, ex5, ex20, ex60)
    for m, x in items:
        df, _ = Y.kr_daily(x["sym"], rng="5y")
        if df is None or len(df) < 300:
            continue
        f = SP.daily_frame(df)
        w = SP.weekly_frame(df)
        c = f["close"]
        ix = idx[m].reindex(c.index).ffill()
        dates = pd.Series(c.index, index=c.index)
        wk_last = dates.groupby(dates.index.to_period("W-FRI")).max()      # 주 마지막 거래일
        for per, s in wk_last.items():
            i = c.index.get_loc(s)
            if i < 260 or i + 1 + max(HZ) >= len(c):
                continue
            lab = per.end_time.normalize()
            if lab not in w.index:
                continue
            row = f.iloc[i]
            stw = w.at[lab, "st_w"] or ""
            c1, c3, c4 = bool(row["c1"]), bool(row["c3"]), bool(row["c4"])
            c2 = bool(row["st_d"] or stw)
            n = c1 + c2 + c3 + c4
            tier = "A" if n == 4 else ("B" if c1 and n == 3 else "")
            e0, i0 = c.iloc[i + 1], ix.iloc[i + 1]
            ex = [float(c.iloc[i + 1 + h] / e0 - ix.iloc[i + 1 + h] / i0) for h in HZ]
            rec.append((s, m, tier, c1, c2, c3, c4, *ex))
    R = pd.DataFrame(rec, columns=["date", "mkt", "tier", "c1", "c2", "c3", "c4", "ex5", "ex20", "ex60"])
    groups = {
        "A": R[R.tier == "A"], "B": R[R.tier == "B"], "AB": R[R.tier != ""],
        "ALL": R, "c1": R[R.c1],
        "c1+c2": R[R.c1 & R.c2], "c1+c3": R[R.c1 & R.c3], "c1+c4": R[R.c1 & R.c4],
    }
    tiers = {}
    for k, g in groups.items():
        tiers[k] = {str(h): _stats(g[f"ex{h}"]) for h in HZ}
        tiers[k]["by_mkt"] = {mk: _stats(g[g.mkt == mk]["ex20"]) for mk in ("KOSPI", "KOSDAQ")}
        tiers[k]["by_year"] = {str(y): _stats(gg["ex20"]) for y, gg in g.groupby(g.date.dt.year)}
    period = f'{R.date.min():%Y-%m} ~ {R.date.max():%Y-%m}' if len(R) else ""
    caveat = ("유니버스가 현재 시총 상위 200+200이라 과거 성적이 실제보다 좋게 나온다(생존 편향) — «스캔 전체» 대비 차이로 읽는다. "
              "같은 종목이 여러 주 연속 신호를 내면 겹치는 표본이다. 비용(왕복 약 0.25%) 미반영.")
    out = {"generated": dt.date.today().isoformat(), "period": period, "universe": {m: len(U[m]) for m in U},
           "rule": SP.COND_TXT, "tiers": tiers, "caveat": caveat}
    json.dump(out, open(os.path.join(HERE, "screen_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    L = [f"돌파 레이더 백테스트 — {period} · 생성 {out['generated']} · 표본 {len(R):,}건(종목×주)", ""]
    for k in groups:
        t = tiers[k]
        L.append(f"[{k:6}] " + " | ".join(
            f"{h}일 n={t[str(h)].get('n',0):>6,} 초과 평균 {t[str(h)].get('ex_mean',0)*100:+6.2f}% 중앙 {t[str(h)].get('ex_med',0)*100:+6.2f}% 승률 {t[str(h)].get('win',0)*100:4.0f}%"
            for h in HZ))
    L.append("")
    for k in ("A", "B", "AB", "ALL"):
        L.append(f"[{k}] 20일 연도별: " + " · ".join(f"{y} {v.get('ex_mean',0)*100:+.2f}%(n={v.get('n',0)}, 승률 {v.get('win',0)*100:.0f}%)"
                                                   for y, v in tiers[k]["by_year"].items() if v.get("n")))
        L.append(f"[{k}] 20일 시장별: " + " · ".join(f"{mk} {v.get('ex_mean',0)*100:+.2f}%(n={v.get('n',0)})" for mk, v in tiers[k]["by_mkt"].items() if v.get("n")))
    L += ["", "규칙:"] + [f"  {k} {v}" for k, v in SP.COND_TXT.items()] + ["", "한계: " + caveat]
    open(os.path.join(HERE, "screen_report.txt"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()

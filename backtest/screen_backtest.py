# -*- coding: utf-8 -*-
"""
backtest/screen_backtest.py — ★v74 «돌파 레이더»(screen_plus.py) 백테스트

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
HZ = (5, 20, 40, 60)          # ★v73 40거래일(≈2개월 보유) 추가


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


EXITS = ("H60", "SL20_60", "SL10_60", "MA20_60")
EXIT_TXT = {"H60": "60거래일 보유(손절 없음)", "SL20_60": "진입가 −20% 손절 + 최대 60거래일", "SL10_60": "진입가 −10% 손절 + 최대 60거래일",
            "MA20_60": "종가 20일선 이탈 시 청산 + 최대 60거래일"}


def _exits(c, lo, ma20, e):
    """★v73 핵심(S) 청산 규칙 비교 — 진입 = e일 종가. 손절은 저가 터치 시 그 가격, 20일선은 종가 이탈일 종가."""
    end = min(e + 60, len(c) - 1); e0 = c[e]; out = {"H60": c[end] / e0 - 1}
    for k, sl in (("SL20_60", 0.20), ("SL10_60", 0.10)):
        out[k] = next((-sl for t in range(e + 1, end + 1) if lo[t] <= e0 * (1 - sl)), c[end] / e0 - 1)
    out["MA20_60"] = next((c[t] / e0 - 1 for t in range(e + 1, end + 1) if c[t] < ma20[t]), c[end] / e0 - 1)
    return out


def entry_backtest(items, idx):
    """★v74 진입 자리 셋업 — 매일 판정(screen_plus.daily_panel·entry_triggers = 라이브와 같은 함수) → 다음 거래일 시가 진입
    → 10·20·40·60거래일 뒤 종가 수익(실제 수익, 지수 미차감) · 학습(2023~24)/검증(2025~) 분할."""
    EH = (10, 20, 40, 60)
    rec = []
    for m, x in items:
        df, _ = Y.kr_daily(x["sym"], rng="5y")
        if df is None or len(df) < 400:
            continue
        P = SP.daily_panel(df, idx[m])
        T = SP.entry_triggers(P)
        T["BASE"] = SP.entry_triggers(P.assign(**{k: True for k in ("d_above", "c4", "xw4", "ix_a60")}).assign(
            e_xw=True, e_bxd20=True, bigbull=True, e_cloud_c=True, e_bxd60=True, e_pb20=True))["D_CLOUD"]   # 기준 = ① 거래량만(첫날·쿨다운)
        o = df["Open"].astype(float).to_numpy(); c = df["Close"].astype(float).to_numpy(); n = len(c)
        for key, t in T.items():
            for i in np.where(t.to_numpy())[0]:
                if i < 300 or i + 1 + max(EH) >= n:
                    continue
                e0 = o[i + 1]
                rec.append((key, P.index[i], m, *[c[i + 1 + h] / e0 - 1 for h in EH]))
    R = pd.DataFrame(rec, columns=["key", "date", "mkt", *[f"r{h}" for h in EH]])
    out = {}
    for key, g in R.groupby("key"):
        a, b = g[g.date < "2025-01-01"], g[g.date >= "2025-01-01"]
        out[key] = {"n": int(len(g)), **{str(h): _stats(g[f"r{h}"]) for h in EH},
                    "train60": _stats(a["r60"]), "test60": _stats(b["r60"]),
                    "by_mkt60": {mk: _stats(g[g.mkt == mk]["r60"]) for mk in ("KOSPI", "KOSDAQ")}}
    return out


def main():
    U = _universe()
    idx = {}
    for m, s in (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11")):
        d = Y._tz_naive(Y._chart_raw(s, "5y", "1d"))
        idx[m] = d["Close"].astype(float)
    items = [(m, x) for m in ("KOSPI", "KOSDAQ") for x in U[m]]
    Y.prefetch_many([(x["sym"], "5y", "1d") for _, x in items])
    idx_n = {}
    for m, s_ in (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11")):
        q = Y._tz_naive(Y._chart_raw(s_, "5y", "1d")); q.index = pd.to_datetime(q.index).normalize(); idx_n[m] = q["Close"].astype(float)
    ENTRY = entry_backtest(items, idx_n)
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
            wt = w.at[lab, "wt"] or ""
            xw = bool(w.at[lab, "xw"])
            c1, c3, c4 = bool(row["c1"]), bool(row["c3"]), bool(row["c4"])
            c2 = bool(wt or row["st_d"])                    # ★v73 [주봉 관문] or [일봉] — 라이브 evaluate와 같은 식
            c2o = bool(row["st_d"] or stw)                  # v69 구 규칙(비교용)
            core = bool(c1 and xw and wt and row["up20"] and row["c_gt20"])   # ★v73 핵심(S)
            n = c1 + c2 + c3 + c4
            tier = "A" if n == 4 else ("B" if c1 and n == 3 else "")
            no = c1 + c2o + c3 + c4
            tier_o = "A" if no == 4 else ("B" if c1 and no == 3 else "")
            nh = bool(f["nh"].iloc[max(0, i - 4):i + 1].any())   # 그 주 안 52주 신고가
            e0, i0 = c.iloc[i + 1], ix.iloc[i + 1]
            ex = [float(c.iloc[i + 1 + h] / e0 - ix.iloc[i + 1 + h] / i0) for h in HZ]
            raw = [float(c.iloc[i + 1 + h] / e0 - 1) for h in HZ]
            xr = _exits(c.to_numpy(float), df["Low"].astype(float).to_numpy(), f["ma20"].to_numpy(float), i + 1) if core else {}
            rec.append((s, m, tier, tier_o, core, c1, c2, c2o, bool(wt), bool(row["st_d"]), xw, bool(row["bx_d20"]), bool(row["bx_d60"]), bool(w.at[lab, "bx_w20"]), bool(w.at[lab, "bx_w60"]), c3, c4, nh, wt, *ex, *raw,
                        *[xr.get(k, np.nan) for k in EXITS]))
    R = pd.DataFrame(rec, columns=["date", "mkt", "tier", "tier_o", "core", "c1", "c2", "c2o", "c2w", "c2d", "xw", "bx_d20", "bx_d60", "bx_w20", "bx_w60", "c3", "c4", "nh", "wt",
                                   *[f"ex{h}" for h in HZ], *[f"r{h}" for h in HZ], *EXITS])
    groups = {
        "S": R[R.core], "A": R[R.tier == "A"], "B": R[R.tier == "B"], "AB": R[R.tier != ""],
        "ALL": R, "c1": R[R.c1],
        "c1+c2": R[R.c1 & R.c2], "c1+c3": R[R.c1 & R.c3], "c1+c4": R[R.c1 & R.c4],
        "c2:위": R[R.c1 & (R.wt == "구름 위")], "c2:안": R[R.c1 & (R.wt == "구름 안")], "c2:아래": R[R.c1 & (R.wt == "구름 아래 임박")],
        "c2:주봉": R[R.c1 & R.c2w], "c2:일봉": R[R.c1 & R.c2d], "c1+20주돌파": R[R.c1 & R.xw], "c1+일봉20일선돌파": R[R.c1 & R.bx_d20], "c1+주봉20주선돌파": R[R.c1 & R.bx_w20],
        "c1+일봉60일선돌파": R[R.c1 & R.bx_d60], "c1+주봉60주선돌파": R[R.c1 & R.bx_w60],
        "A_old": R[R.tier_o == "A"], "B_old": R[R.tier_o == "B"], "AB_old": R[R.tier_o != ""], "c1+c2_old": R[R.c1 & R.c2o],
        "NH": R[R.nh], "NH+c1": R[R.nh & R.c1],
    }
    tiers = {}
    for k, g in groups.items():
        tiers[k] = {str(h): _stats(g[f"ex{h}"]) for h in HZ}
        tiers[k]["raw40"] = _stats(g["r40"]); tiers[k]["raw60"] = _stats(g["r60"])
        tiers[k]["by_mkt"] = {mk: _stats(g[g.mkt == mk]["ex20"]) for mk in ("KOSPI", "KOSDAQ")}
        tiers[k]["by_year"] = {str(y): _stats(gg["ex20"]) for y, gg in g.groupby(g.date.dt.year)}
    period = f'{R.date.min():%Y-%m} ~ {R.date.max():%Y-%m}' if len(R) else ""
    caveat = ("유니버스가 현재 시총 상위 200+200이라 과거 성적이 실제보다 좋게 나온다(생존 편향) — «스캔 전체» 대비 차이로 읽는다. "
              "같은 종목이 여러 주 연속 신호를 내면 겹치는 표본이다. 비용(왕복 약 0.25%) 미반영.")
    G = R[R.core]
    exits = {k: {"txt": EXIT_TXT[k], **_stats(G[k])} for k in EXITS}
    out = {"generated": dt.date.today().isoformat(), "period": period, "universe": {m: len(U[m]) for m in U},
           "rule": SP.COND_TXT, "core_rule": SP.CORE_TXT, "tiers": tiers, "exits_core": exits, "caveat": caveat,
           "entry": ENTRY, "entry_rule": {"setups": [{"key": k, "name": nm, "star": st, "desc": ds} for k, nm, st, _, _, ds in SP.ENTRY_SETUPS],
                                          "ev_win": SP.EV_WIN, "cool": SP.COOL, "valid": SP.ENTRY_VALID,
                                          "method": "매일 판정 → 셋업 조건이 처음 모두 맞은 날(돌파 신호는 최근 5거래일 안) → 다음 거래일 시가 진입 · 같은 종목·셋업 20거래일 쿨다운 · 실제 수익(지수 미차감)"}}
    json.dump(out, open(os.path.join(HERE, "screen_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    L = [f"돌파 레이더 백테스트 — {period} · 생성 {out['generated']} · 표본 {len(R):,}건(종목×주)", "",
         "[★v74 진입 자리] 매일 판정 · 다음 거래일 시가 진입 · 실제 수익(평균/중앙값/승률)"]
    for key, nm in [("BASE", "기준(① 거래량만)")] + [(k, f"{'★' * st} {nm}") for k, nm, st, *_ in SP.ENTRY_SETUPS]:
        v = ENTRY.get(key)
        if not v:
            continue
        L.append(f"  {nm:22} n={v['n']:5} | " + " | ".join(f"{h}일 {v[str(h)]['ex_mean']*100:+.1f}/{v[str(h)]['ex_med']*100:+.1f}/{v[str(h)]['win']*100:.0f}%" for h in (10, 20, 40, 60))
                 + f" | 60일 학습 {v['train60'].get('ex_mean',0)*100:+.1f} · 검증 {v['test60'].get('ex_mean',0)*100:+.1f}")
    L.append("")
    for k in groups:
        t = tiers[k]
        L.append(f"[{k:6}] " + " | ".join(
            f"{h}일 n={t[str(h)].get('n',0):>6,} 초과 평균 {t[str(h)].get('ex_mean',0)*100:+6.2f}% 중앙 {t[str(h)].get('ex_med',0)*100:+6.2f}% 승률 {t[str(h)].get('win',0)*100:4.0f}%"
            for h in HZ))
    L.append("")
    L.append("[S 핵심] 청산 규칙 비교(실제 수익, 지수 미차감): " + " · ".join(
        f"{EXIT_TXT[k]} 평균 {v.get('ex_mean',0)*100:+.2f}% 중앙 {v.get('ex_med',0)*100:+.2f}% 승률 {v.get('win',0)*100:.0f}%" for k, v in exits.items()))
    for k in ("S", "A", "B", "AB_old", "ALL"):
        L.append(f"[{k}] 실제 수익 40일 평균 {tiers[k]['raw40'].get('ex_mean',0)*100:+.2f}% 중앙 {tiers[k]['raw40'].get('ex_med',0)*100:+.2f}% 승률 {tiers[k]['raw40'].get('win',0)*100:.0f}%"
                 f" · 60일 평균 {tiers[k]['raw60'].get('ex_mean',0)*100:+.2f}% 중앙 {tiers[k]['raw60'].get('ex_med',0)*100:+.2f}% 승률 {tiers[k]['raw60'].get('win',0)*100:.0f}%")
    L.append("")
    for k in ("S", "A", "B", "AB", "AB_old", "NH", "ALL"):
        L.append(f"[{k}] 20일 연도별: " + " · ".join(f"{y} {v.get('ex_mean',0)*100:+.2f}%(n={v.get('n',0)}, 승률 {v.get('win',0)*100:.0f}%)"
                                                   for y, v in tiers[k]["by_year"].items() if v.get("n")))
        L.append(f"[{k}] 20일 시장별: " + " · ".join(f"{mk} {v.get('ex_mean',0)*100:+.2f}%(n={v.get('n',0)})" for mk, v in tiers[k]["by_mkt"].items() if v.get("n")))
    L += ["", "규칙(★v73):"] + [f"  {k} {v}" for k, v in SP.COND_TXT.items()] + [f"  S {SP.CORE_TXT}", f"  NH {SP.NH_TXT}",
          "  *_old = v69 구 규칙(② = 20일선 일봉 또는 20주선 주봉 구름 상단 돌파·임박) — 비교용"] + ["", "한계: " + caveat]
    open(os.path.join(HERE, "screen_report.txt"), "w", encoding="utf-8").write("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    main()

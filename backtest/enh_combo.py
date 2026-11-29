# -*- coding: utf-8 -*-
"""enh_combo.py — enh_variants에서 유망했던 변경의 «조합»과 기간 분리(2017-11~2021-12 / 2022-01~2026-11) 검증."""
import os, sys, json, time
import pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest")); os.chdir(ROOT)
import enh_variants as EV
kr_now, us, allkr, PX = EV.load()
k = PX["^KS11"].index
dates = pd.DatetimeIndex(sorted({k[k <= f][-1] for f in pd.date_range("2017-11-03", "2026-11-27", freq="W-FRI") if (k <= f).any()}))
P_now = EV.panel(kr_now, PX, dates); P_all = EV.panel(allkr, PX, dates)
P_all["arank"] = P_all.groupby("t")["amt20"].rank(ascending=False); P_pit = P_all[P_all.arank <= 150].copy()
P_us = EV.panel(us, PX, dates)
bk, bu = PX["^KS11"]["Close"], PX["^GSPC"]["Close"]
V = [("현행(v66)", {}, "base"), ("손절 −15%", {"stop": 0.15}, "base"), ("손절 −15% + 52주 고점", {"stop": 0.15}, "hi52"),
     ("손절 −15% + 5종", {"stop": 0.15, "N": 5}, "base"), ("손절 −15% + 52주 고점 + 5종", {"stop": 0.15, "N": 5}, "hi52"),
     ("손절 −15% + 52주 고점 + 5종 + 버퍼 15", {"stop": 0.15, "N": 5, "buf": 15}, "hi52")]
L = []
for uni, P0, b, cost in (("국장 U_now", P_now, bk, .0025), ("국장 U_pit", P_pit, bk, .0025), ("미장", P_us, bu, .001)):
    L.append(f"\n■ {uni}")
    cache = {}
    for nm, kw, how in V:
        P = cache.setdefault(how, EV.rank(P0, how))
        R = EV.simulate(P, PX, b, cost, step=2, **kw)
        row = []
        for lab, a_, z_ in (("전체", "2017", "2027"), ("17~21", "2017", "2021-12-31"), ("22~26", "2022", "2027")):
            s = EV.stats(R[(R.index >= a_) & (R.index <= z_)], 26)
            row.append(f"{lab} {s['ann']:+5.1f}%(지수 {s['bench']:+5.1f}, 낙폭 {s['mdd']:.0f})")
        L.append(f"  {nm:<30} " + " · ".join(row))
txt = "강화 카드 조합 검증 — 2주 점검·지수 200일선 가동 조건·필터 유지\n" + "\n".join(L)
open(os.path.join(ROOT, "backtest", "enh_combo_report.txt"), "w").write(txt); print(txt)

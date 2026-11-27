# -*- coding: utf-8 -*-
"""
radar_pdf.py — ★v69.1 «돌파 레이더» 단독 PDF (장전 브리핑과 별개 산출물)

  python3 radar_pdf.py D        → radar_D.pdf  (입력 = screen.json(screen_plus.py) · backtest/screen_summary.json)
  구성: ① 표지 요약(KPI·조건별 충족 수·시장별) ② 한눈 표(A·B 전 종목 · 조건 ●○) ③ 종목 카드(일봉 6개월·주봉 2년 차트 + 수치)
        ④ 백테스트 근거 ⑤ 데이터 검증 기록. 서술 없음 — 전부 자동 계산값.
"""
import os, sys, json, base64, io, datetime as dt
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import yf_adapter as Y
import screen_plus as SP
from lib_ind import ichimoku_raw, cloud_at_today

FONT = "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"
try:
    fm.fontManager.addfont(FONT)
    plt.rcParams["font.family"] = "NanumGothic"
except Exception:
    pass
plt.rcParams["axes.unicode_minus"] = False

UP, DN = "#E8453C", "#2F6FED"
NAVY, GOLD = "#12325B", "#F2B705"
try:
    from zoneinfo import ZoneInfo
    _KST = ZoneInfo("Asia/Seoul")
except Exception:
    _KST = dt.timezone(dt.timedelta(hours=9))


# ════════════════════════════════════════════════════════════
# 차트
# ════════════════════════════════════════════════════════════
def _png(fig):
    b = io.BytesIO()
    fig.savefig(b, format="png", dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def _candles(ax, d, w=0.6):
    x = np.arange(len(d))
    o, h, l, c = (d[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    col = np.where(c >= o, UP, DN)
    ax.vlines(x, l, h, color=col, lw=0.7, zorder=3)
    ax.bar(x, np.abs(c - o) + (h - l) * 0.002, bottom=np.minimum(o, c), width=w, color=col, zorder=4, lw=0)
    return x


def _xt(ax, idx, n=6, fmt="%y.%m"):
    k = max(1, len(idx) // n)
    pos = list(range(0, len(idx), k))
    ax.set_xticks(pos)
    ax.set_xticklabels([idx[i].strftime(fmt) for i in pos], fontsize=6.5, color="#5A6570")


def chart_daily(df, r):
    bars = 126
    _, _, sa, sb = ichimoku_raw(df)
    a, b = cloud_at_today(sa, sb)
    ma20 = df["Close"].rolling(20).mean()
    hi = SP.prior_high(df["High"].astype(float))
    d = df.iloc[-bars:]
    fig = plt.figure(figsize=(5.0, 2.9))
    ax = fig.add_axes([0.0, 0.27, 1.0, 0.73]); av = fig.add_axes([0.0, 0.0, 1.0, 0.22], sharex=ax)
    x = _candles(ax, d)
    A, B = a.iloc[-bars:].to_numpy(), b.iloc[-bars:].to_numpy()
    ax.fill_between(x, A, B, where=A >= B, color="#2E9E5B", alpha=0.16, lw=0, zorder=1)
    ax.fill_between(x, A, B, where=A < B, color="#C0392B", alpha=0.14, lw=0, zorder=1)
    ax.plot(x, np.fmax(A, B), color="#2E9E5B", lw=0.6, alpha=0.6, zorder=2)
    ax.plot(x, ma20.iloc[-bars:].to_numpy(), color=GOLD, lw=1.6, zorder=5, label="20일선")
    h0 = hi.iloc[-1]
    if pd.notna(h0):
        ax.axhline(h0, color="#7D3C98", lw=1.0, ls="--", zorder=5)
        ax.text(x[0] + 1, h0, f" 52주 전고점 {h0:,.0f}", fontsize=6.8, color="#7D3C98", va="bottom", fontweight="bold")
    ax.annotate(f"{d['Close'].iloc[-1]:,.0f}", (x[-1], d["Close"].iloc[-1]), xytext=(4, 0), textcoords="offset points",
                fontsize=7, color=NAVY, fontweight="bold", va="center")
    ax.set_xlim(-1, len(d) + 6)
    lo = np.nanmin(np.r_[d["Low"].to_numpy(), A[~np.isnan(A)], B[~np.isnan(B)]]) if len(d) else 0
    hi_ = np.nanmax(np.r_[d["High"].to_numpy(), [h0 if pd.notna(h0) else 0]])
    ax.set_ylim(lo * 0.97, hi_ * 1.04)
    ax.tick_params(labelsize=6.5, colors="#5A6570"); ax.grid(alpha=0.18, lw=0.5)
    ax.set_title("일봉 6개월 · 20일선(금색) · 일목 구름 · 52주 전고점(보라 점선)", fontsize=7.4, color="#5A6570", loc="left", pad=2)
    plt.setp(ax.get_xticklabels(), visible=False)
    v = d["Volume"].to_numpy()
    av.bar(x, v, color=np.where(d["Close"] >= d["Open"], UP, DN), alpha=0.55, width=0.7)
    av.axhline(SP.VOL_MIN, color="#333", lw=0.7, ls=":")
    av.text(x[0], SP.VOL_MIN, f" 25만 주", fontsize=6, va="bottom", color="#333")
    av.tick_params(labelsize=6, colors="#5A6570"); av.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{v/1e4:,.0f}만"))
    for s in ("top", "right"):
        ax.spines[s].set_visible(False); av.spines[s].set_visible(False)
    _xt(av, d.index)
    return _png(fig)


def chart_weekly(df):
    w = df.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    _, _, sa, sb = ichimoku_raw(w)
    a, b = cloud_at_today(sa, sb)
    ma = w["Close"].rolling(20).mean()
    n = min(len(w), 78)
    d = w.iloc[-n:]
    fig, ax = plt.subplots(figsize=(3.3, 2.9))
    x = _candles(ax, d, 0.65)
    A, B = a.iloc[-n:].to_numpy(), b.iloc[-n:].to_numpy()
    ax.fill_between(x, A, B, where=A >= B, color="#2E9E5B", alpha=0.16, lw=0)
    ax.fill_between(x, A, B, where=A < B, color="#C0392B", alpha=0.14, lw=0)
    ax.plot(x, ma.iloc[-n:].to_numpy(), color=GOLD, lw=1.6)
    ax.tick_params(labelsize=6.5, colors="#5A6570"); ax.grid(alpha=0.18, lw=0.5)
    ax.set_title("주봉 1.5년 · 20주선(금색) · 주봉 구름", fontsize=7.4, color="#5A6570", loc="left", pad=2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    _xt(ax, d.index, 5)
    return _png(fig)


# ════════════════════════════════════════════════════════════
# HTML
# ════════════════════════════════════════════════════════════
CSS = """
@page { size: A4; margin: 11mm 10mm 12mm 10mm;
  @bottom-right { content: counter(page) " / " counter(pages); font-size: 8px; color: #8A939C; }
  @bottom-left { content: "돌파 레이더 · 정보 제공용 · 투자 자문 아님"; font-size: 8px; color: #8A939C; } }
body { font-family: 'NanumGothic', sans-serif; color: #1c2530; font-size: 10px; }
.hero { background: linear-gradient(120deg, #12325B, #245DA3); color: #fff; border-radius: 8px; padding: 12px 16px; }
.hero h1 { margin: 0; font-size: 24px; letter-spacing: 1px; } .hero .sub { font-size: 10.5px; opacity: .9; margin-top: 3px; }
.kpis { display: flex; gap: 6px; margin: 8px 0; } .kpi { flex: 1; border-radius: 7px; padding: 7px 9px; background: #F0F5FF; border: 1px solid #D6E2F5; }
.kpi .v { font-size: 22px; font-weight: bold; color: #12325B; } .kpi .l { font-size: 8.6px; color: #5A6570; }
.kpi.a { background: #EAF7EE; border-color: #BFE3CB; } .kpi.a .v { color: #1E8449; }
.kpi.b { background: #FFF6E0; border-color: #F2DDA4; } .kpi.b .v { color: #B8860B; }
h2 { font-size: 14px; color: #12325B; border-left: 5px solid #245DA3; padding-left: 7px; margin: 12px 0 5px; break-after: avoid; }
.cond { display: flex; flex-wrap: wrap; gap: 5px; } .cond div { width: 48.6%; box-sizing: border-box; background: #F7F9FC; border-radius: 6px; padding: 5px 7px; font-size: 8.8px; line-height: 1.45; }
.cond b.n { display: inline-block; background: #12325B; color: #fff; border-radius: 9px; padding: 0 6px; margin-right: 3px; }
.bar { height: 7px; background: #E3E8EF; border-radius: 4px; margin-top: 3px; } .bar i { display: block; height: 7px; background: #245DA3; border-radius: 4px; }
table { width: 100%; border-collapse: collapse; font-size: 8.8px; } th { background: #12325B; color: #fff; padding: 4px 3px; font-weight: bold; }
td { border-bottom: 1px solid #E3E8EF; padding: 4px 3px; text-align: center; } tr:nth-child(even) td { background: #FAFBFD; }
td.l { text-align: left; } td.r { text-align: right; }
.dot { font-size: 11px; } .on { color: #1E8449; } .off { color: #C9CED6; }
.tier { display: inline-block; border-radius: 4px; padding: 1px 7px; color: #fff; font-weight: bold; font-size: 9px; }
.tA { background: #1E8449; } .tB { background: #D4A017; }
.up { color: #E8453C; font-weight: bold; } .dn { color: #2F6FED; font-weight: bold; }
.card { border: 1px solid #D6E2F5; border-radius: 8px; padding: 8px 10px; margin: 0 0 9px; break-inside: avoid; }
.card .hd { display: flex; align-items: baseline; gap: 8px; border-bottom: 2px solid #E3E8EF; padding-bottom: 4px; margin-bottom: 5px; }
.card .nm { font-size: 15px; font-weight: bold; color: #12325B; } .card .meta { font-size: 8.8px; color: #5A6570; }
.card .px { margin-left: auto; font-size: 15px; font-weight: bold; }
.chips span { display: inline-block; font-size: 8.4px; border-radius: 9px; padding: 1px 7px; margin: 0 3px 3px 0; }
.chips .y { background: #EAF7EE; color: #1E6B3A; border: 1px solid #BFE3CB; } .chips .n { background: #F4F5F7; color: #8A939C; border: 1px solid #E3E8EF; }
.charts { display: flex; gap: 6px; } .charts img { display: block; } .c1 { width: 60%; } .c2 { width: 39%; }
.nums { display: flex; gap: 5px; margin-top: 5px; } .nums div { flex: 1; background: #F7F9FC; border-radius: 5px; padding: 4px 6px; font-size: 8.4px; color: #5A6570; }
.nums b { display: block; font-size: 11px; color: #1c2530; }
.box { border-left: 4px solid #245DA3; background: #F0F5FF; padding: 6px 9px; border-radius: 0 6px 6px 0; font-size: 9px; line-height: 1.55; margin: 5px 0; }
.box.w { border-left-color: #E08A00; background: #FFF9EE; } .box.g { border-left-color: #8A939C; background: #F7F9FC; }
.pg { break-before: page; }
"""


def _pc(v, d=1):
    if v is None:
        return "—"
    v *= 100
    return f'<span class="{"up" if v > 0 else ("dn" if v < 0 else "")}">{v:+.{d}f}%</span>'


def _px(v):
    return "—" if v is None else f"{v:,.0f}"


def _dot(b):
    return f'<span class="dot {"on" if b else "off"}">{"●" if b else "○"}</span>'


def _cloud_txt(r):
    out = []
    for k, lab, g in (("st_d", "20일선", "gap_d"), ("st_w", "20주선", "gap_w")):
        if r.get(k):
            out.append(f'{lab} 구름 {r[k]}' + (f'({r[g]*100:.1f}% 남음)' if r[k] == "임박" and r.get(g) is not None else ""))
    return " · ".join(out) or "—"


def _hi_txt(r):
    if not r.get("hi"):
        return "이력 부족"
    return f'{_px(r["hi"])} ({_pc(r.get("gap_hi"))})' + (f' · {r["st_h"]}' if r.get("st_h") else "")


def build(D):
    S = json.load(open(os.path.join(HERE, "screen.json"), encoding="utf-8"))
    if S.get("asof") != D:
        sys.exit(f"screen.json 기준일 {S.get('asof')} ≠ {D} — python3 screen_plus.py {D} 먼저")
    A, Bl = S["tierA"], S["tierB"]
    allr = A + Bl
    n = S["n_by_mkt"]; cnt = S["counts"]; sc = max(1, S["scanned"])
    pub = dt.datetime.now(_KST).strftime("%Y-%m-%d %H:%M")
    H = [f'<html><head><meta charset="utf-8"><title>돌파 레이더 {D}</title><style>{CSS}</style></head><body>']
    H.append(f'<div class="hero"><h1>돌파 레이더</h1><div class="sub">코스피 시총 상위 {S["universe"]["KOSPI"]} + 코스닥 시총 상위 {S["universe"]["KOSDAQ"]} · 개별 종목 전수 스캔 · '
             f'<b>기준일 {S["bars_through"]} 종가</b> · 발행 {pub} KST</div></div>')
    H.append('<div class="kpis">'
             f'<div class="kpi"><div class="v">{S["scanned"]}</div><div class="l">스캔 종목(조회 실패 {len(S["fail"])})</div></div>'
             f'<div class="kpi a"><div class="v">{len(A)}</div><div class="l">A등급 — 4조건 모두 · 코스피 {n["KOSPI"]["A"]} / 코스닥 {n["KOSDAQ"]["A"]}</div></div>'
             f'<div class="kpi b"><div class="v">{len(Bl)}</div><div class="l">B등급 — ① + 2조건 · 코스피 {n["KOSPI"]["B"]} / 코스닥 {n["KOSDAQ"]["B"]}</div></div></div>')
    C = S["cond"]
    lab = {"c1": "거래량", "c2": "구름대", "c3": "상승률", "c4": "52주 전고점"}
    H.append('<h2>조건과 이번 회차 충족 수</h2><div class="cond">' + "".join(
        f'<div><b class="n">{i}</b><b>{lab[k]}</b> — {C[k]}<div class="bar"><i style="width:{cnt[k]/sc*100:.1f}%"></i></div>'
        f'<span style="font-size:8px;color:#5A6570;">충족 {cnt[k]}종 / {sc}</span></div>'
        for i, k in zip("①②③④", ("c1", "c2", "c3", "c4"))) +
        '<div style="width:100%;"><b>등급</b> <span class="tier tA">A</span> ①②③④ 모두 충족 · <span class="tier tB">B</span> ① + ②③④ 중 2개(①은 유동성 필터라 필수) · '
        '같은 등급 안은 1개월 상승률 순. <b>매수 추천이 아니라 «조건 충족 목록»</b> — 진입·손절은 본인 규칙으로 판단.</div></div>')
    # 한눈 표
    H.append(f'<h2>한눈에 보기 — A {len(A)}종 · B {len(Bl)}종 (전 종목)</h2>')
    if allr:
        H.append('<table><thead><tr><th>등급</th><th>시장</th><th>종목</th><th>종가</th><th>1개월</th><th>1주</th>'
                 '<th>①</th><th>②</th><th>③</th><th>④</th><th>20일선</th><th>구름대</th><th>52주 전고점(거리)</th></tr></thead><tbody>')
        for r in allr:
            H.append(f'<tr><td><span class="tier t{r["tier"]}">{r["tier"]}</span></td><td>{"코스피" if r["mkt"] == "KOSPI" else "코스닥"}</td>'
                     f'<td class="l"><b>{r["name"]}</b> <span style="color:#8A939C;font-size:7.6px;">{r["code"]}</span></td>'
                     f'<td class="r">{_px(r["close"])}</td><td>{_pc(r.get("r1m"))}</td><td>{_pc(r.get("r1w"))}</td>'
                     + "".join(f'<td>{_dot(r[k])}</td>' for k in ("c1", "c2", "c3", "c4"))
                     + f'<td>{"위" if r.get("above20") else "아래"}</td><td class="l" style="font-size:8px;">{_cloud_txt(r)}</td>'
                     f'<td class="l" style="font-size:8px;">{_hi_txt(r)}</td></tr>')
        H.append('</tbody></table>')
    else:
        H.append('<div class="box w"><b>해당 종목 없음</b> — 이번 회차에는 A·B 조건을 만족한 종목이 0종이다(빈칸이 아니라 실제 0종).</div>')
    # 카드
    if allr:
        H.append(f'<h2 class="pg">종목 카드 — 차트로 확인</h2>')
    nchart = 0
    Y.prefetch_many([(f'{r["code"]}.{"KS" if r["mkt"] == "KOSPI" else "KQ"}', "5y", "1d") for r in allr])
    for r in allr:
        df, _ = Y.kr_daily(f'{r["code"]}.{"KS" if r["mkt"] == "KOSPI" else "KQ"}', cut=r["last"], rng="5y")   # 주봉 구름(52+26주)용 5년
        if df is not None and len(df) and df.index[-1].strftime("%Y-%m-%d") == r["last"]:
            if abs(df["Close"].iloc[-1] / r["close"] - 1) > 1e-6:      # screen.json(대조 정정 반영)과 같은 종가로 맞춘다
                df.loc[df.index[-1], "Close"] = r["close"]
        if df is None or len(df) < 30:
            continue
        c1, c2 = chart_daily(df, r), chart_weekly(df)
        nchart += 1
        chips = "".join(f'<span class="{"y" if r[k] else "n"}">{"✓" if r[k] else "✗"} {i} {lab[k]}</span>'
                        for i, k in zip("①②③④", ("c1", "c2", "c3", "c4")))
        H.append(f'<div class="card"><div class="hd"><span class="tier t{r["tier"]}">{r["tier"]}</span><span class="nm">{r["name"]}</span>'
                 f'<span class="meta">{r["code"]} · {"코스피" if r["mkt"] == "KOSPI" else "코스닥"} · 시총 {r["marcap"]/1e12:,.2f}조</span>'
                 f'<span class="px">{_px(r["close"])}<span style="font-size:9px;"> {_pc(r.get("r1w"))} 1주</span></span></div>'
                 f'<div class="chips">{chips}</div>'
                 f'<div class="charts"><img class="c1" src="{c1}"><img class="c2" src="{c2}"></div>'
                 '<div class="nums">'
                 f'<div>1개월 / 1주<b>{_pc(r.get("r1m"))} / {_pc(r.get("r1w"))}</b></div>'
                 f'<div>20일선 · 위치<b>{_px(r.get("ma20"))} · {"위" if r.get("above20") else "아래"}</b></div>'
                 f'<div>구름대<b style="font-size:9.4px;">{_cloud_txt(r)}</b></div>'
                 f'<div>52주 전고점<b style="font-size:9.6px;">{_hi_txt(r)}</b></div>'
                 f'<div>3일 최소 거래량<b>{_px(r.get("vol3"))}주</b></div></div></div>')
    # 백테스트
    bp = os.path.join(HERE, "backtest", "screen_summary.json")
    if os.path.exists(bp):
        B = json.load(open(bp, encoding="utf-8"))
        T = B.get("tiers") or {}
        rows = []
        for k, labk in (("A", "A등급"), ("B", "B등급"), ("ALL", "스캔 전체(비교 기준)")):
            t = T.get(k) or {}
            if not (t.get("20") or {}).get("n"):
                continue
            rows.append(f'<tr><td class="l"><b>{labk}</b></td><td class="r">{t["20"]["n"]:,}</td>' + "".join(
                f'<td>{_pc((t.get(h) or {}).get("ex_mean"), 2)}</td><td>{_pc((t.get(h) or {}).get("ex_med"), 2)}</td><td>{((t.get(h) or {}).get("win") or 0)*100:.0f}%</td>'
                for h in ("5", "20", "60")) + '</tr>')
        ab, al = (T.get("AB") or {}).get("by_mkt") or {}, (T.get("ALL") or {}).get("by_mkt") or {}
        H.append(f'<h2 class="pg">백테스트 근거 — {B.get("period","")} (생성 {B.get("generated","")})</h2>'
                 '<div class="box g">매주 마지막 거래일 종가로 판정 → 다음 거래일 종가 진입 → N거래일 뒤 수익에서 같은 기간 해당 시장 지수(코스피·코스닥) 수익을 뺀 «초과수익».</div>'
                 '<table><thead><tr><th rowspan="2">구분</th><th rowspan="2">신호 수</th><th colspan="3">5거래일</th><th colspan="3">20거래일</th><th colspan="3">60거래일</th></tr>'
                 '<tr>' + '<th>평균</th><th>중앙값</th><th>지수 이긴 비율</th>' * 3 + '</tr></thead><tbody>' + "".join(rows) + '</tbody></table>'
                 + (f'<div class="box">시장별 20거래일 평균(A+B vs 스캔 전체): 코스피 {_pc(ab["KOSPI"]["ex_mean"], 2)} vs {_pc(al["KOSPI"]["ex_mean"], 2)} · '
                    f'코스닥 {_pc(ab["KOSDAQ"]["ex_mean"], 2)} vs {_pc(al["KOSDAQ"]["ex_mean"], 2)}</div>' if ab.get("KOSPI", {}).get("n") and al.get("KOSPI", {}).get("n") else "")
                 + '<div class="box w"><b>읽는 법</b> — 평균은 «스캔 전체»보다 높지만 중앙값은 음수이고 지수를 이긴 비율은 절반 아래다: 신호 종목 대부분은 지수와 비슷하거나 못하고, 소수의 큰 상승이 평균을 끈다. '
                 f'분할·손절 없이 무작정 다 사면 대부분 종목에서 진다는 뜻이다. {B.get("caveat","")}</div>')
    src = S.get("src", {})
    H.append('<h2>데이터 검증 기록</h2><div class="box g">'
             f'일봉: 야후 v8 {src.get("yahoo",0)}종 · 네이버 대체 {src.get("naver",0)}종 · 이력 부족(신규 상장) {len(S.get("short") or [])}종'
             + (f'({", ".join(S["short"][:8])})' if S.get("short") else "") + '<br>'
             f'최신 세션 정규장 종가 대조(다음 시세): 일치 {src.get("agree",0)} · 정정 {src.get("fix",0)} · 추가 {src.get("add",0)} · 대조 불가 {src.get("skip",0)}<br>'
             f'<b>조회 실패 {len(S["fail"])}종</b>' + (f' — {", ".join(S["fail"])}' if S["fail"] else "") + '<br>'
             f'유니버스: {" · ".join(S.get("log") or [])} · 우선주·스팩·리츠 제외 · 생성 {S.get("generated","")}</div>')
    H.append('</body></html>')
    html = "\n".join(H)
    open(os.path.join(HERE, "radar.html"), "w", encoding="utf-8").write(html)
    from weasyprint import HTML
    out = os.path.join(HERE, f"radar_{D}.pdf")
    HTML(string=html, base_url=HERE).write_pdf(out)
    json.dump({"asof": D, "charts": nchart, "names": [r["name"] for r in allr]}, open(os.path.join(HERE, "radar_meta.json"), "w"), ensure_ascii=False)
    print(f"→ {out} · A {len(A)} · B {len(Bl)} · 카드 차트 {nchart}")
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python3 radar_pdf.py YYYY-MM-DD")
    build(sys.argv[1])

# -*- coding: utf-8 -*-
"""
radar_pdf.py — ★v74 «돌파 레이더» 단독 PDF (장전 브리핑과 별개 산출물)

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
    ma60 = df["Close"].rolling(60).mean()
    ax.plot(x, ma60.iloc[-bars:].to_numpy(), color="#5D6D7E", lw=1.1, ls="-", alpha=0.85, zorder=5, label="60일선")
    for h_ in (r.get("entry") or []) + (r.get("entry_past") or []):          # ★v74 진입 신호일 ▲
        k_ = len(d) - 1 - h_["day"]
        if 0 <= k_ < len(d):
            ax.annotate("▲진입", (x[k_], d["Low"].iloc[k_]), xytext=(0, -13), textcoords="offset points", ha="center",
                        fontsize=7, color="#1E8449", fontweight="bold")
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
    ax.set_title("일봉 6개월 · 20일선(금) · 60일선(회색) · 일목 구름 · 52주 전고점(보라 점선) · ▲진입 신호일", fontsize=7.4, color="#5A6570", loc="left", pad=2)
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
    ax.plot(x, w["Close"].rolling(60).mean().iloc[-n:].to_numpy(), color="#5D6D7E", lw=1.1)
    ax.tick_params(labelsize=6.5, colors="#5A6570"); ax.grid(alpha=0.18, lw=0.5)
    ax.set_title("주봉 1.5년 · 20주선(금) · 60주선(회색) · 주봉 구름", fontsize=7.4, color="#5A6570", loc="left", pad=2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    _xt(ax, d.index, 5)
    return _png(fig)


# ════════════════════════════════════════════════════════════
# HTML — ★v74 «보는 법» 하나로 통일: 등급 배지 · 신호 태그(분류 = 색, 채움 = 방금 돌파 / 테두리 = 현재 상태, ◆ = 1순위) · 숫자 빨강↑ 파랑↓
# ════════════════════════════════════════════════════════════
CAT = {"w": ("주봉 추세", "#12325B"), "d": ("일봉 돌파", "#0E7C7B"), "h": ("고점·신고가", "#7D3C98"),
       "m": ("캔들·모멘텀", "#B9770E"), "p": ("눌림목", "#6E6E2C")}
STARC = {3: "#145A32", 2: "#1E8449", 1: "#7DBF8E"}
CSS = """
@page { size: A4; margin: 10mm 9mm 11mm 9mm;
  @bottom-right { content: counter(page) " / " counter(pages); font-size: 8px; color: #8A939C; }
  @bottom-left { content: "돌파 레이더 · 정보 제공용 · 투자 자문 아님"; font-size: 8px; color: #8A939C; } }
body { font-family: 'NanumGothic', sans-serif; color: #1c2530; font-size: 9.6px; }
.hero { background: linear-gradient(120deg, #12325B, #245DA3); color: #fff; border-radius: 8px; padding: 10px 14px; }
.hero h1 { margin: 0; font-size: 22px; letter-spacing: 1px; } .hero .sub { font-size: 10px; opacity: .92; margin-top: 3px; }
.kpis { display: flex; gap: 5px; margin: 7px 0; } .kpi { flex: 1; border-radius: 7px; padding: 6px 8px; background: #F0F5FF; border: 1px solid #D6E2F5; }
.kpi .v { font-size: 20px; font-weight: bold; color: #12325B; } .kpi .l { font-size: 8.2px; color: #5A6570; line-height: 1.35; }
.kpi.e { background: #E9F7EF; border: 2px solid #1E8449; } .kpi.e .v { color: #145A32; }
h2 { font-size: 13.5px; color: #12325B; border-left: 5px solid #245DA3; padding-left: 7px; margin: 11px 0 5px; break-after: avoid; }
h2.e { border-left-color: #1E8449; color: #145A32; }
table { width: 100%; border-collapse: collapse; font-size: 8.6px; } th { background: #12325B; color: #fff; padding: 4px 3px; font-weight: bold; }
th.e { background: #145A32; }
td { border-bottom: 1px solid #E3E8EF; padding: 4px 3px; text-align: center; vertical-align: middle; } tr:nth-child(even) td { background: #FAFBFD; }
td.l { text-align: left; } td.r { text-align: right; } .nw { white-space: nowrap; }
.dot { font-size: 11px; } .on { color: #1E8449; } .off { color: #C9CED6; }
.up { color: #E8453C; font-weight: bold; } .dn { color: #2F6FED; font-weight: bold; }
.bd { display: inline-block; border-radius: 4px; padding: 1px 6px; color: #fff; font-weight: bold; font-size: 8.6px; white-space: nowrap; margin: 0 2px 1px 0; }
.bdS { background: #222; color: #F2C94C; } .bdA { background: #2C3E50; } .bdB { background: #95A5A6; }
.tg { display: inline-block; font-size: 7.6px; border-radius: 8px; padding: 0 5px; margin: 0 2px 2px 0; white-space: nowrap; border: 1.2px solid; }
.tg.top { font-weight: bold; }
.lg { border: 1.5px solid #12325B; border-radius: 8px; padding: 6px 9px; margin: 6px 0; background: #FCFDFF; break-inside: avoid; }
.lg table td { border: none; padding: 2px 4px; text-align: left; font-size: 8.6px; background: none !important; }
.lg .h { font-weight: bold; color: #12325B; white-space: nowrap; width: 70px; }
.box { border-left: 4px solid #245DA3; background: #F0F5FF; padding: 6px 9px; border-radius: 0 6px 6px 0; font-size: 8.8px; line-height: 1.55; margin: 5px 0; }
.box.w { border-left-color: #E08A00; background: #FFF9EE; } .box.g { border-left-color: #8A939C; background: #F7F9FC; }
.box.e { border-left-color: #1E8449; background: #EEF8F1; }
.card { border: 1px solid #D6E2F5; border-radius: 8px; padding: 7px 9px; margin: 0 0 8px; break-inside: avoid; }
.card.e { border: 2px solid #1E8449; }
.card .hd { display: flex; align-items: baseline; gap: 6px; border-bottom: 2px solid #E3E8EF; padding-bottom: 4px; margin-bottom: 4px; }
.card .nm { font-size: 14.5px; font-weight: bold; color: #12325B; } .card .meta { font-size: 8.4px; color: #5A6570; }
.card .px { margin-left: auto; font-size: 14px; font-weight: bold; white-space: nowrap; }
.ebar { background: #E9F7EF; border-radius: 6px; padding: 4px 7px; margin-bottom: 4px; font-size: 8.8px; color: #145A32; }
.charts { display: flex; gap: 5px; } .charts img { display: block; } .c1 { width: 60%; } .c2 { width: 39%; }
.nums { display: flex; gap: 4px; margin-top: 4px; } .nums div { flex: 1; background: #F7F9FC; border-radius: 5px; padding: 3px 5px; font-size: 8px; color: #5A6570; }
.nums b { display: block; font-size: 10.4px; color: #1c2530; }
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


def _mk(r):
    return "코스피" if r["mkt"] == "KOSPI" else "코스닥"


def _tag(t):
    col = CAT[t["cat"]][1]
    st = f"background:{col};color:#fff;border-color:{col};" if t.get("kind") == "e" else f"background:#fff;color:{col};border-color:{col};"
    return f'<span class="tg{" top" if t.get("top") else ""}" style="{st}">{"◆ " if t.get("top") else ""}{t["t"]}</span>'


def _tags(r):
    T = r.get("tags")
    if T is None:      # 하위 호환
        T = [{"cat": "d", "t": x, "top": False, "kind": "s"} for x in (r.get("sig") or [])]
    return "".join(_tag(t) for t in T) or '<span style="color:#8A939C">—</span>'


def _star(n):
    return f'<span class="bd" style="background:{STARC[n]};">진입 {"★" * n}</span>'


def _badges(r, score):
    b = ""
    if r.get("entry"):
        b += _star(r["entry"][0]["star"])
    if r["code"] in score:
        b += '<span class="bd bdS">S</span>'
    if r.get("tier"):
        b += f'<span class="bd bd{r["tier"]}">{r["tier"]}</span>'
    return b


def _hi_txt(r):
    if not r.get("hi"):
        return "이력 부족"
    return f'{_px(r["hi"])} ({_pc(r.get("gap_hi"))})' + (f' · {r["st_h"]}' if r.get("st_h") else "")


def _day_txt(h, valid):
    left = valid - h["day"]
    return (f'<b>{"오늘 신호" if h["day"] == 0 else str(h["day"]) + "일째"}</b><br><span style="font-size:7.6px;color:#5A6570;">'
            + (f'진입 유효 {left}일 더' if left > 0 else "진입 유효 마지막 날") + '</span>')


def legend(S):
    sw = "".join(_tag({"cat": k, "t": v[0], "kind": "e"}) for k, v in CAT.items())
    return ('<div class="lg"><table>'
            f'<tr><td class="h">등급</td><td>{_star(3)}{_star(2)}{_star(1)} <b>= 진입 자리(매매 후보)</b> — 셋업이 새로 생긴 지 '
            f'{S["entry_rule"]["valid"] + 1}거래일 안. 별이 많을수록 백테스트 성적이 좋은 셋업. &nbsp;'
            '<span class="bd bdS">S</span><span class="bd bdA">A</span><span class="bd bdB">B</span> <b>= 관찰 목록</b>(조건은 맞지만 «지금 들어갈 자리»는 아님)</td></tr>'
            f'<tr><td class="h">신호 색</td><td>{sw} — 색 = 신호 분류</td></tr>'
            '<tr><td class="h">채움/테두리</td><td>'
            + _tag({"cat": "d", "t": "색 채움 = 방금 돌파(타이밍)", "kind": "e"}) + _tag({"cat": "d", "t": "흰 바탕 테두리 = 지금 위치(배경)", "kind": "s"})
            + _tag({"cat": "w", "t": "◆ = 1순위(20일선·20주선을 한 번에 뚫음·20주선 구름 돌파·장대양봉)", "kind": "e", "top": False})
            + '</td></tr>'
            '<tr><td class="h">숫자 색</td><td><span class="up">빨강 = 상승</span> · <span class="dn">파랑 = 하락</span>(한국식). 신호 색과 무관.</td></tr>'
            '<tr><td class="h">차트</td><td>금색 = 20일선/20주선 · 회색 = 60일선/60주선 · 초록·빨강 음영 = 일목 구름 · 보라 점선 = 52주 전고점 · <b style="color:#1E8449">▲진입</b> = 셋업 신호일</td></tr>'
            '</table></div>')


def _entry_bt(B):
    E = (B or {}).get("entry") or {}
    return {k: v for k, v in E.items()}


def _bt_cell(v):
    if not v:
        return "—"
    s = v.get("60") or {}
    return (f'{_pc(s.get("ex_mean"))} / {_pc(s.get("ex_med"))}<br><span style="font-size:7.6px;color:#5A6570;">이긴 비율 {s.get("win", 0)*100:.0f}% · n={v.get("n", 0)}</span>')


def build(D):
    S = json.load(open(os.path.join(HERE, "screen.json"), encoding="utf-8"))
    if S.get("asof") != D:
        sys.exit(f"screen.json 기준일 {S.get('asof')} ≠ {D} — python3 screen_plus.py {D} 먼저")
    bp = os.path.join(HERE, "backtest", "screen_summary.json")
    B = json.load(open(bp, encoding="utf-8")) if os.path.exists(bp) else {}
    EB = _entry_bt(B)
    A, Bl, SS, E, EP = S["tierA"], S["tierB"], S.get("tierS") or [], S.get("entry") or [], S.get("entry_past") or []
    allr = A + Bl
    score = {r["code"] for r in SS}
    seen = set(); cards = []
    for r in E + SS + A + Bl:                       # 카드 = 진입 자리 → S → A → B (중복 1장)
        if r["code"] not in seen:
            seen.add(r["code"]); cards.append(r)
    n = S["n_by_mkt"]; cnt = S["counts"]; sc = max(1, S["scanned"])
    NH = S.get("new_high") or {"KOSPI": [], "KOSDAQ": []}
    nnh = {m: len(NH.get(m) or []) for m in ("KOSPI", "KOSDAQ")}
    tmap = {r["code"]: r for r in allr + SS + E}
    ne = S.get("n_entry") or {"KOSPI": 0, "KOSDAQ": 0}
    V = S["entry_rule"]["valid"]
    pub = dt.datetime.now(_KST).strftime("%Y-%m-%d %H:%M")
    H = [f'<html><head><meta charset="utf-8"><title>돌파 레이더 {D}</title><style>{CSS}</style></head><body>']
    H.append(f'<div class="hero"><h1>돌파 레이더</h1><div class="sub">코스피 시총 상위 {S["universe"]["KOSPI"]} + 코스닥 시총 상위 {S["universe"]["KOSDAQ"]} · 개별 종목 전수 스캔 · '
             f'<b>기준일 {S["bars_through"]} 종가</b> · 발행 {pub} KST</div></div>')
    H.append('<div class="kpis">'
             f'<div class="kpi e"><div class="v">{len(E)}</div><div class="l"><b>진입 자리</b> — 코스피 {ne["KOSPI"]} / 코스닥 {ne["KOSDAQ"]}<br>지나간 자리(3~10일 전) {len(EP)}</div></div>'
             f'<div class="kpi"><div class="v">{len(SS)}</div><div class="l">관찰 S — 20주선 구름 돌파 · 코스피 {n["KOSPI"].get("S", 0)} / 코스닥 {n["KOSDAQ"].get("S", 0)}</div></div>'
             f'<div class="kpi"><div class="v">{len(A)}</div><div class="l">관찰 A — 4조건 · 코스피 {n["KOSPI"]["A"]} / 코스닥 {n["KOSDAQ"]["A"]}</div></div>'
             f'<div class="kpi"><div class="v">{len(Bl)}</div><div class="l">관찰 B — ① + 2조건 · 코스피 {n["KOSPI"]["B"]} / 코스닥 {n["KOSDAQ"]["B"]}</div></div>'
             f'<div class="kpi"><div class="v">{nnh["KOSPI"] + nnh["KOSDAQ"]}</div><div class="l">52주 신고가 — 코스피 {nnh["KOSPI"]} / 코스닥 {nnh["KOSDAQ"]}</div></div>'
             f'<div class="kpi"><div class="v">{S["scanned"]}</div><div class="l">스캔 종목(조회 실패 {len(S["fail"])})</div></div></div>')
    H.append('<h2>보는 법</h2>' + legend(S))
    # ── 1. 진입 자리 ──
    H.append(f'<h2 class="e">① 진입 자리 — {len(E)}종 (코스피 {ne["KOSPI"]} · 코스닥 {ne["KOSDAQ"]})</h2>')
    if E:
        H.append('<table><thead><tr><th class="e">등급</th><th class="e">셋업</th><th class="e">종목</th><th class="e">신호일</th><th class="e">종가</th>'
                 '<th class="e">참고 손절선<br>(종가 −20%)</th><th class="e">셋업 백테스트 60거래일<br>평균 / 중앙값</th><th class="e">신호 태그</th></tr></thead><tbody>')
        for r in E:
            h = r["entry"][0]
            more = "".join(f'<br><span style="font-size:7.6px;color:#145A32;">+ {x["name"]}</span>' for x in r["entry"][1:])
            H.append(f'<tr><td>{_star(h["star"])}</td><td class="l"><b>{h["name"]}</b>{more}</td>'
                     f'<td class="l"><b>{r["name"]}</b><br><span style="color:#8A939C;font-size:7.6px;">{r["code"]} · {_mk(r)}</span></td>'
                     f'<td>{_day_txt(h, V)}<br><span style="font-size:7.4px;color:#8A939C;">{h["date"]}</span></td>'
                     f'<td class="r">{_px(r["close"])}<br>{_pc(r.get("r1d"))}</td><td class="r">{_px(r["close"] * 0.8)}</td>'
                     f'<td>{_bt_cell(EB.get(h["key"]))}</td><td class="l">{_tags(r)}</td></tr>')
        H.append('</tbody></table>')
    else:
        H.append('<div class="box w"><b>오늘은 진입 자리 없음</b>(실제 0종) — 셋업이 새로 생긴 종목이 없다. 관찰 목록에서 다음 자리를 기다린다.</div>')
    if EP:
        H.append('<div style="font-size:9px;font-weight:bold;color:#5A6570;margin:6px 0 2px;">지나간 자리 — 신호 후 3~10거래일(진입 유효 기간 지남 · 참고)</div>'
                 '<table><thead><tr><th>셋업</th><th>종목</th><th>신호일</th><th>신호일 종가 → 현재</th><th>신호 태그</th></tr></thead><tbody>')
        for r in EP:
            h = r["entry_past"][0]
            H.append(f'<tr><td class="l">{"★" * h["star"]} {h["name"]}</td><td class="l"><b>{r["name"]}</b> <span style="color:#8A939C;font-size:7.6px;">{_mk(r)}</span></td>'
                     f'<td>{h["day"]}일 전 ({h["date"]})</td><td class="r">{_px(h["trig_close"])} → {_px(r["close"])} ({_pc(r["close"] / h["trig_close"] - 1)})</td><td class="l">{_tags(r)}</td></tr>')
        H.append('</tbody></table>')
    rows_ = "".join(
        f'<tr><td>{_star(x["star"])}</td><td class="l"><b>{x["name"]}</b></td><td class="l">{x["desc"]}</td><td>{_bt_cell(EB.get(x["key"]))}</td>'
        f'<td>{_pc(((EB.get(x["key"]) or {}).get("20") or {}).get("ex_mean"))}</td></tr>' for x in S.get("entry_setups") or [])
    base = EB.get("BASE")
    H.append('<table style="margin-top:6px;"><thead><tr><th class="e">등급</th><th class="e">셋업</th><th class="e">조건(거래량 ① 필수 · 돌파는 최근 5거래일 안)</th>'
             '<th class="e">60거래일 평균 / 중앙값</th><th class="e">20거래일 평균</th></tr></thead><tbody>' + rows_
             + (f'<tr><td>—</td><td class="l">기준</td><td class="l">거래량 ①만 충족(비교용)</td><td>{_bt_cell(base)}</td><td>{_pc((base.get("20") or {}).get("ex_mean"))}</td></tr>' if base else "")
             + '</tbody></table>'
             f'<div class="box e"><b>매매 적용</b> — 신호일 다음 거래일부터 {V}거래일 안에 진입(백테스트 = 다음 날 시가 진입 · 3일 뒤 진입해도 수익 대부분 유지). '
             '2개월(40~60거래일) 보유 기준. 돌파 직후는 흔들림이 커서 −10% 손절이나 20일선 이탈 청산은 상승 전에 털린다 — <b>재난 손절 −20%</b>만 두고 종목당 비중을 나눈다. '
             '별 셋 셋업은 표본이 적어(4년 78건) 수치가 들쭉날쭉할 수 있다. 눌림 반등(★)은 기준과 큰 차이가 없다 — 다른 신호와 겹칠 때만 본다.</div>')
    # ── 2. 관찰 목록 ──
    H.append(f'<h2>② 관찰 목록 — S {len(SS)} · A {len(A)} · B {len(Bl)} (조건 충족 · 진입 자리가 생기면 ①로 올라간다)</h2>')
    C = S["cond"]
    H.append('<div class="box g">'
             f'<span class="bd bdS">S</span> {S.get("core_txt", "")}<br>'
             f'<span class="bd bdA">A</span> A등급 = ①②③④ 모두 · <span class="bd bdB">B</span> B등급 = ① + ②③④ 중 2개 — '
             f'① 거래량 {C["c1"]} · ② 구름대 {C["c2"]} · ③ 상승률 {C["c3"]} · ④ 52주 전고점 {C["c4"]}<br>'
             f'조건별 충족: ① {cnt["c1"]} · ② {cnt["c2"]} · ③ {cnt["c3"]} · ④ {cnt["c4"]}종 / {sc}. '
             f'신호 태그: 주요 이평선 돌파 = {S.get("ma_x_txt", "")}.</div>')
    obs = []
    for r in SS + allr:
        if r["code"] not in {x["code"] for x in obs}:
            obs.append(r)
    if obs:
        H.append('<table><thead><tr><th>등급</th><th>종목</th><th>종가</th><th>1개월</th><th>1주</th><th>①</th><th>②</th><th>③</th><th>④</th><th>신호 태그</th><th>52주 전고점(거리)</th></tr></thead><tbody>')
        for r in obs:
            H.append(f'<tr><td class="nw">{_badges(r, score)}</td><td class="l"><b>{r["name"]}</b><br><span style="color:#8A939C;font-size:7.4px;">{r["code"]} · {_mk(r)}</span></td>'
                     f'<td class="r">{_px(r["close"])}</td><td>{_pc(r.get("r1m"))}</td><td>{_pc(r.get("r1w"))}</td>'
                     + "".join(f'<td>{_dot(r[k])}</td>' for k in ("c1", "c2", "c3", "c4"))
                     + f'<td class="l">{_tags(r)}</td><td class="l" style="font-size:7.8px;">{_hi_txt(r)}</td></tr>')
        H.append('</tbody></table>')
    else:
        H.append('<div class="box w"><b>해당 종목 없음</b> — 관찰 조건 충족 0종(실제 0종).</div>')
    # ── 3. 52주 신고가 ──
    H.append(f'<h2>③ 52주 신고가 — 코스피 {nnh["KOSPI"]}종 · 코스닥 {nnh["KOSDAQ"]}종</h2>'
             f'<div class="box g">{S.get("nh_txt", "")}. 대상 = 위와 같은 코스피·코스닥 시총 상위 각 200.</div>')
    for m, mn in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        L = NH.get(m) or []
        H.append(f'<h3 style="font-size:11px;color:#7D3C98;margin:7px 0 3px;">{mn} 52주 신고가 {len(L)}종</h3>')
        if not L:
            H.append(f'<div class="box w">{mn} — 기준일 52주 신고가 종목 없음(실제 0종).</div>'); continue
        H.append('<table><thead><tr><th>종목</th><th>종가</th><th>당일</th><th>당일 고가</th><th>직전 52주 고가</th><th>1개월</th><th>시총(조)</th><th>등급</th><th>신호 태그</th></tr></thead><tbody>')
        for r in L:
            rr = tmap.get(r["code"], r)
            H.append(f'<tr><td class="l"><b>{r["name"]}</b> <span style="color:#8A939C;font-size:7.4px;">{r["code"]}</span></td>'
                     f'<td class="r">{_px(r["close"])}</td><td>{_pc(r.get("r1d"))}</td><td class="r">{_px(r.get("high"))}</td><td class="r">{_px(r.get("hi52"))}</td>'
                     f'<td>{_pc(r.get("r1m"))}</td><td class="r">{r["marcap"]/1e12:,.2f}</td><td class="nw">{_badges(rr, score) or "—"}</td><td class="l">{_tags(r)}</td></tr>')
        H.append('</tbody></table>')
    # ── 4. 카드 ──
    if cards:
        H.append('<h2 class="pg">④ 종목 카드 — 진입 자리 → S → A → B</h2>')
    nchart = 0
    Y.prefetch_many([(f'{r["code"]}.{"KS" if r["mkt"] == "KOSPI" else "KQ"}', "5y", "1d") for r in cards])
    for r in cards:
        df, _ = Y.kr_daily(f'{r["code"]}.{"KS" if r["mkt"] == "KOSPI" else "KQ"}', cut=r["last"], rng="5y")
        if df is not None and len(df) and df.index[-1].strftime("%Y-%m-%d") == r["last"]:
            if abs(df["Close"].iloc[-1] / r["close"] - 1) > 1e-6:
                df.loc[df.index[-1], "Close"] = r["close"]
        if df is None or len(df) < 30:
            continue
        c1, c2 = chart_daily(df, r), chart_weekly(df)
        nchart += 1
        eb = ""
        if r.get("entry"):
            h = r["entry"][0]
            eb = (f'<div class="ebar">{_star(h["star"])} <b>{h["name"]}</b> — {h["desc"]} · 신호일 {h["date"]}({"오늘" if h["day"] == 0 else str(h["day"]) + "일째"}) · '
                  f'참고 손절선 {_px(r["close"] * 0.8)}(종가 −20%)</div>')
        H.append(f'<div class="card{" e" if r.get("entry") else ""}"><div class="hd">{_badges(r, score)}<span class="nm">{r["name"]}</span>'
                 f'<span class="meta">{r["code"]} · {_mk(r)} · 시총 {r["marcap"]/1e12:,.2f}조</span>'
                 f'<span class="px">{_px(r["close"])}<span style="font-size:9px;"> {_pc(r.get("r1d"))} 당일</span></span></div>'
                 f'{eb}<div>{_tags(r)}</div>'
                 f'<div class="charts"><img class="c1" src="{c1}"><img class="c2" src="{c2}"></div>'
                 '<div class="nums">'
                 f'<div>1개월 / 1주<b>{_pc(r.get("r1m"))} / {_pc(r.get("r1w"))}</b></div>'
                 f'<div>20일선 / 60일선<b>{_px(r.get("ma20"))} / {_px(r.get("ma60"))}</b></div>'
                 f'<div>20주선 / 주봉 구름 상단<b>{_px(r.get("ma20w"))} / {_px(r.get("ctop_w"))}</b></div>'
                 f'<div>52주 전고점<b style="font-size:9.4px;">{_hi_txt(r)}</b></div>'
                 f'<div>①②③④<b>{"".join(_dot(r[k]) for k in ("c1", "c2", "c3", "c4"))}</b></div></div></div>')
    # ── 5. 백테스트 ──
    if B:
        T = B.get("tiers") or {}
        H.append(f'<h2 class="pg">⑤ 백테스트 근거 — {B.get("period","")} (생성 {B.get("generated","")})</h2>')
        if EB:
            H.append(f'<div class="box g"><b>진입 자리</b> — {(B.get("entry_rule") or {}).get("method", "")}</div>'
                     '<table><thead><tr><th class="e" rowspan="2">셋업</th><th class="e" rowspan="2">신호 수</th><th class="e" colspan="2">10거래일</th><th class="e" colspan="2">20거래일</th>'
                     '<th class="e" colspan="2">40거래일</th><th class="e" colspan="3">60거래일(≈2개월)</th><th class="e" colspan="2">60거래일 기간 분할</th></tr><tr>'
                     + '<th class="e">평균</th><th class="e">중앙값</th>' * 3 + '<th class="e">평균</th><th class="e">중앙값</th><th class="e">수익 낸 비율</th><th class="e">2023~24</th><th class="e">2025~</th></tr></thead><tbody>')
            for key, nm in [(x["key"], f'{"★" * x["star"]} {x["name"]}') for x in S.get("entry_setups") or []] + [("BASE", "기준(① 거래량만)")]:
                v = EB.get(key)
                if not v:
                    continue
                H.append(f'<tr><td class="l"><b>{nm}</b></td><td class="r">{v["n"]:,}</td>'
                         + "".join(f'<td>{_pc(v[h].get("ex_mean"))}</td><td>{_pc(v[h].get("ex_med"))}</td>' for h in ("10", "20", "40"))
                         + f'<td>{_pc(v["60"].get("ex_mean"))}</td><td>{_pc(v["60"].get("ex_med"))}</td><td>{v["60"].get("win", 0)*100:.0f}%</td>'
                         f'<td>{_pc(v["train60"].get("ex_mean"))}</td><td>{_pc(v["test60"].get("ex_mean"))}</td></tr>')
            H.append('</tbody></table>')
        rows = []
        for k, labk in (("S", "관찰 S"), ("A", "관찰 A"), ("B", "관찰 B"), ("ALL", "스캔 전체(비교 기준)")):
            t = T.get(k) or {}
            if not (t.get("20") or {}).get("n"):
                continue
            rows.append(f'<tr><td class="l"><b>{labk}</b></td><td class="r">{t["20"]["n"]:,}</td>' + "".join(
                f'<td>{_pc((t.get(h) or {}).get("ex_mean"), 2)}</td><td>{_pc((t.get(h) or {}).get("ex_med"), 2)}</td>' for h in ("20", "40", "60")) + '</tr>')
        H.append('<div class="box g" style="margin-top:8px;"><b>관찰 목록</b> — 매주 마지막 거래일 종가로 판정 → 다음 거래일 종가 진입 → 같은 기간 시장 지수 수익을 뺀 «초과수익».</div>'
                 '<table><thead><tr><th rowspan="2">구분</th><th rowspan="2">표본(종목×주)</th><th colspan="2">20거래일</th><th colspan="2">40거래일</th><th colspan="2">60거래일</th></tr>'
                 '<tr>' + '<th>평균</th><th>중앙값</th>' * 3 + '</tr></thead><tbody>' + "".join(rows) + '</tbody></table>'
                 + f'<div class="box w"><b>읽는 법</b> — 관찰 목록(S·A·B)은 «조건을 만족하는 상태»라 같은 종목이 여러 주 반복되고 진입 시점이 정해지지 않는다. '
                 f'매매는 ① 진입 자리로 한다. {B.get("caveat","")}</div>')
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
    json.dump({"asof": D, "charts": nchart, "names": [r["name"] for r in cards], "nh": nnh, "S": len(SS), "E": len(E), "EP": len(EP)},
              open(os.path.join(HERE, "radar_meta.json"), "w"), ensure_ascii=False)
    print(f"→ {out} · 진입 {len(E)} · S {len(SS)} · A {len(A)} · B {len(Bl)} · 카드 차트 {nchart}/{len(cards)}")
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("사용법: python3 radar_pdf.py YYYY-MM-DD")
    build(sys.argv[1])

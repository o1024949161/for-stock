# -*- coding: utf-8 -*-
"""
build.py — data.json(실측) + research.json(그날의 리서치·해석) → briefing.html (14코너)
구조·계산·레이아웃은 전부 여기 고정. 매일 바뀌는 건 research.json 뿐이다.
실행: python3 build.py
"""
import json, base64, os, re
from style import CSS
from lib_ind import (WEIGHTS, stop_tiers, chart_levels, k_of,
                     band_of, next_signals, SCORE_BANDS, ZERO_SIGS)
import config as C
import build_plus as BP

def dual_html(x):
    d = x.get("dual")
    if not d: return ""
    t = "회귀형" if d["is_rev"] else "추세형"
    s = (f'· <b>적용 모델</b> — {d["model"]} <b>{d["used"]:.1f}점({d["band"]})</b> · '
         f'<b>종목 성격</b> 상관 {d["char"]:+.2f}({t}) · '
         f'<span style="font-size:8.8px;">{d["band_note"]}</span>')
    if d.get("is_warn"):
        s += (f'<br><b class="warn">⚠ 역방향 경고</b> — 회귀형인데 추세점수 {d["trend_score"]:.1f} → '
              f'추세점수가 높은 건 매수가 아니라 «경고»다(표본외 {d["trend_warn"]}).')
    return s

# ════════════════════════════════════════════════════════════
# ★v55/v56 수치 플레이스홀더 (2026-08-30 신설 · 기존 로직 무수정)
#   research.json 서술에 실측 숫자를 «손으로» 적다가 2026-08-30 신선도 게이트 탈락.
#   («코스피 종가 6,803.36» — 10일선 값을 코스피 종가 옆에 적었다.)
#   서술은 자리표시자만 쓰고, 숫자는 여기서 data.json으로부터 주입한다.
#
#   {{kospi.close}}            → D["kospi"]["close"]        (기본 서식 ,.2f)
#   {{macro.코스피.chg_pct:+.2f}}
#   {{kr.삼성전자.ma20:,.0f}}  → D["kr"]["삼성전자"]["ma20"]
#   {{us.샌디스크.close:,.2f}}
#   {{pct:kospi.ma20|kospi.close}}   → (ma20/close-1)*100 → «-2.5%»  (★v56 파생 수치)
#   해석 실패 시 «치환하지 않고» 그대로 두고 경고 — 조용히 틀린 값이 들어가지 않게 한다.
# ════════════════════════════════════════════════════════════
def _pick(D, path, _miss, token):
    cur = D
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            _miss.append(token); return None
    return cur


def _inject(obj, D, _miss):
    import re as _re

    def pct(m):
        """★v56 — «현재가 대비 −2.5%» 류의 파생 수치도 손타이핑하지 않는다.
        {{pct:kospi.ma20|kospi.close}} → (a/b-1)*100 을 +.1f%% 로."""
        a = _pick(D, m.group(1), _miss, m.group(0))
        b = _pick(D, m.group(2), _miss, m.group(0))
        fmt = m.group(3) or "+.1f"
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or not b:
            _miss.append(m.group(0)); return m.group(0)
        return format((a / b - 1) * 100, fmt) + "%"

    def one(m):
        path, fmt = m.group(1), (m.group(2) or ",.2f")
        cur = D
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                _miss.append(m.group(0)); return m.group(0)
        try:
            return format(cur, fmt) if isinstance(cur, (int, float)) else str(cur)
        except Exception:
            _miss.append(m.group(0)); return m.group(0)
    if isinstance(obj, str):
        # ★v62 경로에 공백·/·&·괄호 허용(«구글 Class C» · «원/달러» · «S&P500» · «필라델피아반도체(SOX)»)
        obj = _re.sub(r"\{\{pct:([A-Za-z0-9_가-힣. /&()]+?)\|([A-Za-z0-9_가-힣. /&()]+?)(?::([^}]+))?\}\}", pct, obj)
        return _re.sub(r"\{\{(?!@)([A-Za-z0-9_가-힣. /&()]+?)(?::([^}]+))?\}\}", one, obj)
    if isinstance(obj, dict):
        return {k: _inject(v, D, _miss) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_inject(v, D, _miss) for v in obj]
    return obj


D = json.load(open("data.json"))
R = json.load(open("research.json"))
_miss = []
R = _inject(R, D, _miss)
if _miss:
    print("  ⚠ ★v56 플레이스홀더 해석 실패 " + str(len(_miss)) + "건(원문 유지):", _miss[:5])
else:
    print("  ✔ ★v56 수치 플레이스홀더 주입 완료")
kr, us, mac, K = D["kr"], D["us"], D["macro"], D["kospi"]
sec, fred = D["sector"], D["fred"]

def _fresh_guard(R, D):
    import sys, datetime as _dt
    M = R.get("meta", {})
    d_asof = D.get("asof")
    r_asof = M.get("asof")
    errs, warns = [], []

    if not d_asof:
        errs.append("data.json에 asof가 없다")
    if r_asof != d_asof:
        errs.append(f"기준일 불일치 — research.meta.asof={r_asof} vs data.asof={d_asof}. "
                    f"서술이 다른 회차의 것이다")
    try:
        if M.get("pub") and d_asof and _dt.date.fromisoformat(M["pub"]) <= _dt.date.fromisoformat(d_asof):
            errs.append(f"발행일({M['pub']})이 기준일({d_asof}) 이전이거나 같다")
    except Exception:
        errs.append(f"발행일 형식 오류: {M.get('pub')}")

    import re, json as _json
    ks = D.get("kospi", {}).get("close")
    if ks:
        body = _json.dumps({k: v for k, v in R.items() if k != "log8"}, ensure_ascii=False)
        cand = set()
        for m in re.finditer(r"코스피[^0-9]{0,12}([0-9]{1,2},[0-9]{3}\.[0-9]{2})", body):
            cand.add(float(m.group(1).replace(",", "")))
        bad = [c for c in cand if abs(c / ks - 1) > 0.001]
        if bad:
            errs.append("서술 본문의 코스피 종가가 실측과 다르다 — "
                        f"실측 {ks:,.2f} vs 서술 {', '.join(f'{b:,.2f}' for b in sorted(bad))}")

    if not (R.get("headline") or []):
        errs.append("headline이 비어 있다 — 이 회차 서술이 아직 작성되지 않았다")

    if D.get("log8"):
        _lg = [l for l in D["log8"] if l.get("kind") in ("실패", "경고")]
        if _lg:
            warns.append("§8 실패/경고 " + str(len(_lg)) + "건: "
                         + ", ".join(l["item"] for l in _lg[:4]))
    for w in warns:
        print("  ⚠", w)
    if errs:
        print("\n" + "=" * 68)
        print("❌ 신선도 게이트 탈락 — 조립을 중단한다 (★v50)")
        for e in errs:
            print("   ·", e)
        print("=" * 68)
        print("조치: 이 회차의 research.json을 실측 기준일에 맞춰 새로 작성한 뒤 다시 실행한다.")
        print("      (RUNBOOK §2 리서치 8종 이행 → research.json 작성 → build.py)")
        sys.exit(2)
    print(f"  ✔ 신선도 게이트 통과 — 서술·실측 모두 기준일 {d_asof}")


_fresh_guard(R, D)
M = R["meta"]
FX  = mac["원/달러"]["close"]
BTC = mac["비트코인"]
ALL = {**C.KR_UNIVERSE, **C.US_UNIVERSE,
       **{k: v["ticker"] for k, v in D.get("kr", {}).items()},
       **{k: v["ticker"] for k, v in D.get("us", {}).items()}}
ENH = D["enhance_kr"] + D["enhance_us"]
TRACKL = getattr(C, "TRACK", C.WATCH)                     # ★v62.1 비교표·트래커 = 카드 + 추적 전용(개수 자유)
CUR = {n: c for n, _, _, c in TRACKL}
CODE = {n: c for n, c, _, _ in TRACKL}

H = [CSS]; A = H.append
def b64(p): return "data:image/png;base64," + base64.b64encode(open(p, "rb").read()).decode()
def pct(v, d=2):
    return f'<span class="{"up" if v>0 else ("dn" if v<0 else "")}">{v:+.{d}f}%</span>'
def num(v, d=0): return f"{v:,.{d}f}"
def sig(c): return f'<span class="d d{c}">●</span>'
def money(cur, v): return f"{v:,.0f}원" if cur == "₩" else f"${v:,.2f}"
hold = D.get("holdings", {})
def X(n): return kr[n] if n in kr else (us[n] if n in us else hold[n])
def cur_of(n): return CUR.get(n, "₩" if n in kr else "$")
def m_amt(cur, v):
    cl = "up" if v > 0 else ("dn" if v < 0 else ""); sgn = "+" if v >= 0 else "-"
    body = f"{abs(v):,.0f}원" if cur == "₩" else f"${abs(v):,.2f}"
    return f'<span class="{cl}"><b>{sgn}{body}</b></span>'
def m_neg(cur, v): return "−" + money(cur, abs(v))

POS = {n: dict(p) for n, p in getattr(C, "POSITIONS", {}).items()}
def held(n): return n in POS and POS[n]["qty"] > 0
def pnl(n):
    p, x = POS[n], X(n)
    cost, val = p["avg"]*p["qty"], x["close"]*p["qty"]
    return {"avg": p["avg"], "qty": p["qty"], "since": p.get("since", "-"),
            "cost": cost, "val": val, "amt": val-cost,
            "rate": (x["close"]/p["avg"]-1)*100,
            "day": x["close"]*p["qty"] - (x["prev"] if "prev" in x else x["close"])*p["qty"]}
def krw(v): return f"{v:,.0f}원"
def signed(v, unit="원"):
    c = "up" if v > 0 else ("dn" if v < 0 else "")
    return f'<span class="{c}"><b>{v:+,.0f}{unit}</b></span>'
def acct_of(n):
    if cur_of(n) == "₩": return C.ACCOUNT_KR
    return C.ACCOUNT_US or C.ACCOUNT_KR
HELD = [n for n in POS if held(n)]
WATCHONLY = [n for n, _, _, _ in C.WATCH if not held(n)]          # 카드 중 미보유
TRACK_ONLY = [n for n, _, _, _ in TRACKL if not held(n)]           # 비교표 중 미보유
def W_of(n):
    """카드 종목은 research.watch(분석 작성), 추적 전용은 research.track(자동: 규칙 판정·컨센 목표)."""
    return (R.get("watch") or {}).get(n) or (R.get("track") or {}).get(n) or {}
HELD_KRW = [n for n in HELD if cur_of(n) == "₩"]
HELD_USD = [n for n in HELD if cur_of(n) == "$"]
def _tot(names):
    cost = sum(pnl(n)["cost"] for n in names); val = sum(pnl(n)["val"] for n in names)
    return cost, val, val-cost, ((val/cost-1)*100 if cost else 0.0)
KRW_COST, KRW_VAL, KRW_AMT, KRW_RATE = _tot(HELD_KRW)
USD_COST, USD_VAL, USD_AMT, USD_RATE = _tot(HELD_USD)

def stop_of(n):
    x, q = X(n), POS[n]["qty"]; a = POS[n]["avg"]
    S = stop_tiers(x, a, C.STOP_CAP, C.ATR_K_TABLE, C.STOP_FRAC, C.STOP_QTY, C.STOP_SNAP)
    rows, risk = [], 0.0
    for lab, nm2, v, fr in S["tiers"]:
        cut = q * fr
        loss = (x["close"] - v) * cut
        risk += loss
        rows.append({"lab": lab, "src": nm2, "lv": v, "pct": (v/x["close"]-1)*100,
                     "qty": cut, "loss": loss})
    S.update({"rows": rows, "risk": risk, "risk_wide": risk, "rule2": None,
              "risk_single": (x["close"]-S["s3"])*q,
              "adopt": f'3단 분할 · 캡 {C.STOP_CAP*100:.0f}% · 동적배수 {S["k"]:g}xATR'})
    return S

def plan_of(n, tech, cons):
    x = X(n); Cp, At = x["close"], x["atr"]
    pull = max(x["bb_low"], x["cloud_bot"])
    if pull >= Cp*0.995: pull = min(x["bb_low"], Cp*0.97)
    brk = min(x["cloud_top"], x["ma20"])
    if brk <= Cp: brk = max(x["cloud_top"], x["ma20"])
    out = {}
    for nm, e in [("눌림 대기(권장)", pull), ("돌파 추격", brk)]:
        kk = k_of(x["atr_pct"], C.ATR_K_TABLE)
        sf, sv = e*(1-C.STOP_CAP), e - kk*At
        st = max(sf, sv)
        out[nm] = {"entry": e, "e_pct": (e/Cp-1)*100, "stop": st, "s_fix": sf, "s_vol": sv,
                   "s_pct": (st/e-1)*100, "t_tech": tech, "t_cons": cons,
                   "rr": (tech-e)/(e-st) if e > st else 0,
                   "rr_cons": (cons-e)/(e-st) if e > st else 0}
    return out
PLAN = {n: plan_of(n, W_of(n)["t_tech"], W_of(n)["t_cons"]) for n, _, _, _ in TRACKL if W_of(n)}

def plan_enh(n):
    x = X(n); Cp, At = x["close"], x["atr"]
    pull = max(x["bb_low"], x["cloud_bot"], x["ma20"]*0.94)
    if pull >= Cp*0.995: pull = Cp*0.965
    brk = x["hi22"] if x["gap_hi60"] > -6 else min(x["ma20"], x["cloud_top"])
    if brk <= Cp: brk = max(x["hi22"], Cp*1.02)
    o = {}
    for nm, e in [("눌림 대기(권장)", pull), ("신고가 돌파", brk)]:
        kk = k_of(x["atr_pct"], C.ATR_K_TABLE)
        s = max(e*(1-C.STOP_CAP), e - kk*At)
        t = x["hi60"] if x["hi60"] > e*1.05 else e*1.18
        o[nm] = {"entry": e, "e_pct": (e/Cp-1)*100, "stop": s, "s_pct": (s/e-1)*100,
                 "s_fix": e*(1-C.STOP_CAP), "s_vol": e-kk*At, "t": t, "rr": (t-e)/(e-s) if e > s else 0}
    return o
PLAN_E = {n: plan_enh(n) for n in ENH}
# ★v63 차트 판독(권장) 계획 — chart_pick.json(apply_pick)이 정한 진입·손절·목표를 첫 시나리오로 둔다
CPK = (D.get("chartpick") or {}).get("picks", {})
for _n in ENH:
    _q = CPK.get(_n)
    if _q:
        _e, _s, _t = _q["entry"], _q["stop"], _q["target"]; _Cp = X(_n)["close"]
        PLAN_E[_n] = {"차트 판독(권장)": {"entry": _e, "e_pct": (_e/_Cp-1)*100, "stop": _s, "s_pct": (_s/_e-1)*100,
                                       "s_fix": _s, "s_vol": _s, "t": _t, "rr": _q["rr"], "basis": _q["pattern"]},
                      "눌림 대기(보수)": PLAN_E[_n]["눌림 대기(권장)"]}   # ★v63 «신고가 돌파» 공식안은 판독 계획과 겹쳐 생략

def axis6(x):
    Cp = x["close"]
    a1 = ("구름 위","g","강세대") if Cp > x["cloud_top"] else (("구름 아래","r","약세대") if Cp < x["cloud_bot"] else ("구름 안","y","중립대"))
    pb = x["pb"]
    a2 = (f"{pb:.2f}","g","밴드 중상단") if .5<=pb<=.8 else ((f"{pb:.2f}","y","밴드 하중단") if .2<=pb<.5 else (f"{pb:.2f}","r","밴드 하단 이탈권" if pb<.2 else "밴드 상단 밖"))
    r = x["rsi"]
    a3 = (f"{r:.0f}","g","중립~강세") if 50<=r<=70 else ((f"{r:.0f}","y","약세 or 과열") if (40<=r<50 or 70<r<=80) else (f"{r:.0f}","r","과매도" if r<40 else "과열"))
    g = x["gap_hi60"]
    a4 = (f"{g:+.1f}%","g","여유 있음") if -20<=g<=-5 else ((f"{g:+.1f}%","y","전고 근접") if -5<g<=3 else (f"{g:+.1f}%","r","과열" if g>3 else "전고와 너무 멂"))
    h, hp = x["macd_hist"], x["macd_hist_prev"]
    a5 = ("호전","g","양전환·상승") if (h>0 and h>hp) else (("개선 중","y","음전이나 축소") if h>hp else ("약화","r","하락"))
    v = x["vs_ma20"]
    a6 = (f"{v:+.1f}%","g","20일선 위") if v>0 else ((f"{v:+.1f}%","y","20일선 접점") if v>-2 else (f"{v:+.1f}%","r","20일선 아래"))
    return [("일목(구름 위치)",)+a1, ("%b (밴드 위치)",)+a2, ("RSI(일)",)+a3,
            ("전고 이격(60봉)",)+a4, ("MACD",)+a5, ("캔들/20일선",)+a6]

def ceiling(x):
    Cp = x["close"]
    b6 = [("주봉 RSI ≥ 75", x["rsi_w"]>=75, f'{x["rsi_w"]:.1f}'),
          ("볼린저 상단 종가 돌파", Cp > x["bb_up"], f'종가 {Cp:,.0f} vs 상단 {x["bb_up"]:,.0f}'),
          ("전고점(52주) 도달", x["gap_hi252"]>=-1, f'{x["gap_hi252"]:+.1f}%'),
          ("일봉 RSI ≥ 70", x["rsi"]>=70, f'{x["rsi"]:.1f}'),
          ("거래량 급증 ×2", x["vol_ratio"]>=2, f'{x["vol_ratio"]:.2f}배'),
          ("60일선 이탈", Cp < x["ma60"], f'{x["vs_ma60"]:+.1f}%')]
    p4 = [("볼린저 상단 밖 종가", Cp > x["bb_up"], f'%b {x["pb"]:.2f}'),
          ("단기선 이격 과대(>3ATR)", (Cp-x["ema9"]) > 3*x["atr"], f'이격 {Cp-x["ema9"]:,.0f} vs 3ATR {3*x["atr"]:,.0f}'),
          ("RSI 하락 다이버전스", x["rsi_div"], "점등" if x["rsi_div"] else "없음"),
          ("클라이맥스 거래량(×3)", x["vol_ratio"]>=3, f'{x["vol_ratio"]:.2f}배')]
    return b6, p4

# ★v62 경량 강조(D) + «한 번 쓰고 여러 곳» 참조(C) + 자동 칸(B)
MARKUP = os.environ.get("BRIEF_MARKUP") or getattr(C, "MARKUP", "lite")
EXD = D.get("extra") or {}
STK = EXD.get("stocks") or {}
try:
    BS0 = json.load(open("brief_state.json", encoding="utf-8"))
except Exception:
    BS0 = {}
def _stops_line():
    out = []
    for n in HELD:
        S_ = stop_of(n); cur_ = cur_of(n)
        out.append(f'<b>[보유] {n}</b> 1차 {money(cur_, S_["s1"])} · 최종 {money(cur_, S_["s3"])}({S_["s_pct"]:+.1f}%)')
    for n in TRACK_ONLY:
        q_ = PLAN[n]["눌림 대기(권장)"]
        out.append(f'[관찰] {n} 눌림 진입 {money(cur_of(n), q_["entry"])} · 손절 {money(cur_of(n), q_["stop"])}')
    return " · ".join(out)
def _events_line(k=4):
    return " · ".join(f'{e.get("when","")} {e.get("what","")}' for e in (R.get("calendar") or [])[:k])
_TOK = {"stops": _stops_line(), "events": _events_line(),
        "verdict": ((R.get("topdown") or {}).get("verdict") or {}).get("label", "")}
_rmiss = []
R = BP.lite_convert(R, _TOK, MARKUP, _rmiss)
if _rmiss:
    print("  ⚠ ★v62 참조(=경로) 해석 실패:", _rmiss[:5])
print(f"  ✔ ★v62 강조 모드 = {MARKUP}")
M = R["meta"]
# 자동 칸 — 비어 있으면 build가 채운다
if not (R.get("risk") or {}).get("modes"):
    R.setdefault("risk", {})["modes"] = ("손절·진입 기준선(자동) — " + _stops_line()
                                         + '. 단계별 정확한 손절가는 카드의 손절 3단 표를 따르며 <b class="warn">판단은 종가로만</b>.')
if not (R.get("risk") or {}).get("events"):
    R["risk"]["events"] = "이번 회차 이벤트(캘린더 자동) — " + _events_line()
if not R.get("tracker_events"):
    R["tracker_events"] = _events_line(3)
if not R.get("shrink"):
    R["shrink"] = "축소 코너 없음 — 전 코너 규격대로 완주(§8 미확인 항목은 해당 칸에 사유 병기)"

A(f'''<div class="banner"><h1>데일리 마켓 브리핑 · {M["mode"]}</h1><div class="sub">
<span class="pill">발행 {M["pub"]}</span><span class="pill">기준일 {M["asof_label"]}</span>
<span class="pill">대상 {M["next"]}</span><span class="pill">데이터 yfinance + FRED + 웹검색</span>
<span class="pill">{M["position"]}</span>{("".join(f'<span class="pill">{n} {pnl(n)["qty"]}주 @ {money(cur_of(n),pnl(n)["avg"])}</span>' for n in HELD))}{(f'<span class="pill" style="background:#C0392B;">국장 {KRW_AMT:+,.0f}원 ({KRW_RATE:+.2f}%)</span>' if HELD_KRW else "")}{(f'<span class="pill" style="background:#1F6F43;">미장 {"+" if USD_AMT>=0 else "−"}${abs(USD_AMT):,.2f} ({USD_RATE:+.2f}%)</span>' if HELD_USD else "")}</div></div>
<div class="box-navy pb-avoid"><div style="font-size:12.5px;font-weight:bold;margin-bottom:4px;">📌 오늘 한 줄 요약</div>
<div style="line-height:1.65;">{"<br>".join("· "+s for s in R["headline"])}</div></div>
<div class="box box-a pb-avoid"><span class="chip c-amber">📖 용어 박스 (1회 정의 — 이후 재정의 금지)</span>
<div style="font-size:9.6px;line-height:1.6;margin-top:3px;">
<b>RSI</b> 과열·과매도 온도계(70↑ 과열/30↓ 과매도) · <b>일목균형표</b> 전환선(9)·기준선(26)·<b>구름</b>(미래 지지·저항대: 위=강세, 안=중립, 아래=약세) ·
<b>볼린저밴드(20,±2σ)</b> 평균선 위아래 변동폭 띠 · <b>%b</b> 밴드 안 위치(0=하단,1=상단) · <b>ATR</b> 하루 평균 변동폭 ·
<b>R:R</b> 손실 1을 걸었을 때 기대 이익 배수(2 이상이면 유리) · <b>손절 규격</b> 고정(앵커×0.92)과 변동성(앵커−3×ATR) 중 <b>넓은 쪽</b>을 그대로 채택 ·
<b>리스크 노출</b> 손절선까지 밀렸을 때의 손실 금액(<b class="warn">판정이 아니라 실측 표기</b>) · <b>6%룰</b> 월 누적 손실 6%면 그 달 매매 중단 ·
<b>국고채 3년물</b> 한국 통화정책 기대를 가장 민감하게 반영하는 시장금리 · <b>이동평균(10·20·60일)</b> 단기·중기·중장기 추세선 ·
<b>★v62 신규</b> — EWY·외국인 선물·미 2년물·실질금리·시장 폭·RS 백분위·앵커드 VWAP·판단 매트릭스·차트 점수(강화 카드 선정)는 <b>맨 뒤 📘 해설 부록</b>에 «무엇·왜·어떻게 읽나»로 풀어 두었다.</div></div>''')

nf = D.get("night_futures_proxy", {})
vixr = mac["VIX"]["close"] / mac["VIX3M"]["close"]
IN0 = R["index_notes"]
def _head(k):
    if k == "코스피":
        return (f'<b>{K["close"]:,.2f} ({K["chg"]:+.2f}%)</b> — 20일선 {(K["close"]/K["ma20"]-1)*100:+.1f}% · '
                f'60일선 {(K["close"]/K["ma60"]-1)*100:+.1f}% · RSI {K["rsi"]:.1f}')
    if k == "야간선물":
        return f'<b>≈{nf.get("value",0):,.2f} ({nf.get("chg",0):+.2f}%) · Tier{nf.get("tier")}</b> — {nf.get("note","")}'
    v = mac.get(k) or {}
    if not v.get("close"):
        return ""
    dec = 3 if k == "미국채10년" else (0 if k == "비트코인" else 2)
    if k == "비트코인":
        return (f'<b>${v["close"]:,.0f} ({v.get("chg_pct",0):+.2f}%)</b> · 6만$ 대비 {(v["close"]/C.BTC_ALERT-1)*100:+.1f}% · '
                f'고점 대비 {(v["close"]/v["hi252"]-1)*100:+.1f}% → ' + ("<b class=\'vg\'>경보 아님</b>" if v["close"] > C.BTC_ALERT else "<b class=\'vr\'>유동성 경보</b>"))
    return f'<b>{"$" if k=="비트코인" else ""}{v["close"]:,.{dec}f} ({v.get("chg_pct",0):+.2f}%)</b> · {v.get("date","")}'
IN = {k: (_head(k) + (" — " + IN0[k] if IN0.get(k) else "")) for k in
      ["코스피","코스닥","야간선물","S&P500","나스닥","필라델피아반도체(SOX)","VIX","VIX3M","원/달러","달러/엔","WTI","브렌트","미국채10년","비트코인"]}
for _k, _v in IN0.items():
    if _k not in IN:
        IN[_k] = _v
# ★v59: KOSPI200 현물 행 제외(코스피와 중복). 야간선물 프록시로 선물 신호는 유지.
rows = [("코스피", num(K["close"],2), K["chg"], IN["코스피"]),
        ("코스닥", num(mac["코스닥"]["close"],2), mac["코스닥"]["chg_pct"], IN["코스닥"]),
        ("코스피200 야간선물(프록시)", f'≈{num(nf.get("value",0),2)}', nf.get("chg",0), IN["야간선물"])]
# ★v59: 달러/엔(JPY=X) 추가 — 엔캐리 청산 모니터(원/달러 바로 뒤)
for k in ["S&P500","나스닥","필라델피아반도체(SOX)","VIX","VIX3M","원/달러","달러/엔","WTI","브렌트","미국채10년"]:
    v = mac[k]
    rows.append((k, num(v["close"],2) + ("%" if k=="미국채10년" else ""), v["chg_pct"], IN[k]))
rows.append(("비트코인(BTC-USD)", "$"+num(BTC["close"],0), BTC["chg_pct"], IN["비트코인"]))
_IX = R.get("index_extra") or []
if not _IX:
    _fl = (EXD.get("flows") or {})
    _k, _q = _fl.get("KOSPI") or {}, _fl.get("KOSDAQ") or {}
    if _k:
        _ag = "두 소스 일치" if (_k.get("agree") and all(_k["agree"].values())) else "단일/불일치 — §8"
        _IX.append({"name": "외국인 수급(코스피/코스닥)", "value": f'{_k["frn"]:+,.0f}억 / {(_q.get("frn") or 0):+,.0f}억', "chg": None,
                    "note": (f'코스피 외국인 {BP._eok(_k["frn"])} · 기관 {BP._eok(_k["inst"])} · 개인 {BP._eok(_k["ind"])} '
                             f'| 외국인 5일 {BP._eok(_k.get("frn_5d"))} · 20일 {BP._eok(_k.get("frn_20d"))} · '
                             f'{"연속 순매수" if (_k.get("frn_streak") or 0) > 0 else "연속 순매도"} {abs(_k.get("frn_streak") or 0)}일 '
                             f'<span style="font-size:8.4px;">({_k.get("src","")} · 네이버 대조: {_ag})</span>')})
    _r3 = (EXD.get("rates") or {}).get("kr3y")
    if _r3:
        _IX.append({"name": "국고채 3년물", "value": f'{_r3["val"]:.3f}%', "chg": None,
                    "note": f'전일 대비 {BP._pc(_r3.get("chg_bp"),1,"bp")} · {_r3["date"]} · <span style="font-size:8.4px;">{_r3["src"]}</span>'})
    for _nm in ("외국인 수급(코스피/코스닥)", "국고채 3년물"):
        if not any(e["name"] == _nm for e in _IX):
            _IX.append({"name": _nm, "value": "—", "chg": None, "note": "자동 수집 실패 — §8 참조"})
for e in _IX:
    rows.append((e["name"], e["value"], e.get("chg"), e["note"] + ((" — " + (R.get("index_extra_notes") or {}).get(e["name"], ""))
                                                                    if (R.get("index_extra_notes") or {}).get(e["name"]) else "")))
A('<table><caption class="corner-cap">① 지수 · 선물 · 시황표 (16종 실측)</caption><thead><tr>'
  '<th style="width:16%">항목</th><th style="width:12%">종가</th><th style="width:9%">등락</th><th>비고 (맥락)</th></tr></thead><tbody>')
for n, v, c, note in rows:
    cell = pct(c) if isinstance(c, (int, float)) else (c or "—")
    A(f'<tr><td class="tl"><b>{n}</b></td><td class="tr">{v}</td><td class="tc">{cell}</td><td class="tl">{note}</td></tr>')
A('</tbody></table>')
A(f'<div class="box box-b" style="font-size:9.6px;">➡ <b>그래서 지금</b> — {R["index_sogo"]}</div>')
A(BP.lead_board_html(D, R))

MB = R["macro_2x2"]
A('<div class="corner">매크로 한눈에</div><table class="g2 pb-avoid"><tr>')
for key, col, bg, ttl in [("호재","#1E8449","#F1FAF3","🟢 호재"), ("반락","#C0392B","#FDF2F1","🔴 반락 요인")]:
    A(f'<td style="border-left-color:{col};background:{bg};"><div class="t" style="color:{col};">{ttl}</div><div>{MB[key]}</div></td>')
A('</tr><tr>')
for key, col, bg, ttl in [("미국장","#245DA3","#F0F5FF","🔵 미국장 (간밤)"), ("정책","#E08A00","#FFF9EE","🟠 정책 / 이벤트")]:
    A(f'<td style="border-left-color:{col};background:{bg};"><div class="t" style="color:{col};">{ttl}</div><div>{MB[key]}</div></td>')
A(f'</tr></table><div class="box box-b" style="font-size:9.6px;">➡ <b>그래서 지금</b> — {MB["sogo"]}</div>')

A(f'''<div class="corner pgnew">★ KOSPI 일봉 차트</div>
<table class="chartwrap"><tr><td>
<div class="ct">📈 KOSPI 일봉 — 6개월(126봉) + 일목 구름 26봉 미래투영 · 이평 3중(10·20·60) · 볼린저(20,2σ) · 전환/기준선 · <b>MACD(12·26·9)</b> · <b>★v45 레벨 보드 + 매물대 패널</b></div>
<img src="{b64("charts/kospi.png")}">
<div class="cap"><b>캡션</b> — {R["kospi_caption"]}<br><b>현재 위치 해석</b> — {R["kospi_read"]}</div>
</td></tr></table>''')

LEVEL_SRC = [("20일선", K["ma20"]), ("일목 구름 상단", K["ctop"]), ("60일선", K["ma60"]),
             ("일목 구름 하단", K["cbot"]), ("볼린저 하단", K["bb_low"]), ("최근 22봉 저점", K["lo22"])]
above = sorted([t for t in LEVEL_SRC if t[1] >  K["close"]], key=lambda t:  t[1])
below = sorted([t for t in LEVEL_SRC if t[1] <= K["close"]], key=lambda t: -t[1])
LV = [(f"저항{i+1}", nm, v) for i, (nm, v) in enumerate(above)][::-1] \
   + [("현재", "코스피 종가", K["close"])] \
   + [(f"지지{i+1}", nm, v) for i, (nm, v) in enumerate(below)]
A('<div class="corner pgnew">② 코스피 시나리오 (3분할)</div><div class="sub2">① 레벨 표 (전부 실측 계산값 · 구분은 현재가 기준 자동 부여)</div>')
A('<table class="pb-avoid"><thead><tr><th style="width:11%">구분</th><th style="width:15%">지표</th><th style="width:13%">지수</th>'
  '<th style="width:11%">현재가 대비</th><th>의미 (실측 병기)</th></tr></thead><tbody>')
for lab, nm, v in LV:
    gap = (v/K["close"]-1)*100
    hl = ' style="background:#FFF6D6;"' if lab == "현재" else ""
    col = "#C0392B" if lab.startswith("저항") else ("#245DA3" if lab.startswith("지지") else "#12325B")
    A(f'<tr{hl}><td class="tc"><b style="color:{col}">{lab}</b></td><td class="tc"><b>{nm}</b></td>'
      f'<td class="tr"><b>{num(v,2)}</b></td>'
      f'<td class="tc">{pct(gap,1) if lab!="현재" else "—"}</td><td class="tl">{R["levels"][nm]}</td></tr>')
A('</tbody></table>')
A('<div class="cap">※ <b>구분(저항/지지)은 라벨 고정이 아니라 현재가와 비교해 매 회차 자동 부여</b>된다 — 숫자가 위면 저항, 아래면 지지. '
  '가까운 쪽이 1번이다. 구름 하단처럼 현재가 위에 있으면 「지지대」가 아니라 <b class="warn">저항</b>으로 표기된다.</div>')
S = R["scenario"]
A(f'''<table class="g2 pb-avoid"><tr>
<td style="border-left-color:#1E8449;background:#F1FAF3;"><div class="t" style="color:#1E8449;">② 상방 시나리오</div>
<div>{S["up"]}<div style="margin-top:4px;padding:4px 6px;background:#fff;border-radius:3px;border:1px dashed #1E8449;">
<b>▶ 핵심 종목 대응</b> — {S["up_watch"]}</div></div></td>
<td style="border-left-color:#C0392B;background:#FDF2F1;"><div class="t" style="color:#C0392B;">③ 조정 시나리오</div>
<div>{S["dn"]}<div style="margin-top:4px;padding:4px 6px;background:#fff;border-radius:3px;border:1px dashed #C0392B;">
<b>▶ 핵심 종목 대응</b> — {S["dn_watch"]}</div></div></td></tr></table>
<div class="box-navy pb-avoid"><span class="chip" style="background:#FFE14D;color:#16243F;">④ 개장 후 체크포인트</span>
<div style="margin-top:4px;line-height:1.6;">{"<br>".join(f"<b>{i+1}.</b> {c}" for i,c in enumerate(S["checkpoints"]))}</div></div>''')

A('<div class="corner pgnew">②-2 탑다운 신호등 — 3층 (L0 수급 최우선)</div>')
A('''<div class="box box-a pb-avoid" style="font-size:9.6px;"><b>📖 보는 법</b> — 위에서 아래로 <b>L0 수급 → L1 매크로 → L2 반도체 사이클</b>.
<b>수급(L0)이 가장 중요하다</b>(사용자 원칙). ● <span class="dg">초록</span>=호재 · ● <span class="dy">노랑</span>=보통 · ● <span class="dr">빨강</span>=악재 ·
● <span class="dgr">회색</span>=검색·계산을 실제로 하고도 못 구한 항목(§8 기록). 각 층 아래 "종합" 1줄, 맨 아래 <b>최종 판정 → 종목 카드 진입 판단</b>으로 연결.</div>''')
for layer, title, boxcls in [("L0","레이어 0 — 수급 (맨 위 · 최우선)","box-r"),
                             ("L1","레이어 1 — 범용 매크로","box-g"),
                             ("L2","레이어 2 — 반도체 / 메모리 사이클 (핵심 종목 직결)","box-a")]:
    A(f'<div class="sub2">{title}</div>')
    A('<table class="pb-avoid"><thead><tr><th style="width:16%">지표</th><th style="width:26%">오늘 값 (실측)</th>'
      '<th style="width:6%">신호</th><th>쉬운 말 한 줄</th></tr></thead><tbody>')
    for row in R["topdown"][layer]:
        A(f'<tr><td class="tl"><b>{row["k"]}</b></td><td class="tl">{row["v"]}</td>'
          f'<td class="tc">{sig(row["c"])}</td><td class="tl">{row["e"]}</td></tr>')
    A('</tbody></table>')
    A(f'<div class="box {boxcls}"><b class="sogo">▶ {layer} 종합</b> — {R["topdown"][layer+"_sum"]}</div>')
V = R["topdown"]["verdict"]
A(f'''<div class="box-navy pb-avoid" style="border-left-color:#E0A800;">
<div style="font-size:13px;font-weight:bold;margin-bottom:5px;">🚦 탑다운 종합 판정 — <span style="color:#FFD54A;">{V["label"]}</span></div>
<div style="line-height:1.65;"><b>① 신호 집계</b> — {V["tally"]}<br>
<b>② 행동 지침</b> — <span class="hl">{V["action"]}</span><br>
<b>③ 카드 연결</b> — {V["link"]}</div></div>''')

def judge(rw, rm):
    if rw>5 and rm>5:   return ("주도", "#C0392B")
    if rw>0 and rm>0:   return ("우위", "#E08A00")
    if rw>0 or rm>0:    return ("중립", "#5A6570")
    if rw>-5 and rm>-5: return ("약세", "#245DA3")
    return ("열위", "#2f6fed")
A('<div class="corner pgnew">③ 섹터 RS 보드 (12섹터)</div>')
A('<table class="pb-avoid"><thead><tr><th style="width:15%">섹터 (대표주)</th><th>주간%</th><th>RS(주)</th>'
  '<th>월간%</th><th>RS(월)</th><th style="width:9%">판정</th><th style="width:38%">해설</th></tr></thead><tbody>')
for k, v in sorted(sec["data"].items(), key=lambda x: -x[1]["rs_w"]):
    j, col = judge(v["rs_w"], v["rs_m"])
    A(f'<tr><td class="tl"><b>{k}</b><br><span style="font-size:8.4px;color:#6B7680;">{v["rep"]}</span></td>'
      f'<td class="tc">{pct(v["w"],1)}</td><td class="tc">{pct(v["rs_w"],1)}</td>'
      f'<td class="tc">{pct(v["m"],1)}</td><td class="tc">{pct(v["rs_m"],1)}</td>'
      f'<td class="tc"><b style="color:{col}">{j}</b></td><td class="tl">{R["sector_notes"].get(k,"")}</td></tr>')
A(f'</tbody></table><div class="cap">RS = 섹터 수익률 − 코스피 수익률. 코스피 기준: 주간 {sec["ks_w"]:+.2f}% / 월간 {sec["ks_m"]:+.2f}%. '
  f'섹터 수익률은 대표주 2종 <b>동일가중 평균 프록시</b>(각주).</div>')
A(f'''<div class="box box-b pb-avoid"><span class="chip c-blue">🏆 PICK 상위 3</span> {R["sector_pick"]}
<div style="margin-top:5px;padding:6px 8px;background:#fff;border:1px dashed #245DA3;border-radius:4px;">
<b>▶ 재진입 분산 관점 — "현금 100%에서 첫 진입을 어느 섹터부터 설계할 것인가"</b><br>{R["sector_diversify"]}</div></div>''')

A(f'<div class="corner pgsec">④ 핵심 종목 분석 — {len(C.WATCH)}종 · 9블록 카드 + 판단 매트릭스 (보유 {len([n for n,_,_,_ in C.WATCH if held(n)])}종 · 관찰 {len(WATCHONLY)}종 · 동일 강도)</div>')
A(f'<div class="box box-b" style="font-size:9.6px;">★ {R["watch_intro"]}</div>')
BADGE_COL = {"진입 검토": "#1E8449", "진입 검토(조건부)": "#1E8449", "관망": "#E08A00", "회피": "#C0392B",
             "홀드": "#1E8449", "홀드(손절선 엄수)": "#186A3B", "분할 익절": "#00897B",
             "추가매수 검토": "#245DA3", "손절": "#C0392B", "보유·관망": "#E08A00"}

def _news_rows(nm, x, W):
    auto = f'{money(cur_of(nm), x["close"])} ({x["chg"]:+.2f}%) · 20일선 {x["vs_ma20"]:+.1f}% · RS 백분위 {x.get("rs_pct","—")}'
    st = STK.get(nm) or {}
    if st.get("frn_5d_amt") is not None:
        auto += f' · 외국인 5일 {st["frn_5d_amt"]:+,.0f}억 · 기관 5일 {st.get("inst_5d_amt",0):+,.0f}억'
    if st.get("target_mean"):
        auto += f' · 컨센 목표가 {money(cur_of(nm), st["target_mean"])}'
    return [[str(x.get("date") or D["asof"])[5:10].replace("-", "/"), BP._lite_str(auto)]] + [r for r in (W.get("news") or []) if r and r[0] or (r and r[1])]
_RULES = {}
for _wi, (nm, code, tk, cur) in enumerate(C.WATCH):
    x = X(nm); W = R["watch"][nm]; p = PLAN[nm]
    q1, q2 = p["눌림 대기(권장)"], p["돌파 추격"]
    b6, p4 = ceiling(x)
    npar = sum(1 for _, o, _ in p4 if o); nb6 = sum(1 for _, o, _ in b6 if o)
    hot = x["rsi_w"] >= 75 or x["close"] > x["bb_up"]; conf = x["nsig"] >= 6
    bcol = BADGE_COL.get(W["badge"], "#E08A00")
    bd = ('<span class="pillw bad-hot">과열</span>' if hot else '') + ('<span class="pillw bad-hi">고확신</span>' if conf else '')
    _pg = '' if _wi == 0 else ' pgsec'
    A(f'''<div class="card{_pg}"><div class="chead"><span class="nm">{nm}</span><span class="tk">{code}</span>
    <span class="rt"><span class="pillw">{money(cur,x["close"])}</span>
    <span class="pillw">{"▲" if x["chg"]>0 else "▼"} {abs(x["chg"]):.2f}%</span>
    <span class="pillw">19신호 {x["score"]:.1f}점</span>{bd}</span><div style="clear:both"></div></div><div class="cbody">''')

    A(f'''<div class="blk"><span class="chip c-navy">① 한눈에</span><div class="box-navy" style="margin-top:2px;">
    <div style="font-size:12px;"><b style="background:{bcol};color:#fff;padding:2px 9px;border-radius:10px;">진입 판단 : {W["badge"]}</b>
    <span style="margin-left:7px;font-size:9.6px;opacity:.85;">{W.get("pos_note", M["position_note"])}</span></div>
    {(f'<div style="margin-top:4px;font-size:11px;background:#0f1c33;border-radius:4px;padding:3px 7px;">'
      f'· <b>평가손익</b> — <b style="font-size:13px;color:{"#FF8A80" if pnl(nm)["amt"]<0 else "#7BE8A5"};">'
      f'{pnl(nm)["amt"]:+,.0f}원 ({pnl(nm)["rate"]:+.2f}%)</b> &nbsp;'
      f'<span style="opacity:.85;">평단 {money(cur,pnl(nm)["avg"])} × {pnl(nm)["qty"]}주 = 매입 {pnl(nm)["cost"]:,.0f}원 → 평가 {pnl(nm)["val"]:,.0f}원</span></div>'
      if held(nm) else "")}
    <div style="margin-top:5px;">· <b>근거</b> — {W["why"]}</div>
    <div style="margin-top:3px;">· <b>행동 지침</b> — <span class="hl">{W["action"]}</span></div>
    <div style="margin-top:3px;color:#FF8A80;">· <b>위험 지침</b> — {W["danger"]}</div></div></div>''')

    if held(nm):
        P, S = pnl(nm), stop_of(nm)
        rr_up = (R["watch"][nm]["t_cons"] - x["close"]) / (x["close"] - S["stop"]) if x["close"] > S["stop"] else 0
        A(f'''<div class="blk keep"><span class="chip c-gray">② 포지션 상태 — <b>보유 중</b> (실계산)</span>
        <table><thead><tr><th>평단</th><th>수량</th><th>매입금액</th><th>평가금액</th>
        <th>평가손익</th><th>수익률</th><th>손절선 (앵커)</th><th>손절 시 손실</th></tr></thead><tbody>
        <tr><td class="tr"><b>{money(cur,P["avg"])}</b></td><td class="tc">{P["qty"]}주</td>
        <td class="tr">{money(cur,P["cost"])}</td><td class="tr">{money(cur,P["val"])}</td>
        <td class="tr">{m_amt(cur,P["amt"])}</td>
        <td class="tc"><b class="{"vg" if P["rate"]>0 else "vr"}">{P["rate"]:+.2f}%</b></td>
        <td class="tr"><b class="warn">{money(cur,S["s1"])}</b><span style="font-size:8.4px;"> ← 1차</span><br>
        <b class="warn">{money(cur,S["s3"])}</b><span style="font-size:8.4px;"> ← 최종({S["s_pct"]:+.1f}%)<br>{S["mode"]} · {S["adopt"]}</span></td>
        <td class="tr"><b class="warn">{m_neg(cur,S["risk"])}</b><br><span style="font-size:8.4px;">3단 누적</span></td></tr></tbody></table>
        <div class="box box-r"><b>▶ 보유 판단</b> — {W["hold_read"]}</div></div>''')
        A('<div class="blk keep"><span class="chip c-red">② -2 손절 3단 분할 (v42 · 캡 '
          + f'{C.STOP_CAP*100:.0f}% · 동적 배수 {S["k"]:g}×ATR)</span>'
          + '<table><thead><tr><th style="width:13%">단계</th><th style="width:17%">근거</th><th>손절선</th>'
            '<th>현재가 대비</th><th>축소 수량</th><th>이 단계 손실</th><th style="width:27%">행동</th></tr></thead><tbody>')
        _ACT = ["종가 이탈 시 <b>1/3 축소</b> — 전량 아님",
                "종가 이탈 시 <b>추가 1/3 축소</b>",
                "종가 이탈 시 <b class='warn'>잔여 전량 정리</b>"]
        for _i, r in enumerate(S["rows"]):
            A(f'<tr><td class="tc"><b>{r["lab"]}</b></td><td class="tc">{r["src"]}</td>'
              f'<td class="tr"><b class="warn">{money(cur, r["lv"])}</b></td>'
              f'<td class="tc"><b class="vr">{r["pct"]:+.2f}%</b></td>'
              f'<td class="tc">{r["qty"]:.0f}주<br><span style="font-size:8.4px;">(1/3)</span></td>'
              f'<td class="tr">{m_neg(cur, r["loss"])}</td><td class="tl">{_ACT[_i]}</td></tr>')
        _save = (1 - S["risk"]/S["risk_single"])*100 if S["risk_single"] else 0
        A(f'''</tbody></table>
        <div class="box box-r"><b>▶ 손절 규격(1-3 · v42)</b> — 앵커 <b>{money(cur,S["anchor"])}</b>({S["mode"]}) ·
        ATR <b>{x["atr_pct"]:.1f}%</b> → 동적 배수 <b>{S["k"]:g}×</b> ·
        {"<b class='warn'>변동성 상한(캡) 적용</b>" if S["capped"] else "캡 미적용(변동성이 낮아 배수가 먼저 걸림)"} →
        최종선 <b class="warn">{money(cur,S["s3"])}</b>({S["s_pct"]:+.1f}%).<br>
        <span class="hl">3단을 전부 맞았을 때의 누적 손실 = {m_neg(cur,S["risk"])}</span> —
        같은 손절선을 한 번에 전량 적용했을 때({m_neg(cur,S["risk_single"])}) 대비 <b class="vg">{_save:.0f}% 절감</b>.<br>
        <b>▶ 시간 손절</b> — 진입 트리거가 꺼진 채 <b>1차 경계선 아래 {C.STOP_TIME_D}거래일</b> 지속 시 단계와 무관하게 축소 검토.<br>
        <b>▶ 재진입 규칙</b> — 축소 후 트리거가 다시 켜지면 <b>같은 비율로 되돌린다</b>(축소는 영구 청산이 아니다).<br>
        <b>▶ 목표(컨센 {money(cur,R["watch"][nm]["t_cons"])}) 기준 잔여 R:R</b> — <b>{rr_up:.2f}</b>
        (현재가에서 <b>최종선</b>까지의 손실 기준)</div></div>''')
    else:
        A(f'''<div class="blk"><span class="chip c-gray">② 포지션 상태 — <b>미보유(관찰)</b></span><div class="box">
        <b>{M["position_line"]}</b><br><b>재진입 조건 요약</b> — {W["trigger"]}</div></div>''')

    A(f'''<table class="chartwrap"><tr><td><span class="chip c-purple">③ 차트</span>
    <div class="ct">📈 {nm} 일봉 — 6개월 + 구름 26봉 미래투영 · 이평 3중 · 볼린저 · 전환/기준선 · <b>MACD(12·26·9)</b></div>
    <img src="{b64(f"charts/{code}.png")}">
    <div class="cap">{(f'<b class="warn">붉은 굵은 점선 = 평단 {money(cur,pnl(nm)["avg"])}</b> · <b class="warn">주황 음영 = 손절 구간 {money(cur,stop_of(nm)["s3"])}~{money(cur,stop_of(nm)["s1"])}</b>(3단선이 −1~2%에 밀집해 선 3개는 지웠다 — 단계별 숫자는 아래 ④ 손절 3단 분할 표에서 본다)'
       if held(nm) else f'평단선 없음(무포지션). <b>진입 후보선 = 20일선 {money(cur,x["ma20"])}</b> · <b>손절 후보선 = {money(cur,q1["stop"])}</b>(눌림 진입 기준)')}. ★v45 <b>레벨 보드</b> 신설 — 차트 오른쪽에 <b>이평(10·20·60)·볼린저(상/중/하)·일목(전환·기준·구름)·매물대(POC·VAH·VAL)·미충족 갭·직전 스윙 고점/눌림목</b>을 한데 모아 <b>저항 R1~R5 / 지지 S1~S5</b>로 정렬해 표기한다(현재가 ±25% 이내만). 가격 패널에는 <b>가장 가까운 R1·S1과 매물대 POC 3개 선만</b> 그려 캔들·이평·구름을 가리지 않는다. 우측 <b>매물대 패널</b>은 표시구간 거래량을 가격대별로 쌓은 것이며, 금색 막대가 <b>POC(거래가 가장 많이 쌓인 가격대)</b>다.</div>
    </td></tr></table>''')

    A('<div class="blk keep"><span class="chip c-blue">④ ★ 진입 실행표</span><table><thead><tr>'
      '<th style="width:17%">시나리오</th><th>진입가 (현재가 대비)</th><th>손절 (넓은 쪽 채택)</th>'
      '<th>목표 (기술 / 컨센)</th><th style="width:13%">R:R</th></tr></thead><tbody>')
    for sc in ["눌림 대기(권장)", "돌파 추격"]:
        q = p[sc]; rc = "vg" if q["rr"]>=2 else ("vy" if q["rr"]>=1 else "vr")
        A(f'''<tr><td class="tc"><b>{sc}</b></td>
        <td class="tc"><b>{money(cur,q["entry"])}</b><br><span style="font-size:8.8px;">({pct(q["e_pct"],1)})</span></td>
        <td class="tc"><b>{money(cur,q["stop"])}</b><br><span style="font-size:8.8px;">({pct(q["s_pct"],1)})</span></td>
        <td class="tc">{money(cur,q["t_tech"])}<br><span style="font-size:8.8px;">컨센 {money(cur,q["t_cons"])}</span></td>
        <td class="tc"><b class="{rc}">{q["rr"]:.2f}</b><br><span style="font-size:8.8px;">컨센 {q["rr_cons"]:.2f}</span></td></tr>''')
    A('</tbody></table>')
    A(f'''<table class="g2"><tr>
    <td style="border-left-color:#245DA3;background:#F0F5FF;"><div class="t">ⓐ 진입 존 — 무엇이 확인되면</div>
    {W["trigger"]}<br><b>눌림 존</b>: {money(cur,q1["entry"])} 부근(볼린저 하단·구름 하단 겹침). <b>돌파 존</b>: {money(cur,q2["entry"])} 종가 회복.</td>
    <td style="border-left-color:#245DA3;background:#F0F5FF;"><div class="t">ⓑ 분할 진입 방식</div>
    <b>{C.SPLIT[0]} / {C.SPLIT[1]} / {C.SPLIT[2]}</b> — 1차 {C.SPLIT[0]}%(트리거 점등), 2차 {C.SPLIT[1]}%(20일선 안착 3일), 3차 {C.SPLIT[2]}%(60일선 회복).
    <b class="warn">한 번에 다 사지 않는다.</b><br><span style="font-size:9px;">★v41: <b>2%룰 폐기</b>로 1회 투입 금액을 규칙이 정해주지 않는다 — 이 종목의 손절폭 <b>{abs(q1["s_pct"]):.0f}%</b>(ATR {x["atr_pct"]:.1f}%)를 보고 <b>본인이 감당할 손실 금액 ÷ 손절폭</b>으로 직접 정한다.</span></td>
    </tr><tr>
    <td style="border-left-color:#C0392B;background:#FDF2F1;"><div class="t">ⓒ 손절 후보 (둘 중 넓은 쪽)</div>
    ★v42 규격 — 상한식(진입가×{1-C.STOP_CAP:.2f}) = <b>{money(cur,q1["s_fix"])}</b> vs 변동성식(진입가−{k_of(x["atr_pct"],C.ATR_K_TABLE):g}×ATR) = <b>{money(cur,q1["s_vol"])}</b> → <b class="warn">좁은(높은) 쪽 {money(cur,q1["stop"])} 채택</b>.
    <br><span style="font-size:9px;">ATR {x["atr_pct"]:.1f}% → 동적 배수 <b>{k_of(x["atr_pct"],C.ATR_K_TABLE):g}×</b>. <b>손절폭은 어떤 경우에도 {C.STOP_CAP*100:.0f}%를 넘지 않는다</b> — 고정 3×ATR이 폭락기에 −40%까지 벌어지던 문제를 캡으로 막는다. 실제 청산은 <b>3단 분할</b>로 1/3씩.</span></td>
    <td style="border-left-color:#C0392B;background:#FDF2F1;"><div class="t">ⓓ 진입 회피 조건</div>
    · <b>포물선 천장 2개 이상 점등</b> (현재 <b class="{"vr" if npar>=2 else "vg"}">{npar}개</b>)<br>
    · <b>탑다운 회피 모드</b> 진입 (현재 {V["short"]})<br>
    · <b>L0 방어 모드 지속</b> (현재 {R["topdown"]["L0_short"]})<br>· {W["avoid"]}</td>
    </tr></table></div>''')

    A(f'''<div class="blk"><span class="chip c-teal">⑤ 맥락 (웹 리서치)</span>
    <div class="box box-g" style="font-size:9.8px;line-height:1.6;">
    <b>① 최근 뉴스</b><br>{"".join(f'&nbsp;&nbsp;· <b>{d}</b> — {t}<br>' for d,t in _news_rows(nm, x, W))}
    <b>② 목표가</b> — {W["tgt"]}<br>
    <b>③ 세부 (증권사 · 목표가 · 발간일)</b> — {W["tgt_detail"]}<br>
    <b>④ 실적 · 이벤트</b> — {W["earnings"]}<br>
    <b>⑤ 밸류에이션</b> — {W["valuation"]}<br>
    <b>⑥ 해석 (회사가 나빠졌나 vs 주가가 비싸졌나)</b> — {W["read"]}<br>
    <b>⑦ ★ 무엇이 확인되면 진입</b> — {W["trigger"]}</div></div>''')

    A('<div class="blk keep"><span class="chip c-red">⑥ 천장 / 과열 상시 감시</span><table><thead>'
      '<tr><th colspan="3" style="background:#FDECEA;">기본 6신호</th><th colspan="3" style="background:#FDECEA;">포물선 천장 4신호</th></tr>'
      '<tr><th style="width:16%">신호</th><th style="width:7%">상태</th><th style="width:14%">실측값</th>'
      '<th style="width:16%">신호</th><th style="width:7%">상태</th><th style="width:14%">실측값</th></tr></thead><tbody>')
    for i in range(6):
        n1, o1, v1 = b6[i]
        if i < 4:
            n2, o2, v2 = p4[i]
            c2 = (f'<td class="tl">{n2}</td><td class="tc">{"<span class=on>ON</span>" if o2 else "<span class=off>off</span>"}</td>'
                  f'<td class="tc">{v2}</td>')
        else:
            c2 = '<td colspan="3" style="background:#FAFBFC;"></td>'
        A(f'<tr><td class="tl">{n1}</td><td class="tc">{"<span class=on>ON</span>" if o1 else "<span class=off>off</span>"}</td>'
          f'<td class="tc">{v1}</td>{c2}</tr>')
    vd = "정상" if npar<=1 else ("과열 경계" if npar==2 else "천장 임박")
    vc = "vg" if npar<=1 else ("vy" if npar==2 else "vr")
    ma60_off = any(n=="60일선 이탈" and o for n,o,_ in b6)
    A(f'''</tbody></table><div class="box box-r" style="margin-top:3px;"><b>▶ 판정 (무포지션 관점)</b> —
    기본 6신호 <b>{nb6}개</b> ON · 포물선 <b class="{vc}">{npar}개</b> ON → <b class="{vc}">{vd}</b>.
    {'<span class="hl">포물선 2개↑ 점등 시 진입 보류</span> — 현재 미충족이므로 진입 자체를 막지는 않는다. 다만 ' +
      ('<b class="warn">60일선 이탈이 켜져 중기 추세가 깨진 상태</b>다.' if ma60_off else '<b>60일선은 지키고 있다</b> — 중기 추세는 살아있다.')
      if npar<2 else '<span class="hl warn">포물선 2개 이상 점등 — 신규 진입 보류.</span>'}</div></div>''')

    ons = [k for k, v in x["on"].items() if v]
    KEY_OFF = ["전고점임박","전고점돌파","구름대돌파","삼역호전","골든크로스","MACD호전","RSI반등","밴드타기"]
    offs = [k for k, v in x["on"].items() if not v and k in KEY_OFF]
    NEAR = {"RSI반등","MACD호전","전환기준선호전","하단밴드반등","구름대돌파","골든크로스"}
    _bd = band_of(x["score"], SCORE_BANDS)
    _bc = "vg" if _bd[0] in ("강", "양") else ("vy" if _bd[0] == "중립" else "vr")
    A(f'''<div class="blk"><span class="chip c-amber">⑦ 통과 신호 (켜짐 + 꺼짐)</span><div class="box box-a" style="font-size:9.7px;">
    <b>합산 점수 {x["score"]:.1f}점 / 100점 만점 · 켜진 신호 {x["nsig"]}개</b>
    <b class="{_bc}">({_bd[0]}) {_bd[1]}</b>{'<b class="vg"> · 고확신(6개↑)</b>' if conf else ''}<br>
    <div style="margin:3px 0;">{dual_html(x)}</div>
    <b style="color:#1E8449;">▶ 켜진 신호</b> — ''')
    A(" · ".join(f'{sig("g")}<b>{k}({WEIGHTS[k]:.1f})</b>{" <span class=warn>(참고·점수 미반영)</span>" if k in ZERO_SIGS else ""} <span style="font-size:8.8px;color:#5A6570;">{x["det"][k]}</span>' for k in ons) or "없음")
    A('<br><b style="color:#C0392B;">▶ 꺼진 핵심 신호 (언제 켜지나 / 왜 안 켜졌나)</b><br>')
    for k in offs:
        _zm = ' <span class="warn">(참고·점수 미반영)</span>' if k in ZERO_SIGS else ''
        A(f'&nbsp;&nbsp;{sig("y") if k in NEAR else sig("x")} <b>{k}({WEIGHTS[k]:.1f})</b>{_zm} — {W["off_why"].get(k, x["det"][k])}<br>')
    _ns = next_signals(x["on"], 2)
    _nxt = x["score"] + sum(WEIGHTS[k] for k in _ns)
    _ns_txt = " · ".join(f'<b>{k}</b>(실측 가중치 {WEIGHTS[k]:.1f}점 · {x["det"].get(k,"")})' for k in _ns) or "없음(핵심 신호 대부분 점등)"
    A(f'''<div style="margin-top:4px;padding:4px 6px;background:#fff;border:1px dashed #E08A00;border-radius:3px;">
    <b>▶ 가장 먼저 켜질 신호 (실측 가중치 순)</b> — {_ns_txt}. 이들이 켜지면
    <span class="hl">점수가 {x["score"]:.1f} → {_nxt:.1f}점으로 오른다</span>.
    <span style="font-size:8.6px;color:#6B7680;">(꺼진 신호 중 <b>실측 가중치</b>가 큰 순으로 자동 선택 — 실측 1.2점짜리 구름대돌파를 '트리거 근접'으로 오인하던 v46 버그를 v47에서 교정.)</span></div></div></div>''')

    ax = axis6(x)
    A('<div class="blk keep"><span class="chip c-purple">⑧ 차트 해석 6축 + 결론</span><table style="border-spacing:0;"><tr>')
    for an, av, ac, ad in ax:
        A(f'<td class="ax"><div class="an">{an}</div><div class="av">{sig(ac)} <span class="v{ac}">{av}</span></div><div class="ad">{ad}</div></td>')
    ngr = sum(1 for _,_,c,_ in ax if c=="g"); nrd = sum(1 for _,_,c,_ in ax if c=="r")
    A(f'''</tr></table><div class="concl">▶ <b>결론</b> — 6축 초록 {ngr} / 빨강 {nrd}.
    <b>진입 {money(cur,q1["entry"])}</b>(눌림·권장) · <b>손절 {money(cur,q1["stop"])}</b> ·
    <b>목표 {money(cur,q1["t_tech"])}</b>(기술) / {money(cur,q1["t_cons"])}(컨센) · <b>R:R {q1["rr"]:.2f}</b>
    → <b style="background:{bcol};color:#fff;padding:1px 8px;border-radius:9px;">{W["badge"]}</b>. {W["concl"]}</div></div>''')

    A(f'''<div class="blk"><span class="chip c-gray">⑨ 리스크</span><div class="box">{W["risk"]}<br>
    <b>회피 조건</b> — 탑다운이 <b>회피 모드</b>로 전환(빨강 4↑ / L2 빨강 2↑ / <b>BTC {C.BTC_ALERT:,}$ 이탈</b>) 또는
    §전량청산급 환경(지수 연속 급락 + VIX 30↑ + 섹터 동반 붕괴) 시 <b class="warn">진입 계획 전면 철회</b>.</div></div>''')
    _mh, _RULES[nm] = BP.hmatrix_html(nm, x, held(nm), STK.get(nm), BS0, W["badge"], D["asof"])
    A(_mh)
    A('</div></div>')

A('<div class="corner pgnew">포지션 · 현금 대시보드</div>')
WN = [n for n, _, _, _ in TRACKL if W_of(n) and n in PLAN]
if HELD:
    A('<div class="sub2">★ 보유 포지션 합산 (실계산 — 계약 9 / 절대원칙 1)</div>')
    A('<table class="pb-avoid keep"><thead><tr><th>종목</th><th>평단</th><th>수량</th><th>매입금액</th>'
      '<th>현재가</th><th>평가금액</th><th>평가손익</th><th>수익률</th><th>손절선</th><th>손절 시 손실</th></tr></thead><tbody>')
    for n in HELD:
        P, S, cur = pnl(n), stop_of(n), cur_of(n)
        A(f'<tr><td class="tl"><b>{n}</b></td><td class="tr">{money(cur,P["avg"])}</td>'
          f'<td class="tc">{P["qty"]}주</td><td class="tr">{money(cur,P["cost"])}</td>'
          f'<td class="tr"><b>{money(cur,X(n)["close"])}</b><br><span style="font-size:8.4px;">{pct(X(n)["chg"])}</span></td>'
          f'<td class="tr">{money(cur,P["val"])}</td><td class="tr">{m_amt(cur,P["amt"])}</td>'
          f'<td class="tc"><b class="{"vg" if P["rate"]>0 else "vr"}">{P["rate"]:+.2f}%</b></td>'
          f'<td class="tr"><b class="warn">{money(cur,S["stop"])}</b></td>'
          f'<td class="tr"><b class="warn">{m_neg(cur,S["risk"])}</b></td></tr>')
    TR_KRW = sum(stop_of(n)["risk"] for n in HELD_KRW)
    TR_USD = sum(stop_of(n)["risk"] for n in HELD_USD)
    if HELD_KRW:
        A(f'<tr style="background:#E9F0FB;"><td class="tl"><b>국장 소계(₩)</b></td><td colspan="2" class="tc">—</td>'
          f'<td class="tr"><b>{money("₩",KRW_COST)}</b></td><td class="tc">—</td><td class="tr"><b>{money("₩",KRW_VAL)}</b></td>'
          f'<td class="tr">{m_amt("₩",KRW_AMT)}</td>'
          f'<td class="tc"><b class="{"vg" if KRW_AMT>0 else "vr"}">{KRW_RATE:+.2f}%</b></td>'
          f'<td class="tc">—</td><td class="tr"><b class="warn">{m_neg("₩",TR_KRW)}</b></td></tr>')
    if HELD_USD:
        A(f'<tr style="background:#EAF4EE;"><td class="tl"><b>미장 소계($)</b></td><td colspan="2" class="tc">—</td>'
          f'<td class="tr"><b>{money("$",USD_COST)}</b></td><td class="tc">—</td><td class="tr"><b>{money("$",USD_VAL)}</b></td>'
          f'<td class="tr">{m_amt("$",USD_AMT)}</td>'
          f'<td class="tc"><b class="{"vg" if USD_AMT>0 else "vr"}">{USD_RATE:+.2f}%</b></td>'
          f'<td class="tc">—</td><td class="tr"><b class="warn">{m_neg("$",TR_USD)}</b></td></tr>')
    A('</tbody></table>')
    TR_USD_KRW = TR_USD * FX
    TR_TOTAL = TR_KRW + TR_USD_KRW
    over = (TR_TOTAL / C.ACCOUNT_TOTAL * 100) if C.ACCOUNT_TOTAL else 0.0
    A(f'<div class="box box-b pb-avoid"><b>▶ 리스크 노출 실측 (통합 시드 {C.ACCOUNT_TOTAL//100000000}억 · <span class="hl">2%룰 미적용</span>)</b> — '
      f'국장 <b>{m_neg("₩",TR_KRW)}</b> + 미장 <b>{m_neg("$",TR_USD)}</b>'
      f'(원화 환산 {m_neg("₩",TR_USD_KRW)} · 원/달러 {FX:,.2f}) = <b>총 {m_neg("₩",TR_TOTAL)}</b> = 통합 시드의 <b>{over:.1f}%</b>.<br>'
      f'<span style="font-size:9.2px;">이 숫자는 <b>"규격 손절선까지 전부 밀렸을 때의 최대 손실"</b>이며 <b class="warn">위반·초과 판정이 아니다</b>. '
      f'손절폭이 넓은 이유는 ATR(변동성)이 크기 때문이고, 넓은 손절폭은 <b>휩쏘에 안 털리는 대가</b>다. '
      f'축소 여부는 룰이 아니라 <b>본인이 감당 가능한 금액인가</b>로 판단한다.</span><br>'
      f'<span style="font-size:8.6px;color:#6B7680;">※ P&amp;L·손절선은 각 통화(원/달러) 표기, 노출 합산만 원화 환산.</span><br>'
      f'{R["dashboard"].get("risk_note","")}</div>')
    A(f'<div class="sub2">★ 핵심 종목 비교표 — {len(WN)}종 (보유 {len([n for n in WN if held(n)])} + 관찰 {len([n for n in WN if not held(n)])} · 카드 {len(C.WATCH)}종 + 추적 전용 {len(WN)-len(C.WATCH)}종)</div>')
A('<table class="pb-avoid"><thead><tr><th style="width:13%">구분</th>' +
  "".join(f'<th>{n}</th>' for n in WN) + '<th style="width:22%">비고</th></tr></thead><tbody>')
DB = R["dashboard"]
A('<tr><td class="tl"><b>ⓐ 현재가 · 등락</b></td>' + "".join(
  f'<td class="tc"><b>{money(cur_of(n), X(n)["close"])}</b><br>{pct(X(n)["chg"])}</td>' for n in WN) +
  f'<td class="tl">{DB["note_a"]}</td></tr>')
A('<tr><td class="tl"><b>ⓑ 진입 후보가</b><br><span style="font-size:8.6px;">(눌림 기준)</span></td>' + "".join(
  f'<td class="tc"><b>{money(cur_of(n), PLAN[n]["눌림 대기(권장)"]["entry"])}</b><br>'
  f'<span style="font-size:8.6px;">{pct(PLAN[n]["눌림 대기(권장)"]["e_pct"],1)}</span></td>' for n in WN) +
  f'<td class="tl">{DB["note_b"]}</td></tr>')
A('<tr><td class="tl"><b>ⓒ 손절 후보가</b></td>' + "".join(
  f'<td class="tc"><b class="warn">{money(cur_of(n), PLAN[n]["눌림 대기(권장)"]["stop"])}</b><br>'
  f'<span style="font-size:8.6px;">{pct(PLAN[n]["눌림 대기(권장)"]["s_pct"],1)}</span></td>' for n in WN) +
  '<td class="tl">★v42: 동적 배수 vs 상한(캡 15%) 중 <b>좁은 쪽</b> 채택 · 실제 청산은 3단 분할</td></tr>')
A('<tr><td class="tl"><b>ⓓ 목표가</b><br><span style="font-size:8.6px;">(컨센 / 기술)</span></td>' + "".join(
  f'<td class="tc">{money(cur_of(n), W_of(n)["t_cons"])}<br>'
  f'<span style="font-size:8.6px;">기술 {money(cur_of(n), W_of(n)["t_tech"])}</span></td>' for n in WN) +
  f'<td class="tl">{DB["note_d"]}</td></tr>')
A('<tr><td class="tl"><b>ⓔ 기술 위치</b><br><span style="font-size:8.6px;">(20일선·구름)</span></td>' + "".join(
  f'<td class="tc">20일선 <b class="{"vg" if X(n)["vs_ma20"]>0 else "vr"}">{X(n)["vs_ma20"]:+.1f}%</b><br>'
  f'<span style="font-size:8.6px;">{"구름 위" if X(n)["close"]>X(n)["cloud_top"] else ("구름 안" if X(n)["close"]>X(n)["cloud_bot"] else "구름 아래")} · '
  f'{"양운" if X(n)["bull_cloud"] else "음운"}</span></td>' for n in WN) +
  f'<td class="tl">{DB["note_e"]}</td></tr>')
A('<tr><td class="tl"><b>ⓕ 진입 판단</b></td>' + "".join(
  f'<td class="tc"><b style="background:{BADGE_COL.get(W_of(n)["badge"],"#E08A00")};color:#fff;padding:1.5px 6px;'
  f'border-radius:9px;font-size:9px;">{W_of(n)["badge"]}</b>{"<br><span style=font-size:7.6px;color:#8A94A0;>(규칙 판정·카드 없음)</span>" if W_of(n).get("auto") else ""}<br>'
  f'<span style="font-size:8.5px;">{DB["reason"][n]}</span></td>' for n in WN) +
  f'<td class="tl">{DB["note_f"]}</td></tr></tbody></table>')
A(f'''<table class="g2 pb-avoid"><tr>
<td style="border-left-color:#245DA3;background:#F0F5FF;"><div class="t" style="color:#245DA3;">① 현금 상태</div>{DB["cash"]}</td>
<td style="border-left-color:#C0392B;background:#FDF2F1;"><div class="t" style="color:#C0392B;">⚠ ② 쏠림 재발 방지</div>{DB["concentration"]}</td>
</tr></table>
<div class="box-navy pb-avoid stick" style="border-left-color:#FFE14D;">
<div style="font-size:12.5px;font-weight:bold;margin-bottom:4px;">💡 ③ 오늘의 재진입 지침</div>
<div style="line-height:1.65;">{DB["guide"]}</div></div>''')

# ★v60: 경제 캘린더(현금 대시보드 직후)
A(f'<div class="corner pgnew">경제 캘린더 — {R["calendar_range"]}</div>')
A(f'<table><caption class="corner-cap">(B) 경제 캘린더 — {R["calendar_range"]}</caption><thead><tr>'
  '<th style="width:11%">확정 일시(한국시간)</th><th style="width:22%">이벤트</th><th style="width:8%">성격</th>'
  '<th style="width:34%">모드1 (중기 스윙) 대응</th><th>모드2 (단타) 대응</th></tr></thead><tbody>')
for _e in R["calendar"]:
    A(f'<tr><td class="tc">{_e["when"]}</td><td class="tl">{_e["what"]}</td><td class="tc">{_e["type"]}</td>'
      f'<td class="tl">{_e["m1"]}</td><td class="tl">{_e["m2"]}</td></tr>')
A(f'</tbody></table><div class="cap stick">※ 확정 박제 — {R["calendar_pin"]}</div>')
# ★v67 이벤트 예상 변동폭 표 폐지(사용자 요청 2026-10-09)

# ★v60: 이벤트 스트레스 테스트(경제 캘린더 직후)
def _bucket_of(n):
    _bk = getattr(C, "STRESS_BUCKET", {})       # ★v67 자산군은 config.STRESS_BUCKET이 정본
    if n in _bk: return _bk[n]
    if n in ("삼성전자", "SK하이닉스"): return "반도체"
    if n in ("현대해상",): return "보험/방어"
    if n in ("구글 Class C",): return "성장주"
    return "시장"
_ST = R.get("stress", {}) or {}
_scn_src = _ST.get("scenarios") or getattr(C, "STRESS_SCENARIOS", [])
A('<div class="corner pgnew">이벤트 스트레스 테스트 — 이벤트별 포트 손익(실측 포지션 기준)</div>')
A(f'<div class="box box-a pb-avoid" style="font-size:9.6px;">▶ <b>보는 법</b> — 각 시나리오의 «자산군 충격»을 보유 포지션에 적용해 포트 손익을 원화로 실측한다. '
  f'<b class="warn">현금 비중이 크면 총자산 충격은 그만큼 줄어든다</b>(투자분만 노출). {_ST.get("read","")}</div>')
A('<table class="pb-avoid"><thead><tr><th style="width:22%">시나리오</th><th style="width:30%">자산군 충격 가정</th>'
  '<th style="width:16%">포트 손익(원)</th><th style="width:12%">총자산 대비</th><th>해석</th></tr></thead><tbody>')
for _sc in _scn_src:
    _tot = 0.0
    for _n in HELD:
        _b = _bucket_of(_n)
        _s = _sc.get("shocks", {}).get(_b, _sc.get("shocks", {}).get("시장", 0)) / 100.0
        _vk = pnl(_n)["val"] * (FX if cur_of(_n) == "$" else 1.0)
        if cur_of(_n) == "$":
            _tot += _vk * ((1 + _s) * (1 + _sc.get("fx", 0) / 100.0) - 1)
        else:
            _tot += _vk * _s
    _pt = _tot / C.ACCOUNT_TOTAL * 100
    _col = "vr" if _tot < 0 else "vg"
    A(f'<tr><td class="tl"><b>{_sc["name"]}</b></td><td class="tl" style="font-size:9px;">{_sc.get("note","")}</td>'
      f'<td class="tr"><b class="{_col}">{_tot:+,.0f}원</b></td><td class="tc"><b class="{_col}">{_pt:+.2f}%</b></td>'
      f'<td class="tl" style="font-size:9px;">{_sc.get("read","")}</td></tr>')
A('</tbody></table>')

# ★v60: 헤지 유효성(스트레스 직후)
HG = D.get("hedge", {})
A('<div class="corner pgnew">헤지 유효성 — 반도체 대비 상관·시장 베타</div>')
if HG.get("ok"):
    A('<div class="box box-a pb-avoid" style="font-size:9.6px;">▶ <b>보는 법</b> — 방어 자산(비반도체)이 반도체와 '
      '<b>상관이 낮을수록(0~음수) 헤지가 잘 작동</b>한다. <b class="warn">위기에 상관이 +로 붙으면 헤지 붕괴</b> — '
      '60일 대비 20일 상관이 올라오면 «헤지 약화» 신호다. 베타는 코스피 대비 민감도(낮을수록 방어적).</div>')
    A('<table class="pb-avoid"><thead><tr><th style="width:16%">헤지 자산</th><th>60일 상관(vs 반도체)</th>'
      '<th>20일 상관(최근)</th><th>추세</th><th>시장 베타(β)</th><th>판정</th></tr></thead><tbody>')
    for _h in HG.get("hedges", []):
        _it = HG["items"].get(_h, {})
        _c60, _c20, _bta = _it.get("corr60"), _it.get("corr20"), _it.get("beta")
        _trend = "—"; _verd = "—"; _vc = "vy"
        if _c60 is not None and _c20 is not None:
            if _c20 > _c60 + 0.15: _trend, _verd, _vc = "▲ 상승(주의)", "헤지 약화 조짐", "vy"
            elif _c20 < _c60 - 0.15: _trend, _verd, _vc = "▼ 하락", "헤지 강화", "vg"
            else: _trend = "→ 유지"
            if _verd == "—":
                _verd, _vc = ("유효(저상관)", "vg") if _c60 < 0.3 else (("보통", "vy") if _c60 < 0.6 else ("약함(동조)", "vr"))
        _fc = lambda x: (f'{x:+.2f}' if isinstance(x, (int, float)) else "—")
        A(f'<tr><td class="tl"><b>{_h}</b></td><td class="tc">{_fc(_c60)}</td><td class="tc">{_fc(_c20)}</td>'
          f'<td class="tc">{_trend}</td><td class="tc">{_fc(_bta)}</td><td class="tc"><b class="{_vc}">{_verd}</b></td></tr>')
    A('</tbody></table>')
    if HG.get("vs_index"):
        A('<div class="box box-a" style="font-size:9.2px;">※ ★v62 — 반도체 보유가 없어(국장 전량 매도) «보유 종목 vs 필라델피아 반도체지수(SOX)»로 측정한다. '
          '상관이 낮을수록 반도체 급락이 계좌에 번지지 않는다는 뜻이다.</div>')
    A(f'<div class="box box-b" style="font-size:9.6px;">➡ <b>그래서</b> — {R.get("hedge",{}).get("read","")}</div>')
else:
    A(f'<div class="box box-b">헤지 유효성 산출 불가 — {HG.get("why","데이터 부족")}(§8).</div>')


SCN = getattr(C, "SCREEN_N", 5)
CORE = {w[0] for w in C.WATCH}
def cloudpos(x):
    if x["close"] > x["cloud_top"]: return '<b class="vg">위</b>'
    if x["close"] < x["cloud_bot"]: return '<b class="vr">아래</b>'
    return '<b class="vy">안</b>'
def buy_strength(x):
    hot = x["rsi_w"] >= 75 or x["close"] > x["bb_up"]
    up20 = x["vs_ma20"] > 0; s = x["nsig"]
    if hot:                       return ("과열 주의", "#C0392B", "추격 자제")
    if s >= 6 and up20:           return ("적극 매수", "#1E8449", "다신호+20일선 위")
    if s >= 5 or (s >= 4 and up20): return ("매수", "#2E9E5B", "신호 우위")
    if s >= 3:                    return ("관심", "#E08A00", "일부 점등")
    if s >= 2:                    return ("중립", "#8A939C", "관망")
    return ("회피", "#245DA3", "신호 부족")
def next_trigger(x):
    ns = next_signals(x["on"], 1)
    if not ns: return "—"
    k = ns[0]
    return f'{k} <span style="font-size:8px;color:#6B7680;">(실측 {WEIGHTS[k]:.1f}점 · {x["det"].get(k,"")})</span>'
REG = D.get("regime") or {}

A('<div class="corner pgnew">⑤ 종목 선정 — 국장 신호 순위 · 미장 모멘텀 순위 → 차트 판독(★v71)</div>')
if REG:
    _rc = {"위험선호(Risk-On)": "#1E8449", "중립": "#E08A00"}.get(REG.get("state"), "#C0392B")
    A(f'<div class="box box-b pb-avoid" style="font-size:10px;border-left-color:{_rc};">'
      f'🌐 <b>시장 레짐</b> — <b style="background:{_rc};color:#fff;padding:2px 9px;border-radius:10px;">{REG.get("state")}</b>'
      f' · <b>권장 포지션 상한 {REG.get("size_pct")}%</b><br>'
      f'<span style="font-size:9px;color:#5A6570;">{REG.get("note")}</span><br>'
      f'<span class="hl">좋은 차트도 나쁜 시장에서는 깨진다. 아래 차트 판독 결과와 무관하게 <b>전 종목 진입 수량에 이 상한을 곱한다</b>.</span></div>')

import chart_pick as _CPM
try:
    _BTS = json.load(open("backtest/summary.json", encoding="utf-8"))
except Exception:
    _BTS = {}
_KP = getattr(C, "KR_POOL", {"vol20": 200_000, "price": 1000, "amt20": 10e8})
A('<div class="box box-b pb-avoid" style="font-size:9.3px;">🎯 <b>★v71 강화 카드 선정 — 백테스트로 채택한 규칙(국장·미장 분리)</b><br>'
  f'<b>① 후보 풀</b> 국장 = 코스피+코스닥 전 종목 중 20일 평균 거래량 {_KP["vol20"]:,.0f}주·주가 {_KP["price"]:,.0f}원·20일 평균 거래대금 {_KP["amt20"]/1e8:,.0f}억 이상(관리·투자주의환기 제외) · '
  f'미장 = 20일 거래대금 상위 {getattr(C, "UNIVERSE_N_US_POOL", 300)} — 둘 다 보유 종목만 자동 제외 → '
  '<b>② 필터</b> 공통 종가&gt;200일선 · 50일선&gt;200일선 / <b>국장 추세 확인</b> 20일선 상승 · 종가≥20일선 → '
  '<b>③ 순위</b> 국장 = <b>5신호</b>(52주 신고가·전고점 접근/돌파 · 20일/20주선 구름 돌파 또는 구름 안(이평 상승) · 20×60선 골든크로스/임박 · 캔들 구름 돌파/임박 · 일봉 MACD 골든크로스) '
  f'{_CPM.SIG_MIN}개 이상, 개수 많은 순(동점 합성 모멘텀) · 미장 = 합성 모멘텀(12-1개월·6-1개월 수익·6개월 기울기 백분위 평균 — 20일선 아래 «눌림»도 선정) → 상위 ' + str(_CPM.WATCH_K) + '종 = 관찰 목록 → '
  f'<b>④ 기본 선정</b> 지난 회차 선정 중 10위 안이면 유지 + 순위대로 시장별 {_CPM.PICK_N}종 → <b>⑤ 차트 판독</b> 주봉→일봉으로 «명백히 망가진» 경우만 교체. '
  '<b>진입</b> 다음 거래일 · <b>보유 관리</b> ' + str(getattr(C, "REBAL_WEEKS", 2)) + f'주마다 점검일에 순위 10위 밖 또는 필터 이탈 시 교체 · 사이에는 비상 손절(국장 −{_CPM.em("kr")*100:.0f}% · 미장 −{_CPM.em("us")*100:.0f}%)만 · 볼린저·주봉 MACD·패턴은 판독 근거(점수 미반영).<br>'
  '<b>왜 이 규칙인가(백테스트 ' + str(_BTS.get("period", "2017-11~2026-11")) + ', 그 시점 기준 풀)</b> — '
  + str(_BTS.get("evidence", "")) +
  ' <span class="hl">과거 성적이며 미래 수익을 보장하지 않는다. 상장폐지 종목이 빠져(생존 편향) 수치가 부풀었을 수 있고, 국장은 보유 종목 수에 따라 결과 편차가 크다.</span></div>')
_CPP = (D.get("chartpick") or {}).get("picks", {})
_REJ = {r.get("name"): r.get("why") for r in (D.get("chartpick") or {}).get("rejected", [])}
# ★v66 운용 일정 — 점검일에만 교체 · 사이에는 비상 손절만 · 국·미 50:50
_sch = []
for _mk, _lab in (("kr", "국장"), ("us", "미장")):
    _cs = (D.get("chartscan") or {}).get(_mk) or {}
    _cur = "₩" if _mk == "kr" else "$"
    _hold = " · ".join(f'{p["name"]} 진입 {money(_cur, p["entry"])}({p.get("entry_date") or "—"}) → {pct((X(p["name"])["close"] / p["entry"] - 1) * 100, 1)}'
                       for p in (_cs.get("held") or []) if p.get("entry") and p["name"] in {**kr, **us}) or "기록 없음(이번 회차부터 장부 시작)"
    _st = (" · <b class=\"vr\">비상 손절</b> " + ", ".join(x["name"] for x in _cs.get("stopped", []))) if _cs.get("stopped") else ""
    _rg = _cs.get("regime") or {}
    _st = (f' · 가동 조건(현재) {_rg.get("index","지수")} {_rg.get("close",0):,.2f} vs {_rg.get("ma_days",200)}일선 {_rg.get("ma",0):,.2f}({_rg.get("gap",0):+.1f}%) → 적용 중 판정'
           + ("(직전 점검일 판정 유지)" if _cs.get("mode") == "유지" else "(이번 점검일 판정)") + ' '
           + ('<b class="vg">전략 가동</b>' if _cs.get("on", True) else '<b class="vr">전략 정지 — 매수 보류·보유분 매도(현금)</b>')) + _st
    _sch.append(f'<b>{_lab}</b> — 이번 회차 <b>{_cs.get("mode", "—")}</b> · 마지막 점검일 {_cs.get("rebal_date") or "—"} · '
                f'<b>다음 점검일 {_cs.get("next_rebal") or "—"}</b>{_st}<br><span style="font-size:8.4px;color:#5A6570;">지난 장부: {_hold}</span>')
A('<div class="box box-a pb-avoid" style="font-size:9.3px;">🗓 <b>★v71 운용 일정 — ' + str(getattr(C, "REBAL_WEEKS", 2)) + '주마다 점검</b> · '
  '<b>가동 조건: 점검일에 지수(코스피·S&P500)가 ' + str(getattr(C, "REGIME_MA", 200)) + '일선 위일 때만 그 시장 전략 가동</b>(아래면 현금 — 10년 백테스트에서 최대 낙폭을 절반으로 줄였다) · '
  f'점검일에만 교체(보유 종목이 10위 안·필터 통과면 유지, 빈자리는 순위대로) · 점검일 사이에는 <b>비상 손절(국장 진입가 −{_CPM.em("kr")*100:.0f}% · 미장 −{_CPM.em("us")*100:.0f}%)</b>만 반영 · '
  f'<b>자금 배분: 국장 {_CPM.PICK_N}종·미장 {_CPM.PICK_N}종에 같은 금액(50:50), 종목당 같은 비중</b> — 백테스트에서 두 시장을 섞으면 낙폭이 줄었다.<br>'
  + "<br>".join(_sch) + '</div>')
def _sgl(lst, k=3):
    return " · ".join(f'{"<b class=vr>" if g["pts"] < 0 else ""}{g["label"]}{"</b>" if g["pts"] < 0 else ""}' for g in lst[:k]) or "—"
for _mk, _pool, _title in [("kr", kr, "코스피 관찰 목록"), ("us", us, "미국 관찰 목록")]:
    _cs = (D.get("chartscan") or {}).get(_mk) or {}
    _rows = _cs.get("cand", [])
    A(f'<div class="sub2">{_title} — 스캔 {_cs.get("n_scanned","—")}종 → 차트 망가짐 필터 통과 {_cs.get("n_pass","—")}종 → 합성 모멘텀 순위</div>'
      '<table class="pb-avoid"><thead><tr><th style="width:4%">순위</th><th style="width:12%">종목</th>'
      '<th style="width:12%">합성 모멘텀<br>(12-1M · 6-1M)</th><th style="width:22%">주봉 신호(맥락)</th><th style="width:22%">일봉 신호(맥락)</th>'
      '<th>선정 결과</th></tr></thead><tbody>')
    for r in _rows:
        if r["name"] in _CPP:
            _q = _CPP[r["name"]]
            _res = (f'<b class="vg">✅ 선정</b>{"(보유 유지)" if r.get("kept") else ""} — {_q["pattern"]}'
                    + (f'<br><b class="warn">판독 교체</b>: {_q["override"]}' if _q.get("override") else ""))
        elif r.get("default"):
            _res = f'<b class="vr">판독에서 교체</b> — {_REJ.get(r["name"]) or "차트 망가짐 판단"}'
        else:
            _res = f'<span style="color:#6B7680;">관찰 — {_REJ.get(r["name"]) or "순위(기본 선정 밖)"}</span>'
        A(f'<tr><td class="tc"><b>{r.get("rank") or "밖"}</b></td><td class="tl"><b>{r["name"]}</b><br><span style="font-size:7.8px;color:#8A94A0;">{r["ticker"]}</span></td>'
          f'<td class="tc"><b style="font-size:11.5px;">{r["score"]:g}</b><br><span style="font-size:7.8px;color:#6B7680;">{r["mom12_1"]*100:+.0f}% · {r["mom6_1"]*100:+.0f}%</span></td>'
          f'<td class="tl" style="font-size:8.1px;">{_sgl(r["sig_w"])}</td><td class="tl" style="font-size:8.1px;">{_sgl(r["sig_d"])}</td>'
          f'<td class="tl" style="font-size:8.2px;">{_res}</td></tr>')
    if not _rows:
        A('<tr><td colspan="6" class="tc">필터를 통과한 종목 없음</td></tr>')
    A('</tbody></table>')
    if _cs.get("week"):
        A('<div class="cap">⛔ 모멘텀은 높지만 <b>차트 망가짐 필터에서 탈락</b> — ' +
          " · ".join(f'{w["name"]}({"/".join(w["fail"])})' for w in _cs["week"][:7]) + '</div>')

A(f'<div class="box box-a pb-avoid"><b>▶ 해석</b><br>{R["screen_read"]}</div>')

def _book_line(nm):
    """★v66 장부 상태 한 줄 — 진입가·수익·비상 손절선·다음 점검일."""
    mk = "kr" if nm in kr else "us"; cs = (D.get("chartscan") or {}).get(mk) or {}
    if not cs.get("on", True):
        rg = cs.get("regime") or {}
        return (f'<br><b class="vr">장부 — 전략 정지</b>({rg.get("index","지수")} 지수 {rg.get("ma_days",200)}일선 아래 판정) · 매수 보류(관찰만) · '
                f'다음 점검일 {cs.get("next_rebal") or "—"}에 가동 조건 재확인 · 비상 손절 기준 없음')
    p = next((h for h in (cs.get("held") or []) if h["name"] == nm), None); cur = cur_of(nm)
    if p and p.get("entry"):
        return (f'<br><b>장부</b> — 진입 {money(cur, p["entry"])}({p.get("entry_date") or "—"}) · 현재 {pct((X(nm)["close"] / p["entry"] - 1) * 100, 1)} · '
                f'비상 손절 {money(cur, p["entry"] * (1 - _CPM.em(mk)))} · 다음 점검일 {cs.get("next_rebal") or "—"}')
    return (f'<br><b>장부</b> — 신규 편입(기준일 종가 {money(cur, X(nm)["close"])}) · 비상 손절 {money(cur, X(nm)["close"] * (1 - _CPM.em(mk)))} · '
            f'다음 점검일 {cs.get("next_rebal") or "—"}')

def _pick_block(nm):
    """★v71 판독 블록 — 선정 근거(필터·모멘텀 순위) + 주봉 판단 → 일봉 진입 + 보유 관리·무효화."""
    x = X(nm); ch = x.get("chart") or {}
    _E = (R.get("enhance") or {}).get(nm, {})
    q = {**(CPK.get(nm) or {}), "why": _E.get("pick_why", "—"), "trigger": _E.get("pick_trigger", "—"),
         "invalid": _E.get("pick_invalid", "—"), "weekly": _E.get("pick_weekly", "—"), "timing": _E.get("pick_timing", "—"),
         "override": _E.get("pick_override", "")}
    chk = " · ".join(f'{k}{"✓" if v else "✗"}' for k, v in (ch.get("chk") or {}).items())
    m12, m6 = ch.get("mom12_1"), ch.get("mom6_1")
    _mk = "kr" if nm in kr else "us"
    _s5 = ch.get("sig5") or {}
    _sigs = (" · ".join(f'{lab}{"✓" if _s5.get(k) else "✗"}' for k, lab in _CPM.SIG5)) if _s5 else ""
    _refs = ", ".join(k for k, v in (ch.get("ref") or {}).items() if v)
    return (f'<table style="margin-top:5px;"><caption class="corner-cap" style="font-size:10px;">★v71 차트 판독 — '
            f'<b style="font-size:13px;">{q.get("pattern","—")}</b> · {("신호 " + str(ch.get("nsig")) + "/5 · ") if _mk == "kr" else "합성 모멘텀 "}{ch.get("rank","—")}위</caption>'
            f'<thead><tr><th style="width:16%">항목</th><th>내용</th></tr></thead><tbody>'
            + (f'<tr><td class="tl"><b>5신호</b></td><td class="tl" style="font-size:8.6px;">{_sigs}' + (f'<br><span style="color:#5A6570;">참고(점수 미반영): {_refs}</span>' if _refs else '') + '</td></tr>' if _sigs else '')
            + f'<tr><td class="tl"><b>선정 근거</b></td><td class="tl" style="font-size:8.6px;">필터 {chk} · 합성 모멘텀 {ch.get("score","—")}'
            f'({ch.get("rank") or "순위 밖"}위 · 12-1개월 {(m12 or 0)*100:+.0f}% · 6-1개월 {(m6 or 0)*100:+.0f}%)'
            + (" · <b>지난 회차에서 유지</b>" if ch.get("kept") else "") + (f' · <b class="warn">판독 교체: {q["override"]}</b>' if q["override"] else "") + '</td></tr>'
            f'<tr><td class="tl"><b>① 주봉 판단</b></td><td class="tl" style="font-size:8.8px;">{q["weekly"]}</td></tr>'
            f'<tr><td class="tl"><b>② 일봉 진입</b></td><td class="tl" style="font-size:8.8px;"><b>{q["timing"]}</b></td></tr>'
            f'<tr><td class="tl"><b>판독 근거</b></td><td class="tl" style="font-size:8.6px;">{q["why"]}</td></tr>'
            f'<tr><td class="tl"><b>진입·보유 관리</b></td><td class="tl" style="font-size:8.6px;">{q["trigger"]}{_book_line(nm)}</td></tr>'
            f'<tr><td class="tl"><b>무효화 조건</b></td><td class="tl" style="font-size:8.6px;"><b class="warn">{q["invalid"]}</b></td></tr>'
            f'</tbody></table>')

def enh_card(nm, first=False):
    x = X(nm); cur = cur_of(nm); p = PLAN_E[nm]
    _EM  = D.get("enhance_meta", {}).get("items", {}).get(nm, {})
    _PV  = D.get("enhance_meta", {}).get("port_vol")
    _DU  = x.get("dual") or {}
    _ld  = x.get("leader", "")
    _def = {"sector": f'{x.get("group","—")} — 후보 풀 자동 선정' + (f' · <b class="vg">{_ld}</b>' if _ld else ''),
            "diversify": (f'보유 포트와 <b>상관 {_EM.get("corr")}</b> · 개별 σ {_EM.get("vol")}% — '
                          f'10% 편입 시 포트 변동성 <b class="vg">{_PV}% → {_EM.get("port_after")}%'
                          f'({_EM.get("delta")}%p)</b>.' if _EM else "분산 효과 실측 실패(§8 참조)."),
            "diversify_short": (f'상관 {_EM.get("corr")} · 10% 편입 시 포트 σ {_EM.get("delta")}%p'
                                if _EM else "분산 후보."),
            "select": (f'<b>★v71 선정</b> — ' + (f'신호 <b class="vg">{(x.get("chart") or {}).get("nsig", "—")}/5</b> · ' if nm in kr else '') + f'합성 모멘텀 <b class="vg">{(x.get("chart") or {}).get("score", "—")}점</b> · '
                       f'주 신호 «{(x.get("chart") or {}).get("main", "—")}». 판독 근거는 아래 «차트 판독» 표.'),
            "news": f'기준일 종가 {money(cur, x["close"])} ({pct(x["chg"])}) · 20일선 {x["vs_ma20"]:+.1f}% · 60일선 {x["vs_ma60"]:+.1f}%.',
            "read": f'19신호 {x["score"]}점 · RSI {x["rsi"]:.1f} · %b {x["pb"]:.2f} — 실측 기준 판단.',
            "risk": f'ATR <b>{x["atr_pct"]:.2f}%</b> · 주봉RSI {x["rsi_w"]:.1f}.'}
    E = {**_def, **R["enhance"].get(nm, {})}
    ons = [k for k, v in x["on"].items() if v]
    conf = x["nsig"] >= 6; hot = x["rsi_w"] >= 75 or x["close"] > x["bb_up"]
    bd = ('<span class="pillw bad-hot">과열</span>' if hot else '') + ('<span class="pillw bad-hi">고확신</span>' if conf else '')
    img = f'charts/{ALL[nm].replace(".","_")}.png'
    wimg = f'charts/W_{ALL[nm].replace(".","_")}.png'
    _pg = '' if first else ' pgsec'
    A(f'''<div class="card{_pg}"><div class="chead en"><span class="nm">{nm}</span><span class="tk">{ALL[nm]}</span>
    <span class="rt"><span class="pillw">{money(cur,x["close"])}</span>
    <span class="pillw">{"▲" if x["chg"]>0 else "▼"} {abs(x["chg"]):.2f}%</span>
    <span class="pillw">19신호 {x["score"]:.1f}점 · {x["nsig"]}개</span>{bd}</span><div style="clear:both"></div></div><div class="cbody">
    <div class="blk"><span class="chip c-navy">① 한눈에</span><div class="box-navy" style="margin-top:2px;">
    <b>섹터·모멘텀</b> — {E["sector"]} · 20일선 대비 <b>{x["vs_ma20"]:+.1f}%</b> · 60일선 대비 <b>{x["vs_ma60"]:+.1f}%</b><br>
    <b>핵심 종목 대비 분산 효과</b> — {E["diversify"]}<br>
    <b>교체(선정) 사유</b> — {E["select"]}</div>
    <table style="margin-top:5px;"><thead><tr>
    <th style="width:16%">유니버스</th><th style="width:12%">모멘텀 순위</th><th style="width:22%">판독 패턴</th>
    <th style="width:10%">R:R(참고)</th><th style="width:12%">20일선 대비</th><th style="width:12%">거래대금</th><th>19신호(참고)</th></tr></thead><tbody><tr>
    <td class="tc">{("국장 후보 풀 " + str(((D.get("chartscan") or {}).get("kr") or {}).get("pool_n", "—")) + "종") if ALL[nm].endswith((".KS", ".KQ")) else ("미장 후보 풀 " + str(((D.get("chartscan") or {}).get("us") or {}).get("pool_n", "—")) + "종")}</td>
    <td class="tc"><b style="font-size:12px;">{(x.get("chart") or {}).get("rank", "—")}위</b><br><span style="font-size:7.8px;">합성 {(x.get("chart") or {}).get("score", "—")}</span></td>
    <td class="tc"><b>{(CPK.get(nm) or {}).get("pattern", "—")}</b></td>
    <td class="tc">{("%.2f" % (CPK.get(nm) or {}).get("rr")) if (CPK.get(nm) or {}).get("rr") else "—"}</td>
    <td class="tc">{x["vs_ma20"]:+.1f}%</td>
    <td class="tc">{(x.get("turnover") or 0)/1e8:,.0f}{"억" if ALL[nm].endswith((".KS", ".KQ")) else "억$"}</td>
    <td class="tc">{x["score"]}점</td></tr></tbody></table>
    {_pick_block(nm)}
    <div class="cap"><b>선정 경로</b> — 후보 풀 → <b>필터</b>(200일선·50&gt;200{" · 20일선 상승·종가≥20일선" if nm in kr else ""}) → <b>{"5신호 개수 순위" if nm in kr else "합성 모멘텀 순위"}</b> → 주봉·일봉 차트 판독으로 확인.
    컨센서스·수급·하드 필터는 선정에 쓰지 않는다. 편입 크기는 위 「분산 효과」의 상관·σ 변화와 시장 레짐 상한을 보고 정한다.</div></div>
    <table class="chartwrap"><tr><td><span class="chip c-purple">② 주봉 차트 (판독 1단계 — 추세·패턴·망가짐 확인)</span>
    <div class="ct">📈 {nm} 주봉 — 최근 2년 · 5·20·60주선 · 볼린저(20주) · 전환/기준선 · 구름 26주 투영 · 보라 점쇄선 = 감지 패턴선</div>
    <img src="{b64(wimg)}"><div class="cap">★v67 <b>필터 체크</b> — {" · ".join(k + (" ✓" if v else " ✗") for k, v in ((x.get("chart") or {}).get("chk") or {}).items()) or "—"}
    · 모멘텀 구성 12-1개월 {pct(100 * ((x.get("chart") or {}).get("mom12_1") or 0), 1)} · 6-1개월 {pct(100 * ((x.get("chart") or {}).get("mom6_1") or 0), 1)}</div></td></tr></table>
    <table class="chartwrap"><tr><td><span class="chip c-purple">②-2 일봉 차트 (판독 2단계 — 진입·지지선)</span>
    <div class="ct">📈 {nm} 일봉 — 6개월 + 구름 26봉 미래투영 · 이평 3중 · 볼린저 · 전환/기준선 · <b>MACD(12·26·9)</b></div>
    <img src="{b64(img)}"><div class="cap">공통 규격(6개월+26봉 투영·이평 3중·볼린저·일목·<b>MACD(12·26·9)</b>) · 우측 <b>레벨 보드</b>(저항 R·지지 S) · 
    <b style="color:#7D3C98;">보라 점쇄선 = 차트 점수가 감지한 패턴선</b>(넥라인·돌파선·박스 상단·20일선 등, 보드의 ★). 읽는 법은 핵심 종목 카드와 📘 해설 부록.</div></td></tr></table>
    <div class="blk keep"><span class="chip c-blue">③ 실행 디테일 표</span><table><thead><tr>
    <th style="width:18%">시나리오</th><th>진입가(현재가 대비)</th><th>손절(넓은 쪽)</th><th>목표</th><th style="width:10%">R:R</th></tr></thead><tbody>''')
    for sc, q in p.items():
        rc = "vg" if q["rr"]>=2 else ("vy" if q["rr"]>=1 else "vr")
        A(f'''<tr><td class="tc"><b>{sc}</b></td>
        <td class="tc"><b>{money(cur,q["entry"])}</b> <span style="font-size:8.8px;">({pct(q["e_pct"],1)})</span></td>
        <td class="tc"><b>{money(cur,q["stop"])}</b> <span style="font-size:8.8px;">({pct(q["s_pct"],1)})</span><br>
        <span style="font-size:8.4px;color:#6B7680;">{("판독 근거: " + q["basis"]) if q.get("basis") else ("고정 " + money(cur,q["s_fix"]) + " / 변동성 " + money(cur,q["s_vol"]))}</span></td>
        <td class="tc">{money(cur,q["t"])}</td><td class="tc"><b class="{rc}">{q["rr"]:.2f}</b></td></tr>''')
    A(f'''</tbody></table></div>
    <div class="blk"><span class="chip c-teal">④ 맥락</span><div class="box box-g">
    <b>뉴스</b> — {E["news"]}<br><b>해석</b> — {E["read"]}</div></div>''')
    KEY = ("전고점돌파","구름대돌파","삼역호전","골든크로스","MACD호전","밴드타기","RSI반등")
    offs = [k for k, v in x["on"].items() if not v and k in KEY]
    _ens = next_signals(x["on"], 2)
    _ens_txt = " · ".join(f'<b>{k}</b>(실측 가중치 {WEIGHTS[k]:.1f}점)' for k in _ens) or "없음"
    _chs = x.get("chart") or {}
    _sl = lambda lst: " · ".join(f'{sig("g" if g["pts"] > 0 else "r")}<b>{g["label"]}</b>({g["pts"]:+g})' for g in lst) or "없음"
    A(f'<div class="blk"><span class="chip c-amber">⑤ 감지 신호 (주봉 → 일봉)</span><div class="box box-a" style="font-size:9.4px;">'
      + (f'{dual_html(x)}<br>' if x.get("dual") else '')
      + f'<b style="color:#14315C;">▶ 주봉</b> — {_sl(_chs.get("sig_w", []))}<br>'
      + f'<b style="color:#14315C;">▶ 일봉</b> — {_sl(_chs.get("sig_d", []))}</div></div>')
    ax = axis6(x); q1 = list(p.values())[0]
    A('<div class="blk keep"><span class="chip c-purple">⑥ 6축 색판정 + 결론</span><table style="border-spacing:0;"><tr>')
    for an, av, ac, ad in ax:
        A(f'<td class="ax"><div class="an">{an}</div><div class="av">{sig(ac)} <span class="v{ac}">{av}</span></div><div class="ad">{ad}</div></td>')
    A(f'''</tr></table><div class="concl">▶ <b>결론</b> — <b>진입 {money(cur,q1["entry"])}</b> · <b>손절 {money(cur,q1["stop"])}</b> ·
    <b>목표 {money(cur,q1["t"])}</b> · <b>R:R {q1["rr"]:.2f}</b>. <b>분산 1줄</b> —
    <span style="color:#FFE14D;">{E["diversify_short"]}</span></div></div>
    <div class="blk"><span class="chip c-gray">⑦ 모니터링 · ⑧ 리스크</span><div class="box">
    <b>모니터링</b> — 진입가 {money(cur,q1["entry"])} 도달 여부 · 20일선({money(cur,x["ma20"])}) 유지 여부 ·
    MACD 히스토그램 {x["macd_hist"]:+,.1f}(직전 {x["macd_hist_prev"]:+,.1f} → {"확대" if x["macd_hist"]>x["macd_hist_prev"] else "축소"}) 추이.<br><b>리스크</b> — {E["risk"]}</div></div>
    </div></div>''')

_RULE49 = ('★ <b>v71 선정 규격 — 백테스트 채택</b> — ① 후보 풀 <b>국장 {a}종(거래량·주가·거래대금 기준) · 미장 {b}종(거래대금 상위)</b> '
           '② <b>필터</b>(200일선·50&gt;200 · 국장은 20일선 상승·종가≥20일선) 통과 국장 <b>{c}종</b> / 미장 <b>{d}종</b> '
           '③ 순위 국장 <b>5신호 개수</b> · 미장 <b>합성 모멘텀</b> ④ 기본 선정(유지 우선) → 차트 판독으로 확인, 시장별 {n}종.').format(
               a=((D.get("chartscan") or {}).get("kr") or {}).get("pool_n", "—"), b=((D.get("chartscan") or {}).get("us") or {}).get("pool_n", "—"), n=C.ENHANCE_N,
               c=((D.get("chartscan") or {}).get("kr") or {}).get("n_pass", "—"), d=((D.get("chartscan") or {}).get("us") or {}).get("n_pass", "—"))
A(f'<div class="corner">⑥ 강화 카드 — 국내 {len(D["enhance_kr"])}종 (필터·추세 확인 → 5신호 순위 → 차트 판독)</div>')   # ★v62 강제 쪽나눔 제거(앞 쪽 큰 빈칸 방지)
A(f'<div class="box box-b" style="font-size:9.6px;">{_RULE49}</div>')
def _excl_line(mk):                              # ★v68 제외 = 보유 종목(자동) — 풀 크기·스캔 수와 함께 표기
    _cs = (D.get("chartscan") or {}).get(mk) or {}
    _ex = _cs.get("excluded") or []
    return (f'후보 풀 {_cs.get("pool_n", "—")}종 − 보유 제외 {len(_ex)}종({", ".join(_ex) or "없음"}) = 스캔 {_cs.get("n_scanned", "—")}종')
A(f'<div class="box box-b" style="font-size:9.6px;">★ <b>선정 규칙(★v71)</b> — {_excl_line("kr")}. 보유 종목만 자동으로 뺀 뒤 '
  f'필터·추세 확인 통과 종목 중 5신호 개수 순위(동점 합성 모멘텀)로 기본 선정하고 <b>차트 판독</b>(주봉 → 일봉)으로 확인했다. <b>특정 종목 고정 없음 — 매 회차 재계산.</b> 이번 회차 선정: <b>{" · ".join(D["enhance_kr"])}</b></div>')
for _i, n in enumerate(D["enhance_kr"]): enh_card(n, first=(_i == 0))
A(f'<div class="corner pgsec">⑥-2 강화 카드 — 미국 {len(D["enhance_us"])}종 (필터 → 합성 모멘텀 순위 → 차트 판독)</div>')
A(f'<div class="box box-b" style="font-size:9.6px;">{_RULE49}</div>')
A(f'<div class="box box-b" style="font-size:9.6px;">★ {_excl_line("us")} (보유 종목만 자동 제외 — 팔면 다음 회차 풀 복귀). '
  f'필터 통과 → 합성 모멘텀 순위 기본 선정 → <b>차트 판독</b> 확인 → <b>{" · ".join(D["enhance_us"])}</b></div>')
for _i, n in enumerate(D["enhance_us"]): enh_card(n, first=(_i == 0))

# ★v60: ⑥-3 회귀형 되돌림 후보 코너 제거(사용자 요청)

# ★v69 ⑦ 돌파 레이더 — 코스피 200 + 코스닥 200 · 4조건(거래량·구름대·상승률·전고점) · 전부 자동 계산(screen_plus.py → screen.json)
import screen_html as _SH
A(_SH.section(os.environ.get("YF_ASOF")))

A(f'<table><caption class="corner-cap">(A) 수급 레이더 — 실측 순매매 ({M["asof"]} 확정)</caption><thead><tr>'
  '<th style="width:11%">주체</th><th style="width:14%">코스피 순매매</th><th style="width:14%">코스닥 순매매</th>'
  '<th style="width:13%">출처</th><th>해석 1줄</th></tr></thead><tbody>')
_SUP = R["supply"].get("rows")
if not _SUP:
    _rd = R["supply"].get("reads") or {}
    _fl = EXD.get("flows") or {}; _k = _fl.get("KOSPI") or {}; _q = _fl.get("KOSDAQ") or {}
    _fu = EXD.get("futures") or {}; _pg = (EXD.get("program") or {}); _pk = _pg.get("KOSPI") or {}; _pq = _pg.get("KOSDAQ") or {}
    _src = (f'{_k.get("src","—")}<br>네이버 교차검증 ' + ("일치" if (_k.get("agree") and all(_k["agree"].values())) else "불일치/단일 — §8")) if _k else "수집 실패 — §8"
    _SUP = []
    for _who, _key, _ks in (("외국인", "frn", "frn"), ("기관", "inst", "inst"), ("개인", "ind", None)):
        _c1 = BP._eok(_k.get(_key)) if _k else "—"
        if _ks and _k:
            _c1 += f'<br><span style="font-size:8.4px;">5일 {BP._eok(_k.get(_ks+"_5d"))} · 20일 {BP._eok(_k.get(_ks+"_20d"))} · ' \
                   f'{"연속 매수" if (_k.get(_ks+"_streak") or 0) > 0 else "연속 매도"} {abs(_k.get(_ks+"_streak") or 0)}일</span>'
        _SUP.append({"who": _who, "kospi": _c1, "kosdaq": BP._eok(_q.get(_key)) if _q else "—", "src": _src, "read": _rd.get(_who, "")})
    _SUP.append({"who": "선물·프로그램",
                 "kospi": (f'K200 선물 외국인 {BP._eok(_fu.get("frn"))}(≈{_fu.get("contracts") or 0:+,}계약)<br>'
                           f'<span style="font-size:8.4px;">프로그램 비차익 {BP._eok(_pk.get("nonarb"))} · 차익 {BP._eok(_pk.get("arb"))}</span>') if _fu else "—",
                 "kosdaq": f'프로그램 {BP._eok(_pq.get("prog"))}' if _pq else "—",
                 "src": "네이버 금융(한국거래소 집계)<br>단일 소스 · 단위 억원", "read": _rd.get("선물·프로그램", "")})
    _ad = D.get("adr") or {}
    _SUP.append({"who": "종합(시장 폭)",
                 "kospi": (f'전체 상승 {int(_pk.get("up",0))} / 하락 {int(_pk.get("dn",0))}종 (ADR {_pk.get("adr") or 0:.2f})<br>'
                           f'<span style="font-size:8.4px;">시총 상위 {_ad.get("n")}종 20일선 위 {_ad.get("above20")}% · 20일 이동평균 ADR {(_ad.get("ma20") or 0):.2f}</span>') if _pk else "—",
                 "kosdaq": f'상승 {int(_pq.get("up",0))} / 하락 {int(_pq.get("dn",0))}' if _pq else "—",
                 "src": "네이버(전체 종목) ·<br>내부 산출(시총 상위 150종 + 20일 이동평균)", "read": _rd.get("시장 폭", "")})
for s in _SUP:
    A(f'<tr><td class="tl"><b>{s["who"]}</b></td><td class="tr">{s["kospi"]}</td><td class="tr">{s["kosdaq"]}</td>'
      f'<td class="tc" style="font-size:9px;">{s["src"]}</td><td class="tl">{s["read"]}</td></tr>')
A(f'</tbody></table><div class="box box-b"><b>➡ 그래서</b> — {R["supply"]["sogo"]}</div>')

# ★v60: 경제 캘린더는 현금 대시보드 직후로 이동(아래 삽입 블록)

RK = R["risk"]
A(f'''<div class="corner pgnew">리스크 대시보드</div><table class="g2 pb-avoid"><tr>
<td style="border-left-color:#1E8449;background:#F1FAF3;"><div class="t">📊 VIX 게이지</div>
<b style="font-size:15px;" class="{"vg" if mac["VIX"]["close"]<20 else "vr"}">{mac["VIX"]["close"]:.2f}</b> ({pct(mac["VIX"]["chg_pct"])}) ·
VIX3M {mac["VIX3M"]["close"]:.2f} · 기간구조 <b class="{"vg" if vixr<0.9 else "vr"}">{vixr:.2f}</b><br>{RK["vix"]}</td>
<td style="border-left-color:#C0392B;background:#FDF2F1;"><div class="t">🛡 리스크 노출 (★v41: 2%룰 폐기 · 실측만 표기)</div>
<b>손절선까지 밀렸을 때의 손실 금액</b>을 종목별로 실측한다. <b class="warn">한도·초과 판정은 하지 않는다</b>(사용자 프로필 = 공격형).<br>''' +
"".join(f'· <b class="warn">[보유] {n}</b> 손절폭 {abs(stop_of(n)["s_pct"]):.1f}% → '
        f'<b>리스크 노출 {m_neg(cur_of(n),stop_of(n)["risk"])}</b> '
        f'{("(통합 시드의 %.2f%%)" % (stop_of(n)["risk"]/C.ACCOUNT_TOTAL*100)) if cur_of(n)=="₩" else ("(원화환산 통합 시드의 %.2f%%)" % (stop_of(n)["risk"]*FX/C.ACCOUNT_TOTAL*100))}<br>'
        for n in HELD) +
"".join(f'· [관찰] {n} 손절폭 {abs(PLAN[n]["눌림 대기(권장)"]["s_pct"]):.1f}% — 투입 금액은 본인 판단<br>'
        for n in TRACK_ONLY if n in PLAN) +
f'''<b class="warn">{RK["sizing"]}</b><br><b>6%룰(유지)</b> — 월 누적 손실 6% 도달 시 그 달 매매 중단. <b>2%룰은 이번 버전에서 폐기</b>됐다.</td>
</tr><tr>
<td style="border-left-color:#245DA3;background:#F0F5FF;"><div class="t">⚙ 모드1 / 모드2 규칙</div>{RK["modes"]}</td>
<td style="border-left-color:#E08A00;background:#FFF9EE;"><div class="t">⚠ 이번 회차 리스크 이벤트</div>{RK["events"]}</td>
</tr></table>''')

A('''<div class="trapblk pb-avoid">
<div style="font-size:14px;font-weight:bold;color:#C0392B;margin-bottom:6px;">🚨 행동 함정 체크 — 독립 경고 블록 (보유 기준 6종)</div>
<table class="traptbl">''')
T = R["traps"]
for i in range(0, 6, 2):
    A('<tr>')
    for t in T[i:i+2]:
        badge = ' <span class="todaybadge">오늘 특히 위험</span>' if t.get("today") else ''
        A(f'<td><span class="nobadge">❌ 금지</span> <b>{t["name"]}</b>{badge}<br><b>당일 근거</b> — {t["why"]}</td>')
    A('</tr>')
A('''</table><div style="margin-top:5px;font-size:9.4px;color:#7B2418;"><b>※ 보유 복원(2026-07-13)</b> —
함정 세트가 <b>물타기 남발 · 손절 미루기 · 공포 전량매도</b> 중심으로 전환됐다(v38 · 레지스트리 규약).</div></div>''')

_scs = (D.get("scorecard") or {}).get("sum")
_pp = R.get("perf_prev") or ""
if _scs:
    _pp = (f'자동 채점 누적 — 추천 {_scs["n"]}건 중 목표 도달 {_scs["hit"]} · 손절 {_scs["stop"]} · 진행 {_scs["open"]} · 평균 {_scs["avg"]:+.2f}%. ' + _pp)
if not _pp:
    _pp = "채점 기록 시작 회차 — 아래 채점표 참조."
A(f'<div class="corner pgnew">성과 추적</div><div class="box box-b pb-avoid"><b>▶ 직전 회차 시나리오 적중 검증</b> — {_pp}</div>')
A(BP.scorecard_html(D))
A('<div class="sub2">★ 기준가 대비 핵심 종목 추적 (보유=평단 · 매도 종목=매도 기준가 · 신규 추적=편입 기준가)</div>')
A('<table class="pb-avoid"><thead><tr><th>종목</th><th>청산 기준선 / 기준가</th><th>현재가</th><th>기준선 대비</th>'
  '<th>평단 / 기준가</th><th>진입 트리거</th><th style="width:34%">검증 (자책 아님 — 트리거 검증 목적)</th></tr></thead><tbody>')
for n in WN:
    x = X(n); cur = cur_of(n); B = R["baseline"].get(n)
    if not B:
        continue
    gap = (x["close"]/B["base"]-1)*100
    A(f'''<tr><td class="tl"><b>{n}</b></td><td class="tr">{money(cur,B["base"])}</td>
    <td class="tr"><b>{money(cur,x["close"])}</b></td><td class="tc">{pct(gap,2)}</td>
    <td class="tr">{money(cur,B["avg"])}<br><span style="font-size:8.6px;">{B["qty"]}주</span></td>
    <td class="tc">{B["trigger"]}</td><td class="tl">{B["verify"]}</td></tr>''')
A(f'</tbody></table><div class="box box-a">{R["perf_note"]}</div>')

P = D.get("perf", {})
if P.get("ok"):
    def dot_ratio(v):
        return "g" if v < C.VOL_RATIO_Y else ("y" if v < C.VOL_RATIO_R else "r")
    def dot_sh(dp):
        return "g" if dp > 0 else ("y" if dp > -0.3 else "r")
    def f2(v, d=2): return f"{v:,.{d}f}"
    W120 = P["windows"][str(C.PERF_MCTR_WIN)]

    A('<div class="corner pgnew">⑮-B 위험조정 성과 — 내 포트폴리오 vs 시장(코스피) · '
      f'무위험수익률 {P["rf"]*100:.2f}%</div>')
    A('<div class="box box-a pb-avoid"><b>▶ 이 코너가 답하는 질문</b> — '
      '<b class="vg">"코스피를 그냥 산 사람보다 나는 얼마나 더 흔들리는 배를 탔고, 그 대가를 받고 있는가?"</b> '
      '수익률만 보면 답이 안 나온다. <b>같은 수익이라도 두 배로 흔들려서 얻었다면 절반짜리 성적</b>이기 때문이다.<br>'
      '<b>용어 3개만 기억하면 된다</b> — '
      '<b>변동성</b>: 1년 동안 값이 위아래로 얼마나 출렁이는지(%). '
      '<b>베타</b>: 코스피가 1% 움직일 때 내 계좌가 몇 % 움직이는지(1.0=시장과 같음). '
      '<b>샤프지수</b>: 감수한 흔들림 1단위당 벌어들인 초과수익(높을수록 잘 운용). '
      f'<span class="hl">무위험수익률은 {P["rf_src"]}를 썼다.</span></div>')

    A('<table class="pb-avoid"><caption class="corner-cap">① 기간별 위험·수익 비교 (전부 실측 계산)</caption>'
      '<thead><tr><th>지표</th><th>최근 20일</th><th>최근 60일</th><th>최근 120일</th>'
      '<th style="width:36%">읽는 법</th></tr></thead><tbody>')
    rows = [
      ("연환산 수익률 — 내 포트", lambda w: pct(w["ret_p"], 1), None,
       "현 보유 구성을 그 기간 내내 들고 있었다면의 성과."),
      ("연환산 수익률 — 코스피", lambda w: pct(w["ret_m"], 1), None,
       "같은 기간 시장에 그냥 참여했을 때."),
      ("변동성 — 내 포트", lambda w: f'<b>{f2(w["vol_p"],1)}%</b>', None,
       "숫자가 클수록 계좌가 심하게 출렁인다."),
      ("변동성 — 코스피", lambda w: f'{f2(w["vol_m"],1)}%', None,
       "시장의 기본 출렁임. 이게 비교 기준선이다."),
      ("<b>초과 위험 배수</b>", lambda w: f'{sig(dot_ratio(w["ratio"]))}<b>{f2(w["ratio"])}배</b>', None,
       "<b class='warn'>1.0 초과 = 시장보다 더 위험한 배를 탔다.</b> 1.3 넘으면 빨강."),
      ("<b>베타(β)</b>", lambda w: f'{sig(dot_ratio(w["beta"]))}<b>{f2(w["beta"])}</b>', None,
       "코스피 −1% 날 내 계좌는 평균 이만큼 더 빠진다."),
      ("<b>샤프지수 — 내 포트</b>", lambda w: f'{sig(dot_sh(w["sharpe_p"]-w["sharpe_m"]))}<b>{f2(w["sharpe_p"])}</b>', None,
       "<b>위험 1단위당 보상.</b> 아래 시장 샤프보다 높아야 '잘 운용'."),
      ("샤프지수 — 코스피", lambda w: f2(w["sharpe_m"]), None, "시장의 위험 대비 보상."),
      ("소르티노 — 내 포트", lambda w: f2(w["sortino_p"]), None,
       "샤프의 사촌. <b>손실 쪽 출렁임만</b>으로 계산(더 현실적)."),
      ("최대낙폭(MDD) — 내 포트", lambda w: f'<b class="dn">{f2(w["mdd_p"],1)}%</b>', None,
       "고점에서 최악의 순간까지 얼마나 깎였나."),
      ("최대낙폭(MDD) — 코스피", lambda w: f'<span class="dn">{f2(w["mdd_m"],1)}%</span>', None,
       "시장의 최악 구간. 내 것이 더 깊으면 초과 위험 실현."),
      ("코스피와의 상관계수", lambda w: f'{sig("r" if w["corr"]>C.CORR_R else "y")}<b>{f2(w["corr"])}</b>', None,
       "<b class='warn'>1에 가까울수록 분산이 안 된 상태</b> — 시장이 빠지면 같이 빠진다."),
      ("추적오차 / 젠센 알파", lambda w: f'{f2(w["te"],1)}% / {pct(w["alpha"],1)}', None,
       "알파 = 베타로 설명되지 않는 순수 실력분."),
    ]
    for lab, fn, _, expl in rows:
        A(f'<tr><td class="tl">{lab}</td>'
          + "".join(f'<td class="tc">{fn(P["windows"][str(w)])}</td>' for w in C.PERF_WINDOWS)
          + f'<td class="tl" style="font-size:9.2px">{expl}</td></tr>')
    A('</tbody></table>')

    r120 = W120["ratio"]; b120 = W120["beta"]
    dsh = W120["sharpe_p"] - W120["sharpe_m"]
    A('<div class="box box-navy pb-avoid"><b>▶ 한 문장 판정</b> — '
      f'내 계좌는 코스피보다 <b>{f2(r120)}배</b> 더 출렁이고(베타 {f2(b120)}), '
      f'그 대가로 120일 샤프 <b>{f2(W120["sharpe_p"])}</b> vs 시장 <b>{f2(W120["sharpe_m"])}</b>를 기록했다. '
      + ('<span class="hl">위험을 더 진 만큼 보상도 더 받았다 — 운용 자체는 시장을 이기고 있다.</span>'
         if dsh > 0 else
         '<span class="hl">더 위험한데 보상은 시장보다 못하다 — 위험 대비 성적이 열위다.</span>')
      + f' 다만 <b class="warn">최근 60일 샤프는 {f2(P["windows"]["60"]["sharpe_p"])}</b>로, '
      '<b class="warn">하락 국면에서는 초과 위험이 그대로 초과 손실이 된다</b>는 점이 실측으로 확인됐다.</div>')

    A(f'<table class="chartwrap pb-avoid"><caption class="corner-cap">📈 내 포트폴리오 vs 코스피 — 1년 누적 수익</caption>'
      f'<tr><td><img src="{b64("charts/perf_curve.png")}" style="width:100%"></td></tr></table>')
    A(f'<table class="chartwrap pb-avoid"><caption class="corner-cap">📈 60일 롤링 변동성 — 붉은 면적이 초과 위험</caption>'
      f'<tr><td><img src="{b64("charts/perf_vol.png")}" style="width:100%"></td></tr></table>')

    A('<table class="pb-avoid"><caption class="corner-cap">② 종목별 리스크 기여도 — '
      '<b>비중보다 위험 기여가 크면 그 종목이 위험의 주범</b></caption>'
      '<thead><tr><th>종목</th><th>평가 비중</th><th>리스크 기여도</th><th>기여/비중</th>'
      '<th>개별 변동성</th><th>개별 베타</th><th>이 종목을 빼면 포트 변동성</th><th style="width:24%">해석</th></tr></thead><tbody>')
    for n, Lg in sorted(P["legs"].items(), key=lambda kv: -kv[1]["mctr"]):
        k = Lg["mctr"]/Lg["w"] if Lg["w"] else 0
        kc = "r" if k > 1.2 else ("y" if k > 1.0 else "g")
        dv = Lg["whatif"] - P["pvol"]
        if k > 1.2:
            itp = "<b class='warn'>위험의 주범</b> — 비중보다 위험을 더 만든다. 축소 1순위."
        elif Lg["mctr"] < 3 and Lg["beta"] < 0.5:
            itp = "<b class='vg'>분산 기여</b> — 시장과 따로 움직여 전체 위험을 낮춘다."
        else:
            itp = "비중만큼의 위험. 중립."
        A(f'<tr><td class="tl"><b>{n}</b></td><td class="tc">{f2(Lg["w"],1)}%</td>'
          f'<td class="tc"><b>{f2(Lg["mctr"],1)}%</b></td>'
          f'<td class="tc">{sig(kc)}<b>{f2(k)}배</b></td>'
          f'<td class="tc">{f2(Lg["vol"],1)}%</td><td class="tc">{f2(Lg["beta"])}</td>'
          f'<td class="tc">{f2(Lg["whatif"],1)}% ({pct(dv,1)}p)</td>'
          f'<td class="tl" style="font-size:9.2px">{itp}</td></tr>')
    A(f'</tbody></table><div class="box box-g pb-avoid"><b>▶ 포트 전체 변동성 {f2(P["pvol"],1)}%</b> '
      f'(120일 기준) · 총 평가금액 {krw(P["value"])}. '
      '<b class="warn">비중 순위와 위험 순위가 다르다는 점이 이 표의 핵심</b>이다 — '
      '줄여야 할 것은 "많이 산 것"이 아니라 "위험을 많이 만드는 것"이다.</div>')

    A(f'<div class="box box-b pb-avoid"><b>▶ 실제 진입({P["since"]}) 이후 {P["since_days"]}거래일 실현 성과</b> — '
      f'내 포트 <b>{pct(P["since_p"],2)}</b> vs 코스피 <b>{pct(P["since_m"],2)}</b> '
      f'→ <b class="warn">시장 대비 {f2(abs(P["since_p"]-P["since_m"]),2)}%p '
      f'{"초과 손실" if P["since_p"] < P["since_m"] else "초과 수익"}</b>. '
      f'베타 {f2(b120)}를 감안하면 시장 {pct(P["since_m"],2)} 구간의 이론 손실은 '
      f'{pct(P["since_m"]*b120,2)} — <b>실제는 그보다 더 나빴다면 종목 선택이, 덜 나빴다면 방어가 기여한 것</b>이다.</div>')

    SC = P["scenario"]; sc = SC["scen"]
    A('<table class="pb-avoid"><caption class="corner-cap">③ ★위험 대비 수익을 개선하는 3가지 방법 — '
      '전부 실제 계산 결과다(느낌이 아니다)</caption>'
      '<thead><tr><th style="width:26%">방법</th><th>실행 시 포트 변동성</th><th>변화</th><th>베타</th>'
      '<th>시장 대비 배수</th><th style="width:38%">왜 / 언제</th></tr></thead><tbody>')
    adv = {
      "half_cash": ("<b class='warn'>가장 효과 큼.</b> 리스크 기여 1위 종목만 손대면 전체 위험이 급감한다. "
                    "<span class='hl'>손절이 아니라 '비중 관리'다 — 종목을 부정하는 게 아니라 크기를 줄이는 것.</span>"),
      "half_shift": ("축소분을 <b>시장과 따로 움직이는 자산</b>으로 옮기는 방식. 현금화보다 수익 기회를 덜 포기한다. "
                     "<b class='warn'>단 옮길 대상의 상관계수가 낮아야만 효과가 있다.</b>"),
      "cash20": ("종목 판단을 하지 않고 <b>전체를 균등 축소</b>하는 가장 단순한 방법. "
                 "<b class='warn'>효과는 가장 작다</b> — 쏠린 구조는 그대로 두기 때문."),
    }
    for k in ["half_cash", "half_shift", "cash20"]:
        v = sc[k]
        A(f'<tr><td class="tl"><b>{v["label"]}</b></td>'
          f'<td class="tc"><b>{f2(v["vol"],1)}%</b></td>'
          f'<td class="tc"><b class="up">{f2(v["d_vol"],1)}%p</b></td>'
          f'<td class="tc">{f2(v["beta"])}</td>'
          f'<td class="tc">{sig(dot_ratio(v["ratio"]))}<b>{f2(v["ratio"])}배</b></td>'
          f'<td class="tl" style="font-size:9.2px">{adv[k]}</td></tr>')
    A('</tbody></table>')
    A(f'<div class="box box-navy pb-avoid"><b>▶ 그래서 지금 무엇을 하라</b> — '
      + R.get("perf_advice", "") + '</div>')

A(f'<table><caption class="corner-cap">(C) 핵심 종목 트래커 — {len(WN)}종 (보유 {len([n for n in WN if held(n)])} · 관찰 {len([n for n in WN if not held(n)])})</caption><thead><tr><th>종목</th><th>구분</th>'
  '<th>평단 / 수량</th><th>현재가</th><th>평가손익 / 기준선 대비</th><th>진입·추가 후보가</th><th>손절선</th>'
  '<th>목표(컨센)</th><th>20일선까지</th></tr></thead><tbody>')
for n in WN:
    x = X(n); cur = cur_of(n); q = PLAN[n]["눌림 대기(권장)"]
    if held(n):
        P, S = pnl(n), stop_of(n)
        c1 = '<b class="warn">보유</b>'
        c2 = f'{money(cur,P["avg"])}<br><span style="font-size:8.4px;">{P["qty"]}주</span>'
        c3 = f'{m_amt(cur, P["amt"])}<br><span style="font-size:8.4px;">{P["rate"]:+.2f}%</span>'
        c5 = f'<b class="warn">{money(cur,S["stop"])}</b>'
    else:
        c1, c2 = '관찰', '—'
        c3 = f'<span style="font-size:8.6px;">기준선 대비 {pct((x["close"]/R["baseline"][n]["base"]-1)*100,2)}</span>'
        c5 = f'<b class="warn">{money(cur,q["stop"])}</b>'
    A(f'<tr><td class="tl"><b>{n}</b></td><td class="tc">{c1}</td><td class="tr">{c2}</td>'
      f'<td class="tr"><b>{money(cur,x["close"])}</b></td><td class="tr">{c3}</td>'
      f'<td class="tr">{money(cur,q["entry"])}</td><td class="tr">{c5}</td>'
      f'<td class="tr">{money(cur,W_of(n)["t_cons"])}</td>'
      f'<td class="tc"><b class="{"vg" if x["vs_ma20"]>0 else "vr"}">{x["vs_ma20"]:+.1f}%</b></td></tr>')
A(f'''</tbody></table><div class="box box-b">
<b>· 적용 환율</b> — <b>원/달러 {num(FX,2)}원</b> ({mac["원/달러"].get("date", M["asof"])} 서울 종가 · {mac["원/달러"].get("src","yfinance KRW=X")}). 미장 종목 원화 환산에 사용.<br>
<b>· 임박 이벤트 3건</b> — {R["tracker_events"]}<br>
<b>· 현금 / 재진입 메모</b> — {R["tracker_memo"]}</div>''')

A(BP.glossary_html())
A('<table><caption class="corner-cap">(D) 맨 끝 메모 · §8 실패·미확인 로그</caption><thead><tr>'
  '<th style="width:18%">항목</th><th style="width:11%">구분</th><th>시도 소스 · 반환 · 대체 (§8 규약)</th></tr></thead><tbody>')
for g in D["log8"] + R["log8"]:
    KC = {"실패":"vr","추정":"vy","지연값":"vy","폴백(Tier2)":"vy","미확인":"vgr","해결":"vg","구값":"vy","규격 조정":"vy","불가":"vgr","1일값 대체":"vy"}
    A(f'<tr><td class="tl"><b>{g["item"]}</b></td><td class="tc"><b class="{KC.get(g["kind"],"vy")}">{g["kind"]}</b></td>'
      f'<td class="tl">{g["detail"]}</td></tr>')
A(f'</tbody></table><div class="box box-r"><b>▶ 축소 코너: {R["shrink"]}</b></div>')

A(f'''<div class="foot"><b>본 브리핑은 실데이터 기반 정보 제공 자료이며 투자 자문이 아님. 모든 매매 판단·책임은 사용자 본인에게 있음.</b><br>
데이터 출처: yfinance(시세·기술지표·19신호·섹터RS — KR 개별종목은 KRX 공식 OHLC로 정정) · 다음·네이버 금융(지수 확정 종가·투자자별 수급·K200 선물·프로그램·등락 종목·컨센서스·국고채) ·
FRED(하이일드 BAMLH0A0HYM2 · 금리차 T10Y2Y · 실질금리 DFII10 · BEI T10YIE · 2년물 DGS2 대조) · 웹검색(뉴스·촉매·캘린더·반도체 사이클). 기준일 {M["asof_label"]}. 발행 {M["pub"]}.</div>''')

open("briefing.html", "w").write("\n".join(H))
print(f"→ briefing.html 생성 ({len(''.join(H))//1024}KB) · 카드 {len(C.WATCH)}+{len(ENH)}종 · 차트 {1+len(C.WATCH)+len(ENH)}장")

import json as _json
_state = {
  "asof": D["asof"], "pub": M["pub"],
  "kospi_close": D["kospi"]["close"],
  "levels": {"ma20": D["kospi"]["ma20"], "ma60": D["kospi"]["ma60"],
             "cloud_top": D["kospi"]["ctop"], "cloud_bot": D["kospi"]["cbot"],
             "bb_low": D["kospi"]["bb_low"], "lo22": D["kospi"]["lo22"]},
  "night_futures": D.get("night_futures"),
  "sector_pick": sorted(D["sector"]["data"].items(), key=lambda x: -x[1]["rs_w"])[:3],
  "screen_top": {"kr": sorted([(v["score"], k) for k, v in D["kr"].items()], reverse=True)[:5],
                 "us": sorted([(v["score"], k) for k, v in D["us"].items()], reverse=True)[:5]},
  "enhance": {"kr": D["enhance_kr"], "us": D["enhance_us"]},
  "watch": {n: {"close": {**kr, **us}[n]["close"], "ma20": {**kr, **us}[n]["ma20"],
                "score": {**kr, **us}[n]["score"], "badge": W_of(n).get("badge"),
                "trigger": W_of(n).get("trigger", "")}
            for n in WN if n in {**kr, **us}},
}
_json.dump(_state, open(f"state_{D['asof']}.json", "w"), ensure_ascii=False, indent=1)
# ★v62 brief_state.json — 프로젝트 지식에 저장해 다음 회차가 채점·리비전·매도 기준가를 이어받는다
_picks = []
for _mk, _lst in (("kr", D["enhance_kr"]), ("us", D["enhance_us"])):
    for _n in _lst:
        _x = X(_n); _q = list(PLAN_E[_n].values())[0]
        _picks.append({"name": _n, "ticker": _x["ticker"], "mk": _mk, "close": _x["close"],
                       "entry": _q["entry"], "stop": _q["stop"], "target": _q["t"],
                       "grade": (CPK.get(_n) or {}).get("pattern"), "score": (_x.get("chart") or {}).get("score")})
_rnd = {"asof": D["asof"], "pub": M["pub"], "mode": M["mode"], "kospi_close": D["kospi"]["close"],
        "verdict": re.sub(r"<[^>]+>", "", str(R["topdown"]["verdict"].get("label", ""))),
        "watch": {n: {"close": X(n)["close"], "badge": W_of(n)["badge"], "rule": _RULES.get(n) or (W_of(n)["badge"] if W_of(n).get("auto") else None),
                      "entry": PLAN[n]["눌림 대기(권장)"]["entry"], "stop": PLAN[n]["눌림 대기(권장)"]["stop"],
                      "t_tech": W_of(n)["t_tech"]} for n in WN},
        "picks": _picks}
_cons = {}
for _n, _st in STK.items():
    if _st and _st.get("target_mean"):
        _eps = None
        try:
            _ann = (_st.get("annual") or {}).get("rows", {}).get("EPS", {})
            _cc = [t for t, y in ((_st.get("annual") or {}).get("cols") or []) if y == "Y"]
            _eps = _ann.get(_cc[0]) if _cc else None
        except Exception:
            pass
        _cons[_n] = {"date": D["asof"], "target_mean": _st["target_mean"], "fwd_eps": _eps}
_bs = BP.state_update(BS0, _rnd, R.get("exits") or BS0.get("exits"), _cons)
# ★v66 보유 장부 — 최종 선정(판독 반영)을 기록. 기존 보유는 진입가·진입일 유지, 신규는 기준일 종가로 편입.
_book = {}
for _mk, _lst in (("kr", D["enhance_kr"]), ("us", D["enhance_us"])):
    _cs = (D.get("chartscan") or {}).get(_mk) or {}
    _old = {p["name"]: p for p in (_cs.get("held") or [])}
    _on = _cs.get("on", True)                       # ★v66 가동 조건 꺼짐(지수 200일선 아래) → 장부는 현금
    _book[_mk] = {"rebal_date": _cs.get("rebal_date") or D["asof"], "rebal_weeks": _cs.get("rebal_weeks"), "on": bool(_on),
                  "picks": ([{"name": n, "entry": (_old.get(n) or {}).get("entry") or X(n)["close"],
                              "entry_date": (_old.get(n) or {}).get("entry_date") or D["asof"]} for n in _lst] if _on else [])}
_book["rule"] = "v71"                            # ★v71 장부 규칙 표식 — 다음 회차가 옛 규칙 장부를 승계하지 않도록
_bs["book"] = _book
_json.dump(_bs, open("brief_state.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"→ state_{D['asof']}.json · brief_state.json 기록 (회차 {len(_bs['rounds'])}개 · 컨센 이력 {len(_bs.get('cons',{}))}종) — "
      f"brief_state.json은 프로젝트 지식에 저장할 것")

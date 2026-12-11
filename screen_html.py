# -*- coding: utf-8 -*-
"""
screen_html.py — ★v69 ⑦ 돌파 레이더 페이지(HTML 조각). build.py가 section()을 호출한다.
  입력 = screen.json(screen_plus.py) · backtest/screen_summary.json(screen_backtest.py, 없으면 근거 줄 생략)
  서술 없음 — 전부 자동 계산값. 작성 에이전트가 쓰는 칸이 없다.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
TITLE = "⑦ 돌파 레이더"


def load(asof=None):
    p = os.path.join(HERE, "screen.json")
    if not os.path.exists(p):
        return None
    S = json.load(open(p, encoding="utf-8"))
    if asof and S.get("asof") != asof:
        return None
    return S


def _pc(v, d=1):
    if v is None:
        return "—"
    v *= 100
    cls = "up" if v > 0 else ("dn" if v < 0 else "")
    return f'<span class="{cls}">{v:+.{d}f}%</span>'


def _px(v):
    return "—" if v is None else f"{v:,.0f}"


def _cloud(r):
    out = []
    if "sig" in r:                        # ★v73 해당 신호 태그(20주선·20일선·이평 일제 돌파·신고가·상승률) 전부 표기
        return "<br>".join(f'<b class="{"vg" if x in ("20주선 구름 돌파", "일봉 20일선 돌파", "주봉 20주선 돌파") else "vy"}">{x}</b>' for x in r["sig"]) or '<span class="vgr">—</span>'
    if r.get("wt"):                       # ★v73 ② 판정 = 20주선 상승 추세 × 주봉 구름 위치
        g = r.get("gap_wb")
        out.append(f'<b class="vg">20주선 상승·{r["wt"]}</b>'
                   + (f' <span style="font-size:7.8px;">(하단까지 {g*100:.1f}%)</span>' if r["wt"] == "구름 아래 임박" and g is not None else ''))
        return "<br>".join(out)
    if "wt" in r:
        return '<span class="vgr">20주선 조건 미충족</span>'
    if r.get("st_d"):
        g = r.get("gap_d")
        out.append(f'<b class="{"vg" if r["st_d"] == "돌파" else "vy"}">일 {r["st_d"]}</b>'
                   + (f' <span style="font-size:7.8px;">(상단 {_px(r.get("ctop_d"))}' + (f'·{g*100:.1f}% 아래' if r["st_d"] == "임박" and g is not None else '') + ')</span>'))
    if r.get("st_w"):
        g = r.get("gap_w")
        out.append(f'<b class="{"vg" if r["st_w"] == "돌파" else "vy"}">주 {r["st_w"]}</b>'
                   + (f' <span style="font-size:7.8px;">(상단 {_px(r.get("ctop_w"))}' + (f'·{g*100:.1f}% 아래' if r["st_w"] == "임박" and g is not None else '') + ')</span>'))
    return "<br>".join(out) or '<span class="vgr">—</span>'


def _hi(r):
    if not r.get("hi"):
        return '<span class="vgr">이력 부족</span>'
    st = r.get("st_h") or ""
    lab = f'<b class="{"vg" if st == "돌파 직후" else "vy"}">{st}</b><br>' if st else ""
    return f'{lab}{_px(r["hi"])} <span style="font-size:7.8px;">({_pc(r.get("gap_hi"))})</span>'


_CN = {"c1": "①거래량", "c2": "②구름대", "c3": "③상승률", "c4": "④전고점"}


def _rows(lst, tier):
    H = []
    for i, r in enumerate(lst, 1):
        miss = [v for k, v in _CN.items() if not r.get(k)]
        H.append(
            f'<tr><td class="tc">{i}</td><td class="tc">{"코스피" if r["mkt"] == "KOSPI" else "코스닥"}</td>'
            f'<td class="tl"><b>{r["name"]}</b><br><span style="font-size:7.8px;">{r["code"]}</span></td>'
            f'<td class="tr">{_px(r["close"])}</td>'
            f'<td class="tc">{"<b class=vg>위</b>" if r.get("above20") else "<b class=vr>아래</b>"}<br><span style="font-size:7.8px;">{_px(r.get("ma20"))}</span></td>'
            f'<td class="tl" style="font-size:8.6px;">{_cloud(r)}</td>'
            f'<td class="tc">{_pc(r.get("r1m"))}<br>{_pc(r.get("r1w"))}</td>'
            f'<td class="tl" style="font-size:8.6px;">{_hi(r)}</td>'
            f'<td class="tr">{_px(r.get("vol3"))}</td>'
            + (f'<td class="tc" style="font-size:8.4px;"><b class="vr">{" · ".join(miss)}</b></td>' if tier == "B" else "")
            + '</tr>')
    return "".join(H)


def _table(lst, tier, cap):
    head = ('<tr><th style="width:4%">#</th><th style="width:7%">시장</th><th style="width:14%">종목</th><th style="width:9%">종가</th>'
            '<th style="width:8%">20일선</th><th style="width:17%">② 구름대(20일선·20주선)</th><th style="width:9%">③ 1개월<br>1주</th>'
            '<th style="width:14%">④ 전고점(거리)</th><th style="width:9%">① 3일 최소<br>거래량</th>'
            + ('<th>빠진 조건</th>' if tier == "B" else '') + '</tr>')
    if not lst:
        return (f'<table class="pb-avoid"><caption class="corner-cap" style="font-size:11.5px;">{cap}</caption><thead>{head}</thead>'
                f'<tbody><tr><td class="tc" colspan="{10 if tier == "B" else 9}"><b>해당 종목 없음</b> — 조건을 모두 만족한 종목이 이번 회차에는 없다(빈칸이 아니라 실제 0종).</td></tr></tbody></table>')
    return f'<table><caption class="corner-cap" style="font-size:11.5px;">{cap}</caption><thead>{head}</thead><tbody>{_rows(lst, tier)}</tbody></table>'


def _bt_line():
    p = os.path.join(HERE, "backtest", "screen_summary.json")
    if not os.path.exists(p):
        return ""
    try:
        B = json.load(open(p, encoding="utf-8"))
        parts = []
        for k, lab in (("A", "A등급"), ("B", "B등급"), ("ALL", "스캔 전체(기준)")):
            t = (B.get("tiers") or {}).get(k) or {}
            h = t.get("20") or {}
            if h.get("n"):
                parts.append(f'{lab} {h["n"]:,}건 — 20거래일 지수 대비 평균 {h["ex_mean"]*100:+.2f}% · 중앙값 {h["ex_med"]*100:+.2f}% · 지수 이긴 비율 {h["win"]*100:.0f}%')
        if not parts:
            return ""
        ab = ((B.get("tiers") or {}).get("AB") or {}).get("by_mkt") or {}
        al = ((B.get("tiers") or {}).get("ALL") or {}).get("by_mkt") or {}
        if ab and al:
            parts.append("시장별(A+B vs 전체) " + " · ".join(
                f'{"코스피" if m == "KOSPI" else "코스닥"} {ab[m]["ex_mean"]*100:+.2f}% vs {al[m]["ex_mean"]*100:+.2f}%'
                for m in ("KOSPI", "KOSDAQ") if (ab.get(m) or {}).get("n") and (al.get(m) or {}).get("n")))
        return (f'<div class="box box-b" style="font-size:9.0px;">📊 <b>백테스트 근거</b>({B.get("period","")} · 매주 마지막 거래일 신호 → 다음 날 종가 진입 · 생성 {B.get("generated","")[:10]}) — '
                + " / ".join(parts) + f'<br><span style="font-size:8.4px;">{B.get("caveat","")}</span></div>')
    except Exception:
        return ""


def section(asof=None):
    S = load(asof)
    if S is None:
        return (f'<div class="corner pgsec">{TITLE}</div><div class="box box-r"><b>⚠ 조회 실패</b> — screen.json 없음 또는 기준일 불일치. '
                f'python3 screen_plus.py {asof or "D"} 재실행 필요(G20 탈락).</div>')
    C = S["cond"]; n = S["n_by_mkt"]; cnt = S["counts"]; src = S.get("src", {})
    A = S["tierA"]; Bl = S["tierB"]
    H = [f'<div class="corner pgsec">{TITLE} — 코스피 시총 상위 {S["universe"]["KOSPI"]} + 코스닥 시총 상위 {S["universe"]["KOSDAQ"]} (개별 종목) · '
         f'{S["bars_through"]} 종가 기준</div>']
    H.append('<div class="box box-b" style="font-size:9.2px;line-height:1.6;">'
             f'<b>① 거래량</b> {C["c1"]}<br><b>② 구름대</b> {C["c2"]}<br><b>③ 상승률</b> {C["c3"]}<br><b>④ 전고점</b> {C["c4"]}<br>'
             '<b>등급</b> <b class="vg">A = ①②③④ 모두 충족</b> · <b class="vy">B = ① + ②③④ 중 2개</b> (①은 유동성 필터라 필수) · 같은 등급 안은 1개월 상승률 순. '
             '<b>추천이 아니라 «조건 충족 목록»</b> — 진입은 카드의 손절·분할 규칙과 함께 판단한다.</div>')
    H.append(f'<div class="box" style="font-size:9.2px;">📌 <b>이번 회차</b> — 스캔 {S["scanned"]}종 중 '
             f'<b class="vg">A {len(A)}종</b>(코스피 {n["KOSPI"]["A"]} · 코스닥 {n["KOSDAQ"]["A"]}) · '
             f'<b class="vy">B {len(Bl)}종</b>(코스피 {n["KOSPI"]["B"]} · 코스닥 {n["KOSDAQ"]["B"]}) · '
             f'조건별 충족 ① {cnt["c1"]} · ② {cnt["c2"]} · ③ {cnt["c3"]} · ④ {cnt["c4"]}종.</div>')
    H.append(_table(A, "A", f'⑦-A 네 조건 모두 충족 — {len(A)}종'))
    H.append(_table(Bl, "B", f'⑦-B 세 조건 충족(① 포함) — {len(Bl)}종'))
    H.append(_bt_line())
    fails = S.get("fail") or []
    H.append(f'<div class="box" style="font-size:8.6px;">🔎 <b>데이터</b> — 일봉 야후 v8 {src.get("yahoo",0)}종 · 네이버 대체 {src.get("naver",0)}종 · '
             f'최신 세션 정규장 종가(다음 시세) 일치 {src.get("agree",0)} · 정정 {src.get("fix",0)} · 추가 {src.get("add",0)} · 대조 불가 {src.get("skip",0)} · '
             f'이력 부족(신규 상장) {len(S.get("short") or [])}종' + (f'({", ".join(S["short"][:6])})' if S.get("short") else "")
             + f' · <b class="{"vr" if fails else "vg"}">조회 실패 {len(fails)}종</b>' + (f' — {", ".join(fails[:10])}' if fails else "")
             + ' · 유니버스 = KRX 시세표 시총 순(우선주·스팩·리츠 제외).</div>')
    return "\n".join(h for h in H if h)


if __name__ == "__main__":
    import sys
    from style import CSS
    html = f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body>{section(sys.argv[1] if len(sys.argv) > 1 else None)}</body></html>'
    open("screen_preview.html", "w").write(html)
    print("→ screen_preview.html")

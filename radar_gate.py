# -*- coding: utf-8 -*-
"""radar_gate.py D — ★v69.1 돌파 레이더 PDF 게이트(R1~R9). 전부 통과해야 제시한다. 우회·완화 금지."""
import sys, os, re, json, subprocess, datetime as dt
D = sys.argv[1]
PDF = f"radar_{D}.pdf"
R = []
def k(i, ok, note=""): R.append((i, bool(ok), note))
try:
    S = json.load(open("screen.json", encoding="utf-8"))
except Exception:
    S = {}
try:
    M = json.load(open("radar_meta.json", encoding="utf-8"))
except Exception:
    M = {}
txt = subprocess.run(["pdftotext", PDF, "-"], capture_output=True, text=True).stdout if os.path.exists(PDF) else ""
FZ = re.sub(r"\s+", "", txt)
def hz(s): return re.sub(r"\s+", "", s) in FZ
k("R1 PDF 존재·본문 추출", len(FZ) > 500, PDF)
k("R2 screen.json 기준일 = D", S.get("asof") == D, f"{S.get('asof')} vs {D}")
k("R3 판정 봉 = D 세션(직전 완료 세션)", S.get("bars_through") == D, f"봉 {S.get('bars_through')}")
g = (S.get("generated") or "")[:10]
k("R4 신선도 — 오늘 생성(직전 파일 재사용 금지)", bool(g) and (dt.date.today() - dt.date.fromisoformat(g)).days <= 1, g)
k("R5 조회 실패 0종", bool(S) and not S.get("fail") and hz("조회 실패 0종"), str((S.get("fail") or [])[:6]))
u = sum((S.get("universe") or {}).values())
k("R6 스캔 커버리지 ≥ 95%(400종 기준)", u >= 390 and S.get("scanned", 0) >= 0.95 * u, f"{S.get('scanned')}/{u}")
src = S.get("src") or {}
k("R7 최신 세션 정규장 종가 대조 ≥ 90%", (src.get("agree", 0) + src.get("fix", 0) + src.get("add", 0)) >= 0.9 * max(1, S.get("scanned", 0)), str(src))
names = [r["name"] for r in (S.get("tierA") or []) + (S.get("tierB") or [])]
miss = [n for n in names if not hz(n)]
k("R8 A·B 전 종목 PDF 수록 · 종목 카드 차트 = 종목 수", not miss and M.get("asof") == D and M.get("charts") == len(names), f"누락 {miss[:6]} · 차트 {M.get('charts')}/{len(names)}")
k("R9 표지 기준일·조건 4개(거래량·구름대·상승률·52주 전고점)·등급 정의 표기", hz(f"기준일{D}") and all(hz(x) for x in ("거래량", "구름대", "상승률", "52주전고점", "A등급", "B등급")))
bad = [r for r in R if not r[1]]
for i, ok, n in R:
    print(f"  [{'✅' if ok else '❌'}] {i}" + (f"  ({n})" if n else ""))
print(f"\n════ 돌파 레이더 게이트 {len(R)-len(bad)}/{len(R)} ════")
sys.exit(1 if bad else 0)

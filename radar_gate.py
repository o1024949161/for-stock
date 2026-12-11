# -*- coding: utf-8 -*-
"""radar_gate.py D — ★v74 돌파 레이더 PDF 게이트(R1~R12). 전부 통과해야 제시한다. 우회·완화 금지."""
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
_u = {}
for r in (S.get("entry") or []) + (S.get("tierS") or []) + (S.get("tierA") or []) + (S.get("tierB") or []):
    _u.setdefault(r["code"], r["name"])
names = list(_u.values())
miss = [n for n in names if not hz(n)]
k("R8 진입 자리·S·A·B 전 종목 PDF 수록 · 종목 카드 차트 = 종목 수(중복 1장)", not miss and M.get("asof") == D and M.get("charts") == len(names), f"누락 {miss[:6]} · 차트 {M.get('charts')}/{len(names)}")
k("R9 표지 기준일·조건 4개(거래량·구름대·상승률·52주 전고점)·등급 정의 표기", hz(f"기준일{D}") and all(hz(x) for x in ("거래량", "구름대", "상승률", "52주전고점", "A등급", "B등급")))
NH = S.get("new_high")
nh_names = [r["name"] for m in ("KOSPI", "KOSDAQ") for r in ((NH or {}).get(m) or [])]
nn = {m: len((NH or {}).get(m) or []) for m in ("KOSPI", "KOSDAQ")}
k("R10 52주 신고가 시장별 목록 — 전 종목 PDF 수록·개수 일치(★v73)",
  isinstance(NH, dict) and not [x for x in nh_names if not hz(x)] and hz(f"52주신고가—코스피{nn['KOSPI']}종·코스닥{nn['KOSDAQ']}종")
  and hz(f"코스피52주신고가{nn['KOSPI']}종") and hz(f"코스닥52주신고가{nn['KOSDAQ']}종") and M.get("nh") == nn,
  f"코스피 {nn['KOSPI']} · 코스닥 {nn['KOSDAQ']} · 누락 {[x for x in nh_names if not hz(x)][:6]}")
SS = S.get("tierS")
_ns = S.get("n_by_mkt") or {}
k("R11 관찰 S·A·B 목록·개수·신호 태그 표기",
  isinstance(SS, list) and M.get("S") == len(SS)
  and hz(f"②관찰목록—S{len(SS)}·A{len(S.get('tierA') or [])}·B{len(S.get('tierB') or [])}")
  and all(r.get("sig") for r in SS) and hz("신호태그"),
  f"S {len(SS) if isinstance(SS, list) else None}")
EE, EPP = S.get("entry"), S.get("entry_past")
_ne = S.get("n_entry") or {}
_emiss = [r["name"] for r in (EE or []) + (EPP or []) if not hz(r["name"])]
k("R12 ① 진입 자리 — 전 종목 수록·개수·셋업명·신호일·보는 법(★v74)",
  isinstance(EE, list) and isinstance(EPP, list) and M.get("E") == len(EE) and M.get("EP") == len(EPP) and not _emiss
  and hz(f"①진입자리—{len(EE)}종(코스피{_ne.get('KOSPI', 0)}·코스닥{_ne.get('KOSDAQ', 0)})")
  and all(r.get("entry") and hz(r["entry"][0]["name"]) and hz(r["entry"][0]["date"]) for r in EE)
  and hz("보는법") and (not EE or hz("진입유효")) and (EE or hz("오늘은진입자리없음")) and all(hz(x["name"]) for x in S.get("entry_setups") or []),
  f"진입 {len(EE) if isinstance(EE, list) else None} · 지나간 {len(EPP) if isinstance(EPP, list) else None} · 누락 {_emiss[:5]}")
bad = [r for r in R if not r[1]]
for i, ok, n in R:
    print(f"  [{'✅' if ok else '❌'}] {i}" + (f"  ({n})" if n else ""))
print(f"\n════ 돌파 레이더 게이트 {len(R)-len(bad)}/{len(R)} ════")
sys.exit(1 if bad else 0)

# -*- coding: utf-8 -*-
"""
screen_plus.py — ★v74 «돌파 레이더» (코스피 시총 상위 200 + 코스닥 시총 상위 200 · 개별 종목만)

  python3 screen_plus.py D [장전|마감]   → screen.json (build.py ⑦ 페이지 · gate.py G20이 읽는다)

조건 (사용자 지정 2026-11-27):
  ① 거래량   — 최근 3거래일 모두 거래량 25만 주 이상
  ② 구름대   — ★v73(2026-12-11 사용자 지정) 아래 둘 중 하나(어느 쪽으로 걸렸는지 sig 태그로 표기)
                 [주봉 · 가장 중요한 관문] 20주선이 상승 추세(2주 연속 상승)이고
                   · 구름 위: 20주선이 주봉 구름 상단 위
                   · 구름 안: 20주선이 구름 안(상단·하단 사이) — 상승 중이라 곧 상방 이탈
                   · 구름 아래 임박: 20주선이 구름 하단 아래 3% 이내 — 상승 중이라 상향 돌파 앞둠
                 [일봉] 20일선이 일봉 구름 상단을 상승 돌파(5거래일 안) 또는 돌파 임박(상단 아래 3% 이내·20일선 상승 중) — v69 규칙 유지
  ★ 핵심(S) — ★v73 백테스트 채택(2개월 보유 후보): ① + 20주선이 주봉 구름 상단을 «최근 4주 안에» 아래(또는 구름 안)→위로 돌파
                 + 20주선 상승(관문 통과) + 20일선 상승(5거래일 전보다 높음)·종가 ≥ 20일선. A·B와 별도 목록(겹치면 함께 표기).
  신호 태그   — 20주선 구름 돌파(4주) · 20주선 구름 위/안/아래 임박 · 20일선 구름 돌파/임박 · 주요 이평선 돌파 · 52주 신고가 ·
                 전고점 임박/돌파 · 상승률. 등급과 별개로 전부 표기(지표를 지우지 않는다).
  주요 이평선 돌파(★v73 사용자 지정) — 이번 봉(일봉 = 기준일 봉 · 주봉 = 이번 주 봉)이 이평선을 아래→위로 뚫고 마감:
                 직전 봉 종가 또는 이번 봉 시가가 이평선 아래 · 이번 봉 종가가 이평선 위. 경과일 창 없음(이번 봉만).
                 1순위 20일선(일봉)·20주선(주봉) · 2순위 60일선(일봉)·60주선(주봉).
  ⑤ 52주 신고가(별도 목록·등급 무관) — 기준일 고가가 직전 52주(달력, 당일 제외) 고가 최고치를 넘어선 종목.
                 52주 이력이 안 되는 신규 상장 종목은 제외. 시장별(코스피·코스닥)로 따로 싣는다.
  ③ 상승률   — 전달 대비(21거래일 전 종가) +15% 이상  또는  전주 대비(5거래일 전 종가) +8% 이상
  ④ 전고점   — 전고점 = 최근 52주(달력) 고가 최고치(최근 5거래일 제외) — ★v69.1 사용자 지정
                 · 돌파 임박: 종가가 전고점 아래 5% 이내
                 · 돌파 직후: 최근 3거래일 안에 처음 넘어섬
  등급  A = ①②③④ 모두 · B = ① + (②③④ 중 2개). ①은 유동성 필터라 필수.

데이터 경로(★v69 고정 — yf_adapter.kr_daily):
  1차 야후 v8(.KS/.KQ, 2년 일봉) → 실패 시 FinanceDataReader(네이버) 일봉
  판정 봉: D 세션이 끝났으면 D까지(장전 회차 D = 직전 세션 = data.asof), 아직 안 끝났으면 D 전날까지.
  최신 세션 봉은 다음 시세 API의 정규장 종가(regularTradePrice)와 대조: 다르면 다음 값으로 정정,
  야후에 그 봉이 없으면 다음 값으로 추가. (KRX 시세표 fdr.StockListing은 시총 순위에만 — 가격은 장중 스냅샷)
  두 소스 모두 실패한 종목 = «조회 실패» → G20 탈락(재실행: python3 screen_plus.py D).
"""
import sys, os, json, time, re, datetime as dt
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from lib_ind import ichimoku_raw, cloud_at_today

TOP_N = 200
VOL_MIN = 250_000
GAP_CLOUD = 0.03
R1M, R1W = 0.15, 0.08
HI_WEEKS, HI_SKIP, HI_NEAR, HI_MIN = 52, 5, 0.05, 60   # ★v69.1 전고점 = 최근 52주(달력) 고가 최고치 · 최근 5거래일 제외
CROSS_D, CROSS_W = 5, 2
XW_N = 4                 # ★v73 핵심(S) — 20주선 구름 상단 상향 돌파 후 경과 주 상한
W_UP = 2                 # ★v73 20주선 상승 추세 = 최근 2주 연속 상승(주봉 MA가 2번 연속 직전 주보다 높음)
UNIV_CACHE = os.path.join(HERE, "screen_universe.json")
OUT = os.path.join(HERE, "screen.json")
try:
    from zoneinfo import ZoneInfo
    _KST = ZoneInfo("Asia/Seoul")
except Exception:
    _KST = dt.timezone(dt.timedelta(hours=9))

COND_TXT = {
    "c1": f"최근 3거래일 모두 거래량 {VOL_MIN:,}주 이상",
    "c2": f"[주봉·관문] 20주선 상승 추세({W_UP}주 연속)이면서 주봉 구름 위·구름 안·구름 하단 아래 {GAP_CLOUD:.0%} 이내 중 하나 "
          f"또는 [일봉] 20일선이 일봉 구름 상단을 상승 돌파({CROSS_D}거래일 안)·돌파 임박(상단 아래 {GAP_CLOUD:.0%} 이내·20일선 상승 중)",
    "c3": f"전달 대비(21거래일 전) +{R1M:.0%} 이상 또는 전주 대비(5거래일 전) +{R1W:.0%} 이상",
    "c4": f"전고점(최근 {HI_WEEKS}주 고가 최고치, 최근 {HI_SKIP}거래일 제외) 아래 {HI_NEAR:.0%} 이내(돌파 임박) 또는 최근 3거래일 안 첫 돌파",
}
CORE_TXT = (f"① + 20주선이 주봉 구름 상단을 최근 {XW_N}주 안에 상향 돌파 + 20주선 상승 + 20일선 상승·종가 ≥ 20일선 "
            f"(백테스트: 2개월 보유 후보 — 백테스트 쪽 참조)")
MA_X_TXT = ("이번 봉(일봉 = 기준일 봉 · 주봉 = 이번 주 봉)이 이평선을 아래에서 위로 뚫고 마감 — 직전 봉 종가 또는 이번 봉 시가가 이평선 아래이고 "
            "이번 봉 종가가 이평선 위. 1순위 20일선(일봉)·20주선(주봉) · 2순위 60일선(일봉)·60주선(주봉)")
MA_X_LIST = (("일봉", 20), ("주봉", 20), ("일봉", 60), ("주봉", 60))     # ★v73 사용자 지정 2026-12-11 — 표기 순서 = 우선순위
NH_TXT = f"기준일 고가가 직전 {HI_WEEKS}주(달력·당일 제외) 고가 최고치를 넘어선 종목 — 등급과 별개 · {HI_WEEKS}주 이력 없는 신규 상장 제외"


# ════════════════════════════════════════════════════════════
# 1) 유니버스 — KRX 종목 시세표(시총 순) · 7일 캐시 폴백
# ════════════════════════════════════════════════════════════
LISTING_LOG = []          # ★2026-12-04 시총 소스·교차검증 기록(§8·로그용)


def _expected_asof():
    """시총 기준일 = 데이터 기준일 D(직전 완료 세션). run_collect가 YF_ASOF를 내보낸다."""
    d = os.environ.get("YF_ASOF")
    if d:
        return d
    try:
        import subprocess
        return subprocess.run([sys.executable, os.path.join(HERE, "asof.py"), "마감"], capture_output=True,
                              text=True, timeout=30).stdout.strip().splitlines()[-1]
    except Exception:
        return None


def _get_json(url, headers, tries=3):
    import requests
    for i in range(tries):
        try:
            r = requests.get(url, headers=headers, timeout=20)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(1 + i)
    return None


def _pages(urls, headers):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(lambda u: _get_json(u, headers), urls))


def _daum_marcap(mkt):
    """다음 금융 시가총액 순위 — 전 종목(ETF 포함) · baseDate(시총 기준 세션)를 명시해 준다."""
    H = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/domestic/marketcap"}
    u = lambda p: (f"https://finance.daum.net/api/trend/market_capitalization?page={p}&perPage=200"
                   f"&fieldName=marketCap&order=desc&market={mkt}&pagination=true")
    first = _get_json(u(1), H)
    if not first or not first.get("data"):
        return None
    pages = min(int(first.get("totalPages") or 1), 30)
    js = [first] + _pages([u(p) for p in range(2, pages + 1)], H)
    if any(not j or not j.get("data") for j in js):
        return None
    rows = [{"Code": str(r["symbolCode"]).lstrip("A").zfill(6), "Name": str(r["name"]),
             "Marcap": float(r["marketCap"]), "Stocks": float(r.get("listedShareCount") or 0),
             "baseDate": str(r.get("baseDate"))} for j in js for r in j["data"]]
    return pd.DataFrame(rows).drop_duplicates("Code") if rows else None


def _naver_session(local_date, status):
    """네이버 시세가 가리키는 세션: 장 시작 전(PREOPEN)에는 localTradedAt이 오늘이지만 가격은 직전 세션 종가다."""
    try:
        import asof as _A
        d = dt.date.fromisoformat(local_date)
        if status == "PREOPEN" or not _A.is_trading(d):
            return _A.prev_trading(d).isoformat() if status == "PREOPEN" else local_date
        return local_date
    except Exception:
        return local_date


def _naver_marcap(mkt):
    """네이버 증권 시가총액 순위 — 시총 = 직전 정규장 종가(closePrice) × 상장주식수. 개별 주식만(ETF·ETN 제외)."""
    H = {"User-Agent": "Mozilla/5.0"}
    u = lambda p: f"https://m.stock.naver.com/api/stocks/marketValue/{mkt}?page={p}&pageSize=100"
    first = _get_json(u(1), H)
    if not first or not first.get("stocks"):
        return None
    pages = min(-(-int(first.get("totalCount") or 100) // 100), 40)
    js = [first] + _pages([u(p) for p in range(2, pages + 1)], H)
    if any(not j or "stocks" not in j for j in js):
        return None
    rows = []
    for j in js:
        for r in j["stocks"]:
            if r.get("stockEndType") != "stock":
                continue
            try:
                ld = str(r.get("localTradedAt", ""))[:10]
                st = str(r.get("marketStatus", ""))
                rows.append({"Code": str(r["itemCode"]).zfill(6), "Name": str(r["stockName"]),
                             "Marcap": float(r["marketValueRaw"]), "Close": float(r["closePriceRaw"]),
                             "sess": _naver_session(ld, st)})
            except Exception:
                continue
    return pd.DataFrame(rows).drop_duplicates("Code") if rows else None


def _fdr_listing(mkt):
    """KRX 시세표(FDR) — 관리·투자주의환기 구분(Dept)·거래량 보조용. 장 시작 전에는 시총·가격이 비어 있다."""
    import FinanceDataReader as fdr
    for i in range(3):
        try:
            d = fdr.StockListing(mkt)
            if d is not None and len(d) > 500:
                return d
        except Exception:
            pass
        time.sleep(2 + i)
    return None


def _listing(mkt):
    """★2026-12-04 시총 순위 정본 = «기준일 D 시가총액» 실측(지난 스냅샷 대체 금지).
      1차 다음(baseDate = D 확인) × 2차 네이버(D 종가 × 상장주식수) 교차검증 → 두 소스가 맞아야 쓴다.
      KRX 시세표(FDR)는 시총이 채워져 있고 다른 소스가 모두 실패할 때만 쓰며, Dept(관리 표시)는 항상 병합한다.
      → DataFrame[Code, Name, Marcap, Stocks, Dept?, Volume?]"""
    D = _expected_asof()
    cache = os.path.join(HERE, f"_listing_{mkt}_{D}.pkl")
    if D and os.path.exists(cache):                            # 같은 기준일 D의 실측 결과만 재사용(회차 안 중복 조회 방지)
        try:
            out = pd.read_pickle(cache)
            if out.attrs.get("asof") == D:
                LISTING_LOG.append(f"{mkt} 시총: {out.attrs.get('source')}")
                return out
        except Exception:
            pass
    dm, nv, fl = _daum_marcap(mkt), _naver_marcap(mkt), _fdr_listing(mkt)
    nv_note, nv_codes = "", (set(nv["Code"]) if nv is not None else None)   # 네이버 = 개별 주식 코드 목록(ETF 제외)
    if nv is not None and D:
        ss = sorted(set(nv["sess"]))
        if ss != [D]:
            nv_note = f"네이버 세션 {ss} ≠ 기준일 {D} — 네이버 대조 제외 · "
            nv = None
    stock_codes = nv_codes if nv_codes and len(nv_codes) > 500 else (
        set(fl["Code"].astype(str).str.zfill(6)) if fl is not None else None)
    if dm is not None and stock_codes:                         # 다음 목록엔 ETF·ETN이 섞여 있다 → 개별 주식만
        dm = dm[dm["Code"].isin(stock_codes)].reset_index(drop=True)
    out, note = None, nv_note
    if dm is not None and len(dm) > 500:
        bd = sorted(set(dm["baseDate"]))
        if D and bd != [D]:
            note += f"다음 baseDate {bd} ≠ 기준일 {D} — 다음 시총 사용 안 함 · "
            dm = None
    # ★v72 KRX Open API(한국거래소 공식, 기준일 D 확정치) — 게시돼 있으면 1순위, 다음·네이버는 대조
    kx = None
    try:
        import krx_api
        t = krx_api.stock_table(D, mkt) if D else None
        if t:
            kx = pd.DataFrame([{"Code": c, "Name": v["name"], "Marcap": v["marcap"], "Stocks": v["shares"]}
                               for c, v in t.items() if v.get("marcap")])   # 거래량은 넣지 않는다(하루치로 사전 거르기 하면 후보가 빠진다)
    except Exception:
        kx = None

    def _agree(a, b):
        # ★v72.2 허용오차 1% → 5%: 네이버 closePrice는 장 마감 후 넥스트레이드(NXT) 시간외 가격이라 KRX 정규장 종가와
        #   1~4% 다를 수 있다(2026-12-04 실측: 코스피 1% 이내 70.8% · 5% 이내 99.8% / 코스닥 60.5% · 98.6%, 상위 200 겹침 99.5%·100%).
        #   1%로 두면 정상인 KRX 공식 시총이 «불일치»로 버려지고 FDR(평일 아침엔 공란)로 떨어진다.
        m = a[["Code", "Marcap"]].merge(b[["Code", "Marcap"]].rename(columns={"Marcap": "M2"}), on="Code", how="inner")
        return (float(((m["Marcap"] - m["M2"]).abs() <= m["M2"].abs() * 0.05).mean()) if len(m) else 0.0), len(m)

    srcs = [(n, s) for n, s in (("KRX 공식", kx), (f"다음(baseDate {D})", dm), ("네이버", nv)) if s is not None and len(s) > 500]
    if srcs:
        checks = [(n2, *_agree(srcs[0][1], s2)) for n2, s2 in srcs[1:]]
        ok = [c for c in checks if c[1] >= 0.90]
        if checks and not ok and len(srcs) >= 3 and _agree(srcs[1][1], srcs[2][1])[0] >= 0.90:
            srcs = srcs[1:]                                    # 1순위만 홀로 다르면 나머지 둘(서로 일치)을 쓴다
            checks = [(srcs[1][0], *_agree(srcs[0][1], srcs[1][1]))]
            ok = checks
            note += "KRX가 다음·네이버와 불일치 → 다음·네이버 채택 · "
        if checks and not ok:
            note += f"{srcs[0][0]} 시총이 대조 소스와 불일치({', '.join(f'{c[0]} {c[1]:.1%}' for c in checks)}) — 사용 안 함"
        else:
            out = srcs[0][1].drop(columns=[c for c in ("baseDate", "Close", "sess") if c in srcs[0][1].columns])
            note += (f"{srcs[0][0]} 시총 · 대조 " + ", ".join(f"{c[0]} 일치 {c[1]:.1%}({c[2]}종)" for c in checks)
                     if checks else f"{srcs[0][0]} 단독(대조 소스 실패)")
    if out is None and fl is not None and pd.to_numeric(fl.get("Marcap"), errors="coerce").notna().sum() > 500:
        out, note = fl, (note + " → " if note else "") + "KRX 시세표(FDR) 폴백"
        fl = None
    if out is None:
        LISTING_LOG.append(f"{mkt} 시총 조회 실패({note or '모든 소스 실패'})")
        print(f"[listing] {mkt} 시총 조회 실패 — {note}", file=sys.stderr)
        return None
    if fl is not None:                                         # 관리·투자주의환기 표시 · 거래량(채워진 경우만)
        fl = fl.copy()
        fl["Code"] = fl["Code"].astype(str).str.zfill(6)
        keep = ["Code"] + [c for c in ("Dept", "MarketId") if c in fl.columns]
        # ★v72 시세표 거래량(장중 스냅샷·다른 날 값일 수 있음)으로 사전 거르기 하지 않는다 — 넓은 풀은 20일 평균으로만 판정
        out = out.merge(fl[keep], on="Code", how="left")
    out.attrs["source"] = note
    out.attrs["asof"] = D
    try:
        out.to_pickle(cache + ".tmp"); os.replace(cache + ".tmp", cache)   # 원자적 쓰기(병렬 프로세스)
    except Exception:
        pass
    LISTING_LOG.append(f"{mkt} 시총: {note}")
    print(f"[listing] {mkt} {len(out)}종 — {note}", file=sys.stderr)
    return out


def _clean(d):
    d = d.copy()
    d["Code"] = d["Code"].astype(str).str.zfill(6)
    nm = d["Name"].astype(str)
    bad = (d["Code"].str[-1] != "0") | nm.str.contains(r"(?:우$|우B$|[0-9]우$|우선주|스팩|리츠|SPAC)", regex=True, na=False)
    if "Dept" in d.columns:
        bad |= d["Dept"].astype(str).str.contains("SPAC", na=False)
    d = d[~bad].dropna(subset=["Marcap"])
    return d.sort_values("Marcap", ascending=False)


def universe(log):
    out = {}
    for mkt, sfx in (("KOSPI", ".KS"), ("KOSDAQ", ".KQ")):
        d = _listing(mkt)
        if d is None:
            continue
        d = _clean(d).head(TOP_N)
        out[mkt] = [{"name": str(r["Name"]), "code": r["Code"], "sym": r["Code"] + sfx,
                     "marcap": float(r["Marcap"])} for _, r in d.iterrows()]
        if not out[mkt]:
            out.pop(mkt)
            continue
        log.append(f"{mkt} 시총 상위 {len(out[mkt])}종(컷 {out[mkt][-1]['marcap']/1e12:.2f}조) — {d.attrs.get('source') or '시총 실측'}")
    if len(out) == 2:
        json.dump({"date": dt.date.today().isoformat(), "u": out}, open(UNIV_CACHE, "w"), ensure_ascii=False)
        return out, "krx"
    if os.path.exists(UNIV_CACHE):
        c = json.load(open(UNIV_CACHE))
        age = (dt.date.today() - dt.date.fromisoformat(c["date"])).days
        if age <= 7:
            for k in ("KOSPI", "KOSDAQ"):
                out.setdefault(k, c["u"][k])
            log.append(f"KRX 시세표 일부 실패 → 유니버스 캐시({c['date']}, {age}일) 사용")
            return out, "cache"
    raise RuntimeError("유니버스 조회 실패 — KRX 시세표·캐시 모두 없음")


# ════════════════════════════════════════════════════════════
# 2) 조건식 — 라이브·백테스트가 같은 함수를 쓴다(backtest/screen_backtest.py)
# ════════════════════════════════════════════════════════════
def _cloud_state(ma, ctop, ncross, slope_n):
    ok = ma.notna() & ctop.notna()
    above = ok & (ma > ctop)
    below = (ok & (ma <= ctop)).astype(float)
    cross = above & (below.shift(1).rolling(ncross, min_periods=1).max() > 0)
    gap = (ctop - ma) / ctop
    near = ok & (ma <= ctop) & (gap <= GAP_CLOUD) & (ma > ma.shift(slope_n))
    st = pd.Series("", index=ma.index, dtype=object)
    st[near] = "임박"
    st[cross] = "돌파"
    return st, gap


def _w_trend(ma, ctop, cbot):
    """★v73 20주선 «좋은 차트» 판정 — 상승 추세 + (구름 위 | 구름 안 | 구름 하단 아래 GAP_CLOUD 이내)."""
    ok = ma.notna() & ctop.notna() & cbot.notna()
    up = pd.Series(True, index=ma.index)
    for k in range(W_UP):
        up &= ma.shift(k) > ma.shift(k + 1)
    up &= ok
    gap_bot = (cbot - ma) / cbot
    st = pd.Series("", index=ma.index, dtype=object)
    st[up & (ma < cbot) & (gap_bot <= GAP_CLOUD)] = "구름 아래 임박"
    st[up & (ma >= cbot) & (ma <= ctop)] = "구름 안"
    st[up & (ma > ctop)] = "구름 위"
    return st, gap_bot


def new_high52(h):
    """★v73 각 날짜 t의 52주 신고가 여부 — 고가 > [t − 52주, t − 1거래일] 고가 최고치. 52주 이력 없으면 False."""
    idx = pd.DatetimeIndex(h.index)
    v = h.to_numpy(dtype=float)
    lb = idx - pd.Timedelta(weeks=HI_WEEKS)
    start = idx.searchsorted(lb, side="left")
    prev = np.full(len(v), np.nan)
    for t in range(1, len(v)):
        if idx[0] <= lb[t] and t > start[t]:
            prev[t] = np.nanmax(v[start[t]:t])
    prev = pd.Series(prev, index=h.index)
    return prev.notna() & (h > prev), prev


def prior_high(h):
    """각 날짜 t의 전고점 = [t − 52주, t − 5거래일] 구간 고가 최고치(달력 52주). 이력이 HI_MIN봉 미만이면 NaN."""
    idx = pd.DatetimeIndex(h.index)
    v = h.to_numpy(dtype=float)
    start = idx.searchsorted(idx - pd.Timedelta(weeks=HI_WEEKS), side="left")
    out = np.full(len(v), np.nan)
    for t in range(len(v)):
        e = t - HI_SKIP + 1
        if t + 1 >= HI_MIN and e > start[t]:
            out[t] = np.nanmax(v[start[t]:e])
    return pd.Series(out, index=h.index)


def _ma_break(o, c, ma):
    """★v73 이번 봉이 이평선을 아래→위로 뚫고 마감(직전 종가 또는 시가 ≤ 이평 · 종가 > 이평)."""
    return ma.notna() & (c > ma) & ((c.shift(1) <= ma.shift(1)) | (o <= ma))


def daily_frame(df):
    """일봉 → 조건 컬럼 DataFrame(각 행 = 그 날 종가 기준 판정)."""
    c, h, v = df["Close"].astype(float), df["High"].astype(float), df["Volume"].astype(float)
    ma20 = c.rolling(20).mean()
    _, _, sa, sb = ichimoku_raw(df)
    a, b = cloud_at_today(sa, sb)
    ctop = pd.concat([a, b], axis=1).max(axis=1, skipna=False)
    st_d, gap_d = _cloud_state(ma20, ctop, CROSS_D, 5)
    r1m = c / c.shift(21) - 1
    r1w = c / c.shift(5) - 1
    hi = prior_high(h)
    near_hi = hi.notna() & (c < hi) & (c >= hi * (1 - HI_NEAR))
    brk_hi = hi.notna() & (c >= hi) & (c.shift(3) < hi)
    st_h = pd.Series("", index=c.index, dtype=object)
    st_h[near_hi] = "임박"
    st_h[brk_hi] = "돌파 직후"
    vol3 = v.rolling(3).min()
    nh, hi52 = new_high52(h)
    ma60, ma120 = c.rolling(60).mean(), c.rolling(120).mean()
    allma = (c > ma20) & (c > ma60) & (c > ma120) & ma120.notna()
    o = df["Open"].astype(float)
    bx20, bx60 = _ma_break(o, c, ma20), _ma_break(o, c, ma60)
    return pd.DataFrame({"close": c, "high": h, "r1d": c / c.shift(1) - 1, "nh": nh, "hi52": hi52,
                         "ma60": ma60, "ma120": ma120, "allma": allma, "bx_d20": bx20, "bx_d60": bx60,
                         "up20": ma20 > ma20.shift(5), "c_gt20": c >= ma20,
                         "ma20": ma20, "ctop": ctop, "st_d": st_d, "gap_d": gap_d,
                         "r1m": r1m, "r1w": r1w, "hi": hi, "st_h": st_h, "vol3": vol3,
                         "c1": vol3 >= VOL_MIN, "c3": (r1m >= R1M) | (r1w >= R1W),
                         "c4": near_hi | brk_hi})


def weekly_frame(df):
    d = df.copy()
    idx = pd.to_datetime(d.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    d.index = idx.normalize()
    w = d.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    ma20w = w["Close"].rolling(20).mean()
    ma60w = w["Close"].rolling(60).mean()
    bxw20, bxw60 = _ma_break(w["Open"], w["Close"], ma20w), _ma_break(w["Open"], w["Close"], ma60w)   # ★v73 이번 주 봉 이평 돌파
    _, _, sa, sb = ichimoku_raw(w)
    a, b = cloud_at_today(sa, sb)
    ctop = pd.concat([a, b], axis=1).max(axis=1, skipna=False)
    cbot = pd.concat([a, b], axis=1).min(axis=1, skipna=False)
    st_w, gap_w = _cloud_state(ma20w, ctop, CROSS_W, 2)          # v69 참고 표기(판정 미사용)
    wt, gap_wb = _w_trend(ma20w, ctop, cbot)                     # ★v73 ② 주봉 관문
    aw = (ma20w > ctop) & ctop.notna()
    xw = (aw & ~aw.shift(1, fill_value=False)).rolling(XW_N, min_periods=1).max().astype(bool)   # ★v73 최근 XW_N주 안 상단 상향 돌파
    return pd.DataFrame({"ma20w": ma20w, "ctop_w": ctop, "cbot_w": cbot, "st_w": st_w, "gap_w": gap_w,
                         "wt": wt, "gap_wb": gap_wb, "xw": xw & aw, "ma60w": ma60w, "bx_w20": bxw20, "bx_w60": bxw60})



# ════════════════════════════════════════════════════════════
# 2-1) ★v74 진입 자리 — 매일 판정하는 «들어갈 자리» 셋업(사용자 지정 2026-12-11 · 백테스트 채택)
#   라이브·백테스트가 같은 함수(daily_panel · entry_triggers)를 쓴다. 주봉 값은 «그날까지 진행 중인 주봉»(미래 정보 없음).
#   트리거 = 셋업 조건이 «처음» 모두 맞은 날(돌파 신호는 최근 EV_WIN거래일 안 발생이면 유효) · 같은 셋업은 COOL거래일 쿨다운.
#   진입 유효 = 트리거 후 ENTRY_VALID거래일 안(트리거 당일 = 0일째). 백테스트 진입 = 다음 거래일 시가.
# ════════════════════════════════════════════════════════════
EV_WIN, COOL, ENTRY_VALID, PAST_DAYS = 5, 20, 2, 10     # 진입 유효 = 신호일 포함 3거래일(0·1·2일째) · 지나간 자리 = 3~10거래일 전
BIG_BODY, BIG_POS = 0.04, 0.7          # 장대양봉 = 몸통 +4% 이상 · 고가−저가 범위 상단 30% 안에서 마감
ENTRY_SETUPS = [   # key, 표시명, 별(우선순위), 돌파 신호(최근 EV_WIN일), 상태 조건(당일), 설명
    ("W_BIG", "주봉 전환 + 장대양봉", 3, ("e_xw", "e_bxd20", "bigbull"), ("ix_a60",),
     "20주선이 주봉 구름 상단을 돌파 + 일봉이 20일선을 뚫음 + 장대양봉 + 지수 60일선 위"),
    ("W_TURN", "주봉 전환", 2, ("e_xw", "e_bxd20"), ("ix_a60",),
     "20주선이 주봉 구름 상단을 돌파 + 일봉이 20일선을 뚫음 + 지수 60일선 위"),
    ("D_CLOUD", "일봉 구름 돌파", 2, ("e_cloud_c",), ("d_above", "c4"),
     "종가가 일봉 구름 상단을 돌파 + 20일선이 일봉 구름 위 + 전고점 5% 이내·돌파"),
    ("D_MA60", "일봉 60일선 돌파", 2, ("e_bxd60",), ("d_above", "c4"),
     "일봉이 60일선을 뚫음 + 20일선이 일봉 구름 위 + 전고점 5% 이내·돌파"),
    ("PULL", "돌파 후 눌림 반등", 1, ("e_pb20",), ("xw4", "d_above"),
     "20주선 구름 돌파 4주 안 + 20일선 근처까지 눌린 뒤 양봉 반등 + 20일선이 일봉 구름 위"),
]


def _x(s):
    return s & ~s.shift(1, fill_value=False)


def daily_panel(df, ix=None):
    """일별 진입 판정 패널. ix = 지수 종가 Series(같은 날짜 인덱스) — 없으면 지수 조건은 True."""
    d = df.copy()
    idx = pd.to_datetime(d.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    d.index = idx.normalize()
    o, h, l, c, v = (d[k].astype(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    P = pd.DataFrame(index=d.index)
    ma20, ma60 = c.rolling(20).mean(), c.rolling(60).mean()
    conv, base, sa, sb = ichimoku_raw(d); a, b = cloud_at_today(sa, sb)
    ctop = pd.concat([a, b], axis=1).max(axis=1, skipna=False); cbot = pd.concat([a, b], axis=1).min(axis=1, skipna=False)
    upd = ma20 > ma20.shift(5)
    P["c1"] = v.rolling(3).min() >= VOL_MIN
    P["d_above"] = ma20 > ctop
    P["e_cloud_c"] = _x((c > ctop) & ctop.notna())
    P["e_d20cloud"] = _x((ma20 > ctop) & ctop.notna())
    P["e_bxd20"] = _ma_break(o, c, ma20); P["e_bxd60"] = _ma_break(o, c, ma60)
    hi = prior_high(h); P["c4"] = hi.notna() & (c >= hi * (1 - HI_NEAR))
    rng = (h - l).replace(0, np.nan)
    P["bigbull"] = (c > o) & ((c - o) / o >= BIG_BODY) & ((c - l) / rng >= BIG_POS)
    ema12, ema26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26; P["e_macd"] = _x(macd > macd.ewm(span=9, adjust=False).mean())
    touch20 = ((l <= ma20 * 1.02) & (c >= ma20 * 0.97)).rolling(3, min_periods=1).max().astype(bool)
    P["e_pb20"] = _x(touch20 & (c > o) & (c > c.shift(1)) & upd & (c >= ma20))
    # 주봉(진행 중)
    wk = d.index.to_period("W-FRI")
    W = d.resample("W-FRI").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna(subset=["Close"])
    W.index = W.index.to_period("W-FRI")
    wc = W["Close"]; m20c = wc.rolling(20).mean()
    _, _, wsa, wsb = ichimoku_raw(W); wa, wb = cloud_at_today(wsa, wsb)
    wtop = pd.concat([wa, wb], axis=1).max(axis=1, skipna=False)
    mp = lambda q: pd.Series(q.reindex(wk).to_numpy(), index=d.index)
    S19 = mp(wc.rolling(19).sum().shift(1)); ma20w = (S19 + c) / 20; ct = mp(wtop)
    awc = m20c > wtop; crossc = awc & ~awc.shift(1, fill_value=False)
    prev_aw = mp(awc.shift(1)).fillna(False).astype(bool)
    rec = mp(crossc.shift(1).rolling(XW_N - 1, min_periods=1).max()).fillna(0).astype(bool)
    aw = (ma20w > ct) & ct.notna()
    P["e_xw"] = _x(aw & ~prev_aw)
    P["xw4"] = aw & (~prev_aw | rec)
    if ix is not None:
        ixc = ix.reindex(d.index).ffill()
        P["ix_a60"] = (ixc > ixc.rolling(60).mean()).fillna(False)
    else:
        P["ix_a60"] = True
    return P


def entry_triggers(P):
    """셋업별 트리거(bool Series) — 조건이 처음 모두 맞은 날 · COOL거래일 쿨다운."""
    out = {}
    for key, _, _, evs, sts, _ in ENTRY_SETUPS:
        cond = P["c1"].copy()
        for e in evs:
            cond &= P[e].rolling(EV_WIN, min_periods=1).max().astype(bool)
        for st in sts:
            cond &= P[st].fillna(False).astype(bool)
        cs = cond.astype(int).cumsum()
        prev = cs.shift(1, fill_value=0) - cs.shift(COOL + 1, fill_value=0)
        out[key] = cond & (prev == 0)
    return out


def entry_eval(df, ix=None):
    """마지막 봉 기준 진입 자리 — 트리거가 최근 ENTRY_VALID+1거래일 안이면 진입 유효."""
    P = daily_panel(df, ix)
    T = entry_triggers(P)
    n = len(P); hits, past = [], []
    for key, name, star, _, _, desc in ENTRY_SETUPS:
        t = T[key].to_numpy()
        pos = np.where(t)[0]
        if not len(pos):
            continue
        k = int(pos[-1]); day = int(n - 1 - k)
        h = {"key": key, "name": name, "star": star, "desc": desc, "day": day,
             "date": P.index[k].strftime("%Y-%m-%d"), "trig_close": float(df["Close"].iloc[k])}
        if day <= ENTRY_VALID:
            hits.append(h)
        elif day <= PAST_DAYS:
            past.append(h)
    last = P.iloc[-1]
    recent = lambda col: bool(P[col].iloc[-EV_WIN:].any())
    extra = {"bigbull": bool(last["bigbull"]), "bigbull5": recent("bigbull"), "macd_gc5": recent("e_macd"),
             "pb20": bool(P["e_pb20"].iloc[-ENTRY_VALID - 1:].any())}
    hits.sort(key=lambda h: (-h["star"], h["day"])); past.sort(key=lambda h: (-h["star"], h["day"]))
    extra["entry_past"] = past
    return hits, extra


def evaluate(df, ix=None):
    """마지막 봉 기준 판정 dict."""
    if df is None or len(df) < 30:
        return None
    f = daily_frame(df).iloc[-1]
    w = weekly_frame(df)
    wl = w.iloc[-1] if len(w) else None
    st_w = (wl["st_w"] if wl is not None else "") or ""
    wt = (wl["wt"] if wl is not None else "") or ""
    xw = bool(wl["xw"]) if wl is not None else False
    c2 = bool(wt or f["st_d"])                                    # ★v73 [주봉 관문] 20주선 or [일봉] 20일선 구름 돌파·임박
    r = {"close": float(f["close"]), "ma20": _f(f["ma20"]), "above20": bool(pd.notna(f["ma20"]) and f["close"] > f["ma20"]),
         "ctop_d": _f(f["ctop"]), "st_d": f["st_d"] or "", "gap_d": _f(f["gap_d"]),
         "ma20w": _f(wl["ma20w"]) if wl is not None else None, "ctop_w": _f(wl["ctop_w"]) if wl is not None else None,
         "st_w": st_w, "gap_w": _f(wl["gap_w"]) if wl is not None else None,
         "wt": wt, "cbot_w": _f(wl["cbot_w"]) if wl is not None else None, "gap_wb": _f(wl["gap_wb"]) if wl is not None else None,
         "nh": bool(f["nh"]), "hi52": _f(f["hi52"]), "high": _f(f["high"]), "r1d": _f(f["r1d"]),
         "xw": xw, "bx_d20": bool(f["bx_d20"]), "bx_d60": bool(f["bx_d60"]),
         "bx_w20": bool(wl["bx_w20"]) if wl is not None else False, "bx_w60": bool(wl["bx_w60"]) if wl is not None else False,
         "ma60w": _f(wl["ma60w"]) if wl is not None else None, "allma": bool(f["allma"]), "up20": bool(f["up20"]), "c_gt20": bool(f["c_gt20"]),
         "ma60": _f(f["ma60"]), "ma120": _f(f["ma120"]),
         "r1m": _f(f["r1m"]), "r1w": _f(f["r1w"]), "hi": _f(f["hi"]), "st_h": f["st_h"] or "",
         "gap_hi": _f(f["close"] / f["hi"] - 1) if pd.notna(f["hi"]) else None,
         "vol3": _f(f["vol3"]), "bars": int(len(df)),
         "c1": bool(f["c1"]), "c2": c2, "c3": bool(f["c3"]), "c4": bool(f["c4"])}
    r["n"] = sum(r[k] for k in ("c1", "c2", "c3", "c4"))
    r["tier"] = "A" if r["n"] == 4 else ("B" if r["c1"] and r["n"] == 3 else "")
    r["core"] = bool(r["c1"] and xw and wt and r["up20"] and r["c_gt20"])          # ★v73 핵심(S)
    try:
        hits, extra = entry_eval(df, ix)
    except Exception as ex:                         # 이력 부족 등 — 진입 판정만 생략
        hits, extra = [], {}
    r.update(extra)
    r["entry"] = hits
    r["tags"] = tags(r)
    r["sig"] = [x["t"] for x in r["tags"]]
    r["nsig"] = len(r["sig"])
    r["hist_short"] = len(df) < 130
    return r


TAG_CAT = {"w": "주봉 추세", "d": "일봉 돌파", "h": "고점·신고가", "m": "캔들·모멘텀", "p": "눌림목"}


def tags(r):
    """★v74 신호 태그(구조화) — cat: w 주봉 · d 일봉 · h 고점 · m 캔들/모멘텀 · p 눌림목 / top: 1순위(20일선·20주선 한 번에 돌파·20주선 구름 돌파)."""
    # (분류, 문구, 1순위, 종류) — 종류 e = 돌파·이벤트(색 채움 = «방금 일어난 일») / s = 상태(테두리 = «지금 위치»)
    t = []
    if r.get("xw"): t.append(("w", "20주선 구름 돌파", True, "e"))
    elif r.get("wt"): t.append(("w", "20주선 " + r["wt"], False, "s"))
    if r.get("bx_w20"): t.append(("w", "주봉 20주선 돌파", True, "e"))
    if r.get("bx_w60"): t.append(("w", "주봉 60주선 돌파", False, "e"))
    if r.get("st_d"): t.append(("d", "20일선 구름 " + r["st_d"], False, "e" if r["st_d"] == "돌파" else "s"))
    if r.get("bx_d20"): t.append(("d", "일봉 20일선 돌파", True, "e"))
    if r.get("bx_d60"): t.append(("d", "일봉 60일선 돌파", False, "e"))
    if r.get("nh"): t.append(("h", "52주 신고가", False, "e"))
    elif r.get("st_h"): t.append(("h", "전고점 " + r["st_h"], False, "e" if r["st_h"] == "돌파 직후" else "s"))
    if r.get("bigbull"): t.append(("m", "장대양봉", True, "e"))
    elif r.get("bigbull5"): t.append(("m", "장대양봉(5일 내)", False, "s"))
    if r.get("macd_gc5"): t.append(("m", "MACD 골든크로스", False, "e"))
    if r.get("c3"): t.append(("m", "상승률", False, "s"))
    if r.get("pb20"): t.append(("p", "20일선 눌림 반등", False, "e"))
    return [{"cat": a, "t": b, "top": c, "kind": k} for a, b, c, k in t]


def signals(r):
    """태그 텍스트 목록(하위 호환 — screen_html·게이트)."""
    return [x["t"] for x in tags(r)]


def _f(x):
    try:
        x = float(x)
        return None if np.isnan(x) else x
    except Exception:
        return None


# ════════════════════════════════════════════════════════════
# 3) 실행
# ════════════════════════════════════════════════════════════
def _cut_date(D, mode):
    """판정에 쓰는 마지막 봉 날짜 상한. D 세션이 끝났으면(D 다음 날 이후 또는 D 15:40 KST 이후) D까지,
    아직 안 끝났으면(장전 회차에 D = 오늘을 넘긴 경우) D 전날까지. 브리핑 데이터 기준일(data.asof)과 같아진다."""
    now = dt.datetime.now(_KST)
    today = now.strftime("%Y-%m-%d")
    if today > D or (today == D and now.time() >= dt.time(15, 40)):
        return D, True
    return (dt.date.fromisoformat(D) - dt.timedelta(days=1)).isoformat(), False


def _prev_session(D):
    import asof as _A
    d = dt.date.fromisoformat(D) - dt.timedelta(days=1)
    while not _A.is_trading(d):
        d -= dt.timedelta(days=1)
    return d.isoformat()


def run(D, mode):
    import yf_adapter as Y
    log = []
    U, usrc = universe(log)
    cut, incl_D = _cut_date(D, mode)
    items = [(m, x) for m in ("KOSPI", "KOSDAQ") for x in U.get(m, [])]
    sess = D if incl_D else _prev_session(D)          # KRX 시세표가 가리키는 세션(대조 대상 봉)
    now = dt.datetime.now(_KST)
    _intraday = now.strftime("%Y-%m-%d") == sess and dt.time(8, 0) <= now.time() < dt.time(15, 40)
    chk_ok = not _intraday and now.strftime("%Y-%m-%d") >= sess
    Q = {}
    if chk_ok:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(12) as ex:
            Q = dict(zip([x["code"] for _, x in items], ex.map(Y.daum_regular, [x["code"] for _, x in items])))
        _ps = {}
        for q in Q.values():
            if q and q["date"] > sess:
                q["prev_session"] = _ps.setdefault(q["date"], _prev_session(q["date"]))
        log.append(f"최신 세션 {sess} 정규장 종가 대조 — 다음 시세 {sum(1 for v in Q.values() if v)}/{len(items)}종 응답")
    else:
        log.append("정규장 종가 대조 생략(장중)")
    Y.prefetch_many([(x["sym"], "2y", "1d") for _, x in items])
    IXS = {}
    for m_, s_ in (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11")):       # ★v74 진입 자리 «지수 60일선 위» 판정용
        try:
            q = Y._tz_naive(Y._chart_raw(s_, "2y", "1d")); q.index = pd.to_datetime(q.index).normalize()
            IXS[m_] = q["Close"].astype(float)[q.index <= pd.Timestamp(cut)]
        except Exception:
            IXS[m_] = None
    if any(v is None for v in IXS.values()):
        log.append("⚠ 지수 시세 실패 — 진입 자리 «지수 60일선 위» 조건을 통과로 처리")
    src = {"yahoo": 0, "naver": 0, "fix": 0, "add": 0, "agree": 0, "skip": 0}
    rows, fail, short = [], [], []
    last_dates = {}
    for m, x in items:
        df, how = Y.kr_daily(x["sym"], cut=cut)
        if df is None or df.empty:
            fail.append(f"{x['name']}({x['code']})"); continue
        src[how] += 1
        # 최신 세션 KRX 대조 — 장전: 시세표 = 직전 세션 · 마감(15:40 이후): 시세표 = D
        if chk_ok:
            df, fx = Y.regular_reconcile(df, Q.get(x["code"]), sess)
            src[fx or "agree"] += 1
        last_dates[df.index[-1].strftime("%Y-%m-%d")] = last_dates.get(df.index[-1].strftime("%Y-%m-%d"), 0) + 1
        e = evaluate(df, IXS.get(m))
        if e is None:
            short.append(x["name"]); continue
        e.update({"name": x["name"], "code": x["code"], "mkt": m, "marcap": x["marcap"],
                  "last": df.index[-1].strftime("%Y-%m-%d")})
        rows.append(e)
    bars_through = max(last_dates, key=lambda k: (last_dates[k], k)) if last_dates else None
    stale = [r["name"] for r in rows if bars_through and r["last"] < bars_through]
    key = lambda r: (-r["n"], -r["nsig"], -(r["r1m"] or -9))
    S = sorted([r for r in rows if r["core"]], key=lambda r: (-r["nsig"], -(r["r1m"] or -9)))
    A = sorted([r for r in rows if r["tier"] == "A"], key=key)
    B = sorted([r for r in rows if r["tier"] == "B"], key=key)
    cnt = {k: sum(1 for r in rows if r[k]) for k in ("c1", "c2", "c3", "c4")}
    EP = sorted([r for r in rows if r.get("entry_past") and not r["entry"] and r["last"] == bars_through],
                key=lambda r: (-r["entry_past"][0]["star"], r["entry_past"][0]["day"]))      # 지나간 자리(참고)
    E = sorted([r for r in rows if r["entry"] and r["last"] == bars_through],
               key=lambda r: (-r["entry"][0]["star"], r["entry"][0]["day"], -r["nsig"], -(r["r1m"] or -9)))   # ★v74 진입 자리
    NH = {m: sorted([r for r in rows if r["nh"] and r["mkt"] == m and r["last"] == bars_through], key=lambda r: -(r["r1m"] or -9))
          for m in ("KOSPI", "KOSDAQ")}                       # ★v73 52주 신고가(등급 무관 · 시장별)
    out = {"asof": D, "mode": mode, "bars_through": bars_through, "generated": dt.datetime.now(_KST).isoformat(timespec="seconds"),
           "universe": {m: len(U.get(m, [])) for m in ("KOSPI", "KOSDAQ")}, "universe_src": usrc,
           "scanned": len(rows), "src": src, "fail": fail, "short": short, "stale": stale,
           "cond": COND_TXT, "counts": cnt, "nh_txt": NH_TXT, "new_high": NH,
           "n_nh": {m: len(NH[m]) for m in NH},
           "core_txt": CORE_TXT, "ma_x_txt": MA_X_TXT,
           "entry_setups": [{"key": k, "name": nm, "star": st, "desc": ds} for k, nm, st, _, _, ds in ENTRY_SETUPS],
           "entry_rule": {"ev_win": EV_WIN, "cool": COOL, "valid": ENTRY_VALID},
           "entry": E, "entry_past": EP, "n_entry": {m: sum(1 for r in E if r["mkt"] == m) for m in ("KOSPI", "KOSDAQ")},
           "tierS": S, "tierA": A, "tierB": B,
           "n_by_mkt": {m: {"S": sum(1 for r in S if r["mkt"] == m), "A": sum(1 for r in A if r["mkt"] == m), "B": sum(1 for r in B if r["mkt"] == m)} for m in ("KOSPI", "KOSDAQ")},
           "log": log}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"⑦ 돌파 레이더 {D}({mode}) 봉 {bars_through}까지 · 스캔 {len(rows)}/{len(items)} · "
          f"진입 자리 {len(E)}종 · 핵심 S {len(S)}종 · A {len(A)}종 · B {len(B)}종 (코스피 {out['n_by_mkt']['KOSPI']} · 코스닥 {out['n_by_mkt']['KOSDAQ']}) · "
          f"52주 신고가 코스피 {len(NH['KOSPI'])} · 코스닥 {len(NH['KOSDAQ'])} · 소스 {src} · 조회 실패 {len(fail)}" + (f" {fail[:5]}" if fail else ""))
    return out


if __name__ == "__main__":
    D = sys.argv[1] if len(sys.argv) > 1 else None
    if not D:
        sys.exit("사용법: python3 screen_plus.py YYYY-MM-DD [장전|마감]")
    mode = sys.argv[2] if len(sys.argv) > 2 else ("마감" if dt.datetime.now(_KST).time() >= dt.time(15, 40) else "장전")
    os.environ.setdefault("YF_ASOF", D)
    run(D, mode)

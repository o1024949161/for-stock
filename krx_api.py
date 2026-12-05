# -*- coding: utf-8 -*-
"""
krx_api.py — ★v72 한국거래소 KRX Open API(공식 원본) 클라이언트
  · 인증키: config.KRX_API_KEY 또는 환경변수 KRX_API_KEY (openapi.krx.co.kr 마이페이지 발급 · 서비스별 이용신청 필요)
  · 이용 조건: 비상업·개인 분석용 · 1일 10,000건 · 제3자 제공 금지 · 출처 «KRX 정보데이터» 표기
  · 데이터는 «일별 확정치»다 — 기준일 D 데이터가 아직 게시 전이면 빈 목록(→ None)을 돌려주고, 호출자는 기존 소스로 계속한다.
  · 한 번 받은 (서비스, D)는 _krx_cache/에 저장해 같은 회차 안에서 다시 부르지 않는다(키 호출량 절약).

  신청해 둔 서비스(2026-12-04 시험 통과): 지수 KOSPI·KOSDAQ 시리즈 일별시세 · 유가증권·코스닥 일별매매정보 · 선물 일별매매정보
  미신청(401): 채권(국채) — 국고채는 한국은행 ECOS로 대체
"""
import os, sys, json, time, urllib.request, urllib.parse, threading

BASE = "https://data-dbg.krx.co.kr/svc/apis"
HERE = os.path.dirname(os.path.abspath(__file__))
CDIR = os.environ.get("KRX_CACHE_DIR") or "/root/.krxcache"     # 지난 날짜의 확정치는 바뀌지 않는다 — clone 밖에 둔다
SERVICES = {
    "kospi_idx": "idx/kospi_dd_trd", "kosdaq_idx": "idx/kosdaq_dd_trd",
    "kospi_stk": "sto/stk_bydd_trd", "kosdaq_stk": "sto/ksq_bydd_trd",
    "etf": "etp/etf_bydd_trd", "fut": "drv/fut_bydd_trd",
}
LAST_ERR = {}
_LOCKS, _LK = {}, threading.Lock()
_MEMO = {}
_DENIED = set()                                    # 401/403 받은 서비스 — 이번 실행에서 다시 부르지 않는다


def key():
    k = os.environ.get("KRX_API_KEY")
    if k:
        return k.strip()
    try:
        sys.path.insert(0, HERE)
        import config
        return (getattr(config, "KRX_API_KEY", "") or "").strip()
    except Exception:
        return ""


def _num(s):
    try:
        s = str(s).replace(",", "").strip()
        return float(s) if s not in ("", "-") else None
    except Exception:
        return None


def rows(svc, D):
    """서비스 svc의 기준일 D(YYYY-MM-DD) 전체 행 → list[dict] · 키 없음/미게시/권한 없음 → None."""
    k = key()
    if svc in _DENIED:
        return None
    if not k or svc not in SERVICES:
        LAST_ERR[svc] = "인증키 없음" if not k else "알 수 없는 서비스"
        return None
    with _LK:
        lk = _LOCKS.setdefault((svc, D), threading.Lock())
    with lk:                                       # 같은 (서비스, 날짜)를 여러 스레드가 동시에 부르지 않게
        if (svc, D) in _MEMO:
            return _MEMO[(svc, D)]
        out = _rows(svc, D, k)
        _MEMO[(svc, D)] = out
        return out


def _rows(svc, D, k):
    os.makedirs(CDIR, exist_ok=True)
    cp = os.path.join(CDIR, f"{svc}_{D}.json")
    if os.path.exists(cp):
        try:
            return json.load(open(cp, encoding="utf-8"))
        except Exception:
            pass
    url = f"{BASE}/{SERVICES[svc]}?" + urllib.parse.urlencode({"basDd": D.replace("-", "")})
    last = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"AUTH_KEY": k, "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                j = json.loads(r.read())
            out = j.get("OutBlock_1") or []
            if not out:
                LAST_ERR[svc] = f"{D} 미게시(빈 응답)"
                return None
            json.dump(out, open(cp, "w", encoding="utf-8"), ensure_ascii=False)
            return out
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (401, 403):
                LAST_ERR[svc] = f"권한 없음({e.code}) — 서비스 이용신청 확인"
                _DENIED.add(svc)
                return None
        except Exception as e:
            last = str(e)[:120]
        time.sleep(1 + i)
    LAST_ERR[svc] = f"조회 실패: {last}"
    return None


def index_close(D, mkt="KOSPI"):
    """→ {'date','close','open','high','low','chg_pct'} — 코스피/코스닥/코스피 200 본지수."""
    nm = {"KOSPI": ("kospi_idx", "코스피"), "KOSDAQ": ("kosdaq_idx", "코스닥"),
          "KOSPI200": ("kospi_idx", "코스피 200")}[mkt]
    rs = rows(nm[0], D)
    if not rs:
        return None
    for r in rs:
        if str(r.get("IDX_NM", "")).strip() == nm[1]:
            c = _num(r.get("CLSPRC_IDX"))
            if not c:
                return None
            return {"date": D, "close": c, "open": _num(r.get("OPNPRC_IDX")), "high": _num(r.get("HGPRC_IDX")),
                    "low": _num(r.get("LWPRC_IDX")), "chg_pct": _num(r.get("FLUC_RT")), "src": "KRX Open API"}
    return None


_TBL = {}


def stock_table(D, mkt):
    """→ {code6: {'name','close','open','high','low','vol','marcap','shares'}} · mkt = KOSPI|KOSDAQ|ETF.
    close = 한국거래소 정규장 종가(TDD_CLSPRC) — 포털의 NXT 시간외 최종가가 아니다."""
    svc = {"KOSPI": "kospi_stk", "KOSDAQ": "kosdaq_stk", "ETF": "etf"}[mkt]
    if (svc, D) in _TBL:
        return _TBL[(svc, D)]
    rs = rows(svc, D)
    if not rs:
        _TBL[(svc, D)] = None
        return None
    out = {}
    for r in rs:
        c = _num(r.get("TDD_CLSPRC"))
        if not c:
            continue
        out[str(r.get("ISU_CD", "")).zfill(6)] = {
            "name": str(r.get("ISU_NM", "")).strip(), "close": c, "open": _num(r.get("TDD_OPNPRC")),
            "high": _num(r.get("TDD_HGPRC")), "low": _num(r.get("TDD_LWPRC")), "vol": _num(r.get("ACC_TRDVOL")),
            "marcap": _num(r.get("MKTCAP")), "shares": _num(r.get("LIST_SHRS")), "dept": r.get("SECT_TP_NM")}
    _TBL[(svc, D)] = out or None
    return out or None


def prefetch(dates, mkts=("KOSPI", "KOSDAQ", "ETF"), workers=12):
    """여러 날짜의 종목 표를 병렬로 받아 둔다(날짜당 1회 호출 = 전 종목)."""
    from concurrent.futures import ThreadPoolExecutor
    svc = {"KOSPI": "kospi_stk", "KOSDAQ": "kosdaq_stk", "ETF": "etf"}
    for m in mkts:                                  # 권한 확인은 서비스당 1회(최신 날짜로)
        if dates:
            rows(svc[m], max(dates))
    todo = [(svc[m], d) for m in mkts if svc[m] not in _DENIED for d in dates]
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda a: rows(*a), todo))


def bar_of(code6, D):
    """KR 종목 하나의 D 공식 일봉 {'open','high','low','close','vol'} · 없으면 None."""
    for m in ("KOSPI", "KOSDAQ", "ETF"):
        t = stock_table(D, m)
        if t and code6 in t:
            return t[code6]
    return None


def close_of(code6, D):
    """KR 종목 하나의 D 정규장 종가(코스피→코스닥→ETF 순으로 찾는다) · 없으면 None."""
    for m in ("KOSPI", "KOSDAQ", "ETF"):
        t = stock_table(D, m)
        if t and code6 in t:
            return t[code6]["close"]
    return None


if __name__ == "__main__":
    D = sys.argv[1] if len(sys.argv) > 1 else None
    if not D:
        print("사용법: python3 krx_api.py YYYY-MM-DD"); sys.exit(1)
    for m in ("KOSPI", "KOSDAQ"):
        print(m, index_close(D, m))
    for m in ("KOSPI", "KOSDAQ", "ETF"):
        t = stock_table(D, m)
        print(m, "종목", len(t) if t else None, LAST_ERR.get({"KOSPI": "kospi_stk", "KOSDAQ": "kosdaq_stk", "ETF": "etf"}[m], ""))

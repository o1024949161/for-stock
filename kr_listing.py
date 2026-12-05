# -*- coding: utf-8 -*-
"""
kr_listing.py — ★v72 국장 시세표·시가총액 다중 소스 (screen_plus 돌파 레이더 · universe 강화 풀 공용)

배경(2026-12-04): fdr.StockListing(KRX 시세표)이 하루 종일 Close·Marcap 전부 NaN(lateInfoMsgCd=ME005)을
  돌려줘 돌파 레이더가 IndexError로 멈췄다. 단일 소스 + 7일 캐시만으로는 첫 회차·캐시 없는 클론에서 버틸 수 없다.

소스(정확도 순 · 앞에서부터 «유효»한 첫 소스를 정본으로, 다음 유효 소스로 교차검증):
  0) krxapi — ★v72.1 KRX 정보데이터시스템 OPEN API(data-dbg.krx.co.kr · AUTH_KEY) 유가/코스닥 일별매매정보
               basDd = 기준일 D부터 거꾸로(최대 6일) — 공식 MKTCAP·LIST_SHRS·종가. 키 없으면 건너뜀
               (KRX는 D 데이터를 D+1 오전에 올린다고 알려져 있음 → 장전 07시대에는 D-1이 잡힐 수 있어 basDd를 로그에 남긴다)
  1) krx    — FinanceDataReader KRX 시세표(공식 Marcap) · 시총 공란(ME005 등) 90% 넘으면 무효
  1b) toss  — ★v72.1 토스증권 Open API(OAuth2 client_credentials) · /stocks/all(보통주 유니버스) ×
               /stocks(sharesOutstanding) × /prices(lastPrice) — 200종 배치. 키 없으면 건너뜀
  2) daum   — 다음 금융 시가총액 순위 API(marketCap·listedShareCount) · ETF/ETN은 종목 마스터로 제거
  3) naver  — 네이버 증권 모바일 시가총액 순위 API(stockEndType=stock만)
  4) shares — KRX 종목 마스터의 상장주식수(Stocks, ME005여도 채워짐) × 다음/네이버 종가 — 재구성 시총
  (네이버 sise_market_sum HTML은 2026-12 JS 렌더링으로 바뀌어 파싱 불가 — 제외)
  모두 실패 → 호출측 7일 캐시.
반환: FDR과 같은 열(Code·Name·Marcap·Stocks·Close·Volume·Amount) + Src. Marcap 단위 = 원.
교차검증: 상위 N 종목 집합 겹침 비율 · 공통 종목 시총 차이 중앙값 → log에 남긴다(겹침 < 90%면 경고).
"""
import os, re, time, json, datetime as dt, urllib.request, urllib.parse, urllib.error
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))


def _secret(name):
    """키는 공개 저장소에 두지 않는다 — 환경변수 → config.py(프로젝트 지식에서 받아 /root/w에 저장) 순."""
    v = os.environ.get(name)
    if v:
        return v.strip()
    try:
        import importlib, sys
        sys.path.insert(0, HERE)
        c = importlib.import_module("config")
        v = getattr(c, name, None)
        return str(v).strip() if v else None
    except Exception:
        return None

UA = {"User-Agent": "Mozilla/5.0"}
DAUM_H = {**UA, "Referer": "https://finance.daum.net/"}
MKT_DAUM = {"KOSPI": "KOSPI", "KOSDAQ": "KOSDAQ"}
MKT_NAVER = {"KOSPI": "KOSPI", "KOSDAQ": "KOSDAQ"}
ETF_PAT = r"^(?:KODEX|TIGER|ACE|RISE|SOL|KBSTAR|HANARO|ARIRANG|KOSEF|PLUS|TIMEFOLIO|WON|BNK|KIWOOM|1Q|UNICORN|HK|마이다스|에셋플러스|파워|TRUSTON|DAISHIN343|KCGI|VITA|ITF|히어로즈|FOCUS|마이티)\b|ETN|레버리지|인버스|선물"
COLS = ["Code", "Name", "Marcap", "Stocks", "Close", "Volume", "Amount"]


def _get(url, headers=UA, timeout=15):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _num(s):
    if s is None:
        return None
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None



# ── 0) KRX OPEN API ─────────────────────────────────────────
KRXAPI = "https://data-dbg.krx.co.kr/svc/apis/sto/"
KRXAPI_EP = {"KOSPI": "stk_bydd_trd", "KOSDAQ": "ksq_bydd_trd"}


def _asof_D():
    D = os.environ.get("YF_ASOF")
    if D:
        return dt.date.fromisoformat(D)
    try:
        import subprocess
        out = subprocess.run(["python3", os.path.join(HERE, "asof.py"), "마감"], capture_output=True, text=True, timeout=60)
        return dt.date.fromisoformat(out.stdout.strip().splitlines()[-1])
    except Exception:
        return dt.date.today() - dt.timedelta(days=1)


def src_krxapi(mkt, back=6):
    key = _secret("KRX_API_KEY")
    if not key:
        return None, "키 없음(KRX_API_KEY)"
    D = _asof_D()
    last_err = None
    for i in range(back + 1):
        d = D - dt.timedelta(days=i)
        if d.weekday() >= 5:
            continue
        try:
            j = json.loads(_get(f"{KRXAPI}{KRXAPI_EP[mkt]}?basDd={d:%Y%m%d}", {**UA, "AUTH_KEY": key}, timeout=20))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return None, f"인증 실패(HTTP {e.code} — 키 확인·서비스 이용신청 승인 여부)"
            last_err = f"HTTP {e.code}"
            continue
        except Exception as e:
            last_err = f"{type(e).__name__}"
            continue
        if str(j.get("respCode", "")) in ("401", "403"):
            return None, f"인증 실패({j.get('respMsg')})"
        rows = j.get("OutBlock_1") or []
        if not rows:
            last_err = f"basDd {d} 빈 응답"
            continue
        out = []
        for x in rows:
            c = str(x.get("ISU_SRT_CD") or x.get("ISU_CD") or "")
            c = c[3:9] if len(c) == 12 else c[-6:]
            out.append({"Code": c, "Name": x.get("ISU_NM") or x.get("ISU_ABBRV"), "Marcap": _num(x.get("MKTCAP")),
                        "Stocks": _num(x.get("LIST_SHRS")), "Close": _num(x.get("TDD_CLSPRC")),
                        "Volume": _num(x.get("ACC_TRDVOL")), "Amount": _num(x.get("ACC_TRDVAL"))})
        df = pd.DataFrame(out, columns=COLS)
        df.attrs["basDd"] = d.isoformat()
        if d != D:
            df.attrs["note"] = f"basDd {d}(기준일 {D} 미게시)"
        return df, None
    return None, f"데이터 없음({last_err})"


# ── 1b) 토스증권 Open API ───────────────────────────────────
TOSS = "https://openapi.tossinvest.com"
_TOSS_TOKEN = {}


def _toss_token():
    if _TOSS_TOKEN.get("exp", 0) > time.time() + 60:
        return _TOSS_TOKEN["tok"]
    cid, sec = _secret("TOSS_CLIENT_ID"), _secret("TOSS_CLIENT_SECRET")
    if not (cid and sec):
        return None
    body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid, "client_secret": sec}).encode()
    req = urllib.request.Request(f"{TOSS}/oauth2/token", data=body,
                                 headers={**UA, "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=15) as r:
        j = json.loads(r.read())
    _TOSS_TOKEN.update(tok=j["access_token"], exp=time.time() + int(j.get("expires_in", 600)))
    return _TOSS_TOKEN["tok"]


def _toss(path, **q):
    tok = _toss_token()
    url = f"{TOSS}{path}?" + urllib.parse.urlencode(q)
    for i in range(4):
        try:
            return json.loads(_get(url, {**UA, "Authorization": f"Bearer {tok}"}, timeout=20)).get("result")
        except urllib.error.HTTPError as e:
            if e.code == 429:                      # 초당 한도(X-RateLimit) — 잠깐 쉬고 재시도
                time.sleep(1.0 + i)
                continue
            raise
    raise RuntimeError("토스 429 반복")


def toss_master(mkt):
    """토스 종목 마스터(보통주·외국주식, ETF/ETN/리츠 제외) → {code: name}."""
    if not _toss_token():
        return None
    out = {}
    for st in ("STOCK", "FOREIGN_STOCK"):
        for x in _toss("/api/v1/stocks/all", market=mkt, securityType=st, commonShare="true") or []:
            out[str(x["symbol"])] = x.get("name")
    return out or None


def src_toss(mkt):
    try:
        if not _toss_token():
            return None, "키 없음(TOSS_CLIENT_ID·TOSS_CLIENT_SECRET)"
    except urllib.error.HTTPError as e:
        return None, f"토큰 발급 실패(HTTP {e.code})"
    except Exception as e:
        return None, f"토큰 발급 실패({type(e).__name__})"
    names = toss_master(mkt)
    if not names:
        return None, "토스 종목 마스터 없음"
    codes = sorted(names)
    sh, px = {}, {}
    for i in range(0, len(codes), 200):
        b = ",".join(codes[i:i + 200])
        for x in _toss("/api/v1/stocks", symbols=b) or []:
            sh[str(x["symbol"])] = _num(x.get("sharesOutstanding"))
        for x in _toss("/api/v1/prices", symbols=b) or []:
            px[str(x["symbol"])] = _num(x.get("lastPrice"))
        time.sleep(0.25)
    rows = [{"Code": c, "Name": names[c], "Stocks": sh.get(c), "Close": px.get(c),
             "Marcap": (sh.get(c) or 0) * (px.get(c) or 0) or None, "Volume": None, "Amount": None} for c in codes]
    d = pd.DataFrame(rows, columns=COLS).dropna(subset=["Marcap"])
    if len(d) < 300:
        return None, f"토스 종목 수 부족({len(d)})"
    return d, None


# ── 1) KRX(FDR) ─────────────────────────────────────────────
_MASTER = {}


def _fdr(mkt, tries=3):
    import FinanceDataReader as fdr
    for i in range(tries):
        try:
            d = fdr.StockListing(mkt)
            if d is not None and len(d) > 500:
                d = d.copy()
                d["Code"] = d["Code"].astype(str).str.zfill(6)
                _MASTER[mkt] = d
                return d
        except Exception:
            pass
        time.sleep(2 + i)
    return None


def src_krx(mkt, n_pages=None):
    d = _MASTER.get(mkt)
    if d is None:
        d = _fdr(mkt)
    if d is None:
        return None, "KRX 시세표 응답 없음"
    ok = d["Marcap"].notna().mean()
    if ok < 0.9:
        msg = d["lateInfoMsgCd"].iloc[0] if "lateInfoMsgCd" in d.columns else "?"
        return None, f"KRX 시세표 시총 공란 {1 - ok:.0%}(lateInfoMsgCd={msg})"
    return d[[c for c in COLS if c in d.columns]].copy(), None


def master_codes(mkt):
    """보통주·우선주 등 '주식' 코드 집합(ETF/ETN 제외) — KRX 마스터(시총 공란이어도 코드·주식수는 온다) 또는 네이버."""
    d = _MASTER.get(mkt)
    if d is None:
        d = _fdr(mkt)
    if d is not None:
        return set(d["Code"])
    try:
        t = toss_master(mkt)                       # KRX 마스터마저 없으면 토스 마스터(보통주만)
        return set(t) if t else None
    except Exception:
        return None


# ── 2) 다음 금융 ────────────────────────────────────────────
def src_daum(mkt, pages=12):
    rows, base = [], None
    for p in range(1, pages + 1):
        try:
            j = json.loads(_get(f"https://finance.daum.net/api/trend/market_capitalization?page={p}&perPage=100"
                                f"&fieldName=marketCap&order=desc&market={MKT_DAUM[mkt]}&pagination=true", DAUM_H))
        except Exception as e:
            if not rows:
                return None, f"다음 응답 실패({type(e).__name__})"
            break
        data = j.get("data") or []
        for x in data:
            rows.append({"Code": str(x.get("symbolCode", ""))[1:], "Name": x.get("name"),
                         "Marcap": _num(x.get("marketCap")), "Stocks": _num(x.get("listedShareCount")),
                         "Close": _num(x.get("tradePrice")), "Volume": None, "Amount": None})
        if not data or p >= (j.get("totalPages") or 0):
            break
    d = pd.DataFrame(rows, columns=COLS)
    codes = master_codes(mkt)
    if codes:
        d = d[d["Code"].isin(codes)]
    else:
        d = d[~d["Name"].astype(str).str.contains(ETF_PAT, regex=True, na=False)]
    if len(d) < 300:
        return None, f"다음 종목 수 부족({len(d)})"
    return d, None


# ── 3) 네이버 모바일 ────────────────────────────────────────
def src_naver(mkt, pages=12):
    rows = []
    for p in range(1, pages + 1):
        try:
            j = json.loads(_get(f"https://m.stock.naver.com/api/stocks/marketValue/{MKT_NAVER[mkt]}?page={p}&pageSize=100"))
        except Exception as e:
            if not rows:
                return None, f"네이버 응답 실패({type(e).__name__})"
            break
        st = j.get("stocks") or []
        for x in st:
            if x.get("stockEndType") != "stock":
                continue
            mv = _num(x.get("marketValue"))             # 억원
            rows.append({"Code": x.get("itemCode"), "Name": x.get("stockName"),
                         "Marcap": mv * 1e8 if mv else None, "Stocks": None,
                         "Close": _num(x.get("closePrice")), "Volume": _num(x.get("accumulatedTradingVolume")),
                         "Amount": (_num(x.get("accumulatedTradingValue")) or 0) * 1e6 or None})  # 백만원
        if not st:
            break
    d = pd.DataFrame(rows, columns=COLS)
    if len(d) < 300:
        return None, f"네이버 종목 수 부족({len(d)})"
    return d, None


# ── 4) 상장주식수 × 종가 재구성 ─────────────────────────────
def src_shares(mkt):
    m = _MASTER.get(mkt)
    if m is None:
        m = _fdr(mkt)
    if m is None or "Stocks" not in m.columns or m["Stocks"].notna().mean() < 0.9:
        return None, "KRX 마스터 상장주식수 없음"
    px = None
    for f in (src_naver, src_daum):        # 다음과 독립이 되도록 네이버 종가 우선
        p, _ = f(mkt)
        if p is not None:
            px = p.set_index("Code")["Close"]
            break
    if px is None:
        return None, "재구성용 종가 소스 없음"
    d = m[["Code", "Name", "Stocks"]].copy()
    d["Close"] = d["Code"].map(px)
    d["Marcap"] = d["Stocks"] * d["Close"]
    d["Volume"] = d["Amount"] = None
    d = d.dropna(subset=["Marcap"])
    if len(d) < 300:
        return None, f"재구성 종목 수 부족({len(d)})"
    return d[COLS], None


SOURCES = [("krxapi", src_krxapi), ("krx", src_krx), ("toss", src_toss), ("daum", src_daum), ("naver", src_naver), ("shares", src_shares)]


def _xcheck(a, b, top):
    a = a.dropna(subset=["Marcap"]).sort_values("Marcap", ascending=False).head(top)
    b = b.dropna(subset=["Marcap"]).sort_values("Marcap", ascending=False).head(top)
    common = set(a["Code"]) & set(b["Code"])
    ov = len(common) / max(1, min(len(a), len(b)))
    ma, mb = a.set_index("Code")["Marcap"], b.set_index("Code")["Marcap"]
    diff = ((ma[list(common)] / mb[list(common)]) - 1).abs().median() if common else float("nan")
    return ov, diff


def listing(mkt, log=None, top=200, clean=None):
    """→ (DataFrame, src) 또는 (None, None). clean(d)를 주면 교차검증 전에 적용(우선주·스팩 제거 등)."""
    log = log if log is not None else []
    got, why = [], []
    for name, f in SOURCES:
        try:
            d, err = f(mkt)
        except Exception as e:
            d, err = None, f"{type(e).__name__}: {e}"
        if d is None:
            why.append(f"{name}: {err}")
            continue
        d = d.copy()
        d["Code"] = d["Code"].astype(str).str.zfill(6)
        d["Src"] = name
        if d.attrs.get("note"):
            log.append(f"{mkt} {name}: {d.attrs['note']}")
        if clean:
            d = clean(d)
        got.append((name, d))
        if len(got) == 2:
            break
    if why:
        log.append(f"{mkt} 시세표 소스 건너뜀 — " + " · ".join(why))
    if not got:
        return None, None
    name, d = got[0]
    if len(got) == 2:
        ov, diff = _xcheck(d, got[1][1], top)
        flag = "" if ov >= 0.9 else " ⚠ 겹침 90% 미만"
        log.append(f"{mkt} 시총 교차검증 {name}↔{got[1][0]}: 상위 {top} 겹침 {ov:.1%} · 시총 차이 중앙값 {diff:.2%}{flag}")
    else:
        log.append(f"{mkt} 시총 단일 소스({name}) — 교차검증 상대 없음")
    return d, name


if __name__ == "__main__":
    for m in ("KOSPI", "KOSDAQ"):
        lg = []
        for name, f in SOURCES:
            t = time.time()
            d, err = f(m)
            print(f"{m:6s} {name:7s} {('OK %d종' % len(d)) if d is not None else 'X ' + err}  {time.time() - t:.1f}s"
                  + (f"  1위 {d.sort_values('Marcap', ascending=False).iloc[0]['Name']}" if d is not None else ""))
        d, s = listing(m, lg)
        print("  →", s, *lg, sep="\n    ")

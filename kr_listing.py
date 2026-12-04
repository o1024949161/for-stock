# -*- coding: utf-8 -*-
"""
kr_listing.py — ★v72 국장 시세표·시가총액 다중 소스 (screen_plus 돌파 레이더 · universe 강화 풀 공용)

배경(2026-12-04): fdr.StockListing(KRX 시세표)이 하루 종일 Close·Marcap 전부 NaN(lateInfoMsgCd=ME005)을
  돌려줘 돌파 레이더가 IndexError로 멈췄다. 단일 소스 + 7일 캐시만으로는 첫 회차·캐시 없는 클론에서 버틸 수 없다.

소스(정확도 순 · 앞에서부터 «유효»한 첫 소스를 정본으로, 다음 유효 소스로 교차검증):
  1) krx    — FinanceDataReader KRX 시세표(공식 Marcap) · 시총 공란(ME005 등) 90% 넘으면 무효
  2) daum   — 다음 금융 시가총액 순위 API(marketCap·listedShareCount) · ETF/ETN은 종목 마스터로 제거
  3) naver  — 네이버 증권 모바일 시가총액 순위 API(stockEndType=stock만)
  4) shares — KRX 종목 마스터의 상장주식수(Stocks, ME005여도 채워짐) × 다음/네이버 종가 — 재구성 시총
  (네이버 sise_market_sum HTML은 2026-12 JS 렌더링으로 바뀌어 파싱 불가 — 제외)
  모두 실패 → 호출측 7일 캐시.
반환: FDR과 같은 열(Code·Name·Marcap·Stocks·Close·Volume·Amount) + Src. Marcap 단위 = 원.
교차검증: 상위 N 종목 집합 겹침 비율 · 공통 종목 시총 차이 중앙값 → log에 남긴다(겹침 < 90%면 경고).
"""
import re, time, json, urllib.request
import pandas as pd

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


SOURCES = [("krx", src_krx), ("daum", src_daum), ("naver", src_naver), ("shares", src_shares)]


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

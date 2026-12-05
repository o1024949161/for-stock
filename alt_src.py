# -*- coding: utf-8 -*-
"""
alt_src.py — ★v72 야후 v8 «대체 경로». yf_adapter._chart_raw가 야후에서 빈 응답·오류를 받으면 여기로 온다.
  반환 형식은 야후 경로와 같다: DataFrame[Open, High, Low, Close, Adj Close, Volume] · 거래소 현지 시간대 · 일봉 정규화.

  심볼별 경로(2026-12-04 실측 — 12/03 값이 야후·facts.md와 일치한 것만 넣었다):
    · 미국 지수 ^GSPC ^IXIC ^SOX ^VIX ^DJI → 네이버 해외지수 일봉(.INX .IXIC .SOX .VIX .DJI)
    · 미국 종목·ETF(EWY 등)              → ① 나스닥 API 일봉(공식 종가) ② 네이버 해외종목 일봉(.O/.N/.K)
    · 비트코인 BTC-USD                    → ① Kraken ② Coinbase 일봉(UTC 자정, 진행 중 당일 봉 포함)
    · 달러/엔 JPY=X                       → 네이버 해외환율(USDJPY)
    · VIX3M ^VIX3M                        → FRED VXVCLS(하루 늦게 게시)
    · 미 10년 ^TNX                         → 네이버 채권(US10YT=RR)
    · WTI CL=F · 브렌트 BZ=F · 원/달러 KRW=X → 네이버 원자재·환율(근월물·서울 종가)
    · 국내 지수 ^KS11 ^KQ11 ^KS200          → 네이버 국내지수 일봉 + 최신 봉은 KRX 공식 종가로 대조·정정
    · 국내 종목 .KS/.KQ                     → 네이버 국내종목 일봉 + 최신 봉은 KRX 정규장 종가(없으면 다음 regularTradePrice)로 정정
      (포털 일봉의 최신 «종가»는 NXT 시간외 최종가일 수 있다 — 2026-12-03 삼성전자 네이버 200,000 vs 정규장 201,000)

  사용 기록은 _altsrc_log.json에 남고 fetch_kr_extra merge가 §8 검증 기록으로 옮긴다.
"""
import os, sys, json, time, datetime as dt, urllib.request, urllib.parse, threading
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
LOGF = os.path.join(HERE, "_altsrc_log.json")
_LOCK = threading.Lock()
UA = {"User-Agent": "Mozilla/5.0"}
NQ = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
US_IDX = {"^GSPC": ".INX", "^IXIC": ".IXIC", "^SOX": ".SOX", "^VIX": ".VIX", "^DJI": ".DJI"}
KR_IDX = {"^KS11": "KOSPI", "^KQ11": "KOSDAQ", "^KS200": "KPI200"}
MKT_IDX = {"CL=F": ("energy", "CLcv1"), "BZ=F": ("energy", "LCOcv1"), "KRW=X": ("exchange", "FX_USDKRW"),
           "^TNX": ("bond", "US10YT=RR")}
TZ = {"us": "America/New_York", "kr": "Asia/Seoul", "utc": "UTC"}
_RDAYS = {"1d": 5, "5d": 10, "7d": 12, "1mo": 35, "2mo": 65, "3mo": 100, "6mo": 190, "1y": 370, "2y": 740,
          "5y": 1830, "10y": 3660, "ytd": 370, "max": 3660}


def _get(url, headers=UA, tries=3, timeout=20):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            last = e
            time.sleep(0.8 * (i + 1))
    raise RuntimeError(f"{url[:90]} → {last}")


def _num(s):
    try:
        return float(str(s).replace(",", "").replace("$", "").strip())
    except Exception:
        return None


def _frame(recs, tz):
    """recs: [(YYYY-MM-DD, o, h, l, c, v)] → 야후 경로와 같은 DataFrame."""
    recs = [r for r in recs if r[4] is not None]
    if not recs:
        return pd.DataFrame()
    recs.sort(key=lambda r: r[0])
    idx = pd.to_datetime([r[0] for r in recs]).tz_localize(TZ[tz])
    df = pd.DataFrame({"Open": [r[1] if r[1] is not None else r[4] for r in recs],
                       "High": [r[2] if r[2] is not None else r[4] for r in recs],
                       "Low": [r[3] if r[3] is not None else r[4] for r in recs],
                       "Close": [r[4] for r in recs], "Volume": [r[5] or 0 for r in recs]}, index=idx)
    df = df[~df.index.duplicated(keep="last")]
    df["Adj Close"] = df["Close"]
    return df[["Open", "High", "Low", "Close", "Adj Close", "Volume"]]


def _span(rng):
    days = _RDAYS.get(rng, 740)
    end = dt.date.today() + dt.timedelta(days=1)
    return end - dt.timedelta(days=days), end


def _naver_chart(kind, code, rng):
    s, e = _span(rng)
    url = (f"https://api.stock.naver.com/chart/{kind}/{urllib.parse.quote(code, safe='')}/day?"
           f"startDateTime={s:%Y%m%d}0000&endDateTime={e:%Y%m%d}0000")
    j = _get(url)
    if not isinstance(j, list):
        return []
    return [(f"{r['localDate'][:4]}-{r['localDate'][4:6]}-{r['localDate'][6:8]}", _num(r.get("openPrice")),
             _num(r.get("highPrice")), _num(r.get("lowPrice")), _num(r.get("closePrice")),
             _num(r.get("accumulatedTradingVolume"))) for r in j]


def _nasdaq(sym, rng):
    s, _ = _span(rng)
    for cls in ("stocks", "etf"):
        try:
            j = _get(f"https://api.nasdaq.com/api/quote/{urllib.parse.quote(sym)}/historical?assetclass={cls}"
                     f"&fromdate={s:%Y-%m-%d}&limit=9999", NQ)
            rows = (((j or {}).get("data") or {}).get("tradesTable") or {}).get("rows") or []
        except Exception:
            rows = []
        if rows:
            out = []
            for r in rows:
                m, d, y = r["date"].split("/")
                out.append((f"{y}-{m}-{d}", _num(r.get("open")), _num(r.get("high")), _num(r.get("low")),
                            _num(r.get("close")), _num(r.get("volume"))))
            return out
    return []


def _naver_mkt(cat, code, rng):
    """네이버 원자재·환율·채권 일별(페이지당 10행) — 필요한 기간만큼 병렬로 받는다."""
    from concurrent.futures import ThreadPoolExecutor
    n_pages = min(max(1, _RDAYS.get(rng, 740) // 10 + 2), 80)
    def one(p):
        try:
            return _get(f"https://m.stock.naver.com/front-api/marketIndex/prices?category={cat}"
                        f"&reutersCode={urllib.parse.quote(code, safe='')}&page={p}&pageSize=10").get("result") or []
        except Exception:
            return []
    with ThreadPoolExecutor(8) as ex:
        pages = list(ex.map(one, range(1, n_pages + 1)))
    out = []
    for pg in pages:
        for r in pg:
            out.append((str(r["localTradedAt"])[:10], _num(r.get("openPrice")), _num(r.get("highPrice")),
                        _num(r.get("lowPrice")), _num(r.get("closePrice")), 0))
    return out


def _btc(rng):
    """BTC/USD 일봉(UTC 자정 기준, 진행 중인 당일 봉 포함 — 야후 BTC-USD와 같은 구조).
    ① Kraken(최근 720일) ② Coinbase(300일) — 2026-12-03 종가 Kraken 52,760.7 · Coinbase 52,752.73 · Bitstamp 52,758.53."""
    try:
        j = _get("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440")
        rows = next(iter(v for k, v in (j.get("result") or {}).items() if k != "last"))
        out = [(dt.datetime.fromtimestamp(int(r[0]), dt.timezone.utc).strftime("%Y-%m-%d"), _num(r[1]), _num(r[2]),
                _num(r[3]), _num(r[4]), _num(r[6])) for r in rows]
        if len(out) > 30:
            return out, "Kraken(BTC/USD 일봉)"
    except Exception:
        pass
    j = _get("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400")
    out = [(dt.datetime.fromtimestamp(int(r[0]), dt.timezone.utc).strftime("%Y-%m-%d"), r[3], r[2], r[1], r[4], r[5]) for r in j]
    return out, "Coinbase(BTC-USD 일봉)"


def _fred(fid, rng):
    """FRED CSV(curl — urllib가 이 사이트에서 멈춘 사례) · 하루 늦게 게시된다."""
    import subprocess
    s, _ = _span(rng)
    txt = subprocess.run(["curl", "-sL", "--max-time", "25", f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fid}&cosd={s:%Y-%m-%d}"],
                         capture_output=True, text=True).stdout.strip().splitlines()[1:]
    out = []
    for l in txt:
        d, v = (l.split(",") + [""])[:2]
        if v not in ("", "."):
            out.append((d, None, None, None, _num(v), 0))
    return out


def _kr_fix_last(recs, code6=None, idx_mkt=None):
    """최신 봉을 KRX 공식 종가(없으면 다음 정규장 종가)로 대조·정정. → (recs, note)"""
    try:
        import krx_api
    except Exception:
        krx_api = None
    D = os.environ.get("YF_ASOF")
    if not recs or not D:
        return recs, ""
    recs = [r for r in recs if r[0] <= D]
    if not recs:
        return recs, ""
    off, src = None, ""
    if krx_api:
        if idx_mkt:
            m = {"KOSPI": "KOSPI", "KOSDAQ": "KOSDAQ", "KPI200": "KOSPI200"}[idx_mkt]
            x = krx_api.index_close(D, m)
            off, src = (x or {}).get("close"), "KRX"
        elif code6:
            off, src = krx_api.close_of(code6, D), "KRX"
    if off is None and code6:
        try:
            import yf_adapter as Y
            q = Y.daum_regular(code6)
            if q and q.get("date") == D:
                off, src = q.get("close"), "다음 정규장"
            elif q and q.get("date", "") > D and q.get("prev"):
                import asof as _A                   # 다음 세션이 D 바로 다음 거래일이면 prevClosingPrice = D 정규장 종가
                if _A.prev_trading(dt.date.fromisoformat(q["date"])).isoformat() == D:
                    off, src = q["prev"], "다음 전일 정규장"
        except Exception:
            pass
    last = recs[-1]
    if off is None:
        return recs, "최신 봉 공식 종가 대조 불가(KRX·다음 미게시)"
    if last[0] == D:
        if abs(last[4] / off - 1) > 0.0005:
            recs[-1] = (last[0], last[1], last[2], last[3], off, last[5])
            return recs, f"최신 봉 {D} 종가 {last[4]:,.2f}→{off:,.2f}({src} 정규장 종가로 정정)"
        return recs, f"최신 봉 {D} = {src} 종가 일치"
    recs.append((D, off, off, off, off, 0))
    return recs, f"{D} 봉 없음 → {src} 정규장 종가 추가"


KRX_OVERLAY_N = 260      # 52주 고점·200일선·20주선까지 공식값으로(2026-12-04 시험: 30봉이면 20주선 차이로 판정 1건 갈림)


def _krx_overlay(recs, code6, n=KRX_OVERLAY_N):
    """포털 일봉의 최근 n거래일(기본 260 ≈ 1년)을 KRX 공식 일봉(정규장 OHLC·거래량)으로 바꾼다.
    포털 과거 봉에는 넥스트레이드 시간외 가격이 섞일 수 있어(2026-12-03 지니언스 네이버 51,900 vs 정규장 49,550)
    최근 신호(돌파·크로스·1개월 상승률)에 쓰이는 구간만큼은 공식값으로 맞춘다. 날짜별 표 1회 호출 = 전 종목(캐시)."""
    try:
        import krx_api
    except Exception:
        return recs, 0
    D = os.environ.get("YF_ASOF") or "9999-12-31"
    dates = [r[0] for r in recs if r[0] <= D][-n:]
    krx_api.prefetch(dates)
    out, k = {r[0]: r for r in recs}, 0
    for d in dates:
        b = krx_api.bar_of(code6, d)
        if b and b.get("close"):
            out[d] = (d, b.get("open") or b["close"], b.get("high") or b["close"], b.get("low") or b["close"],
                      b["close"], b.get("vol") or 0)
            k += 1
    return sorted(out.values(), key=lambda r: r[0]), k


def daily(symbol, rng="2y"):
    """야후 대체 일봉 → (DataFrame, 'source 설명') · 경로가 없거나 모두 실패하면 (빈 DataFrame, 사유)."""
    s = str(symbol)
    S = s.upper()
    try:
        if S in US_IDX:
            return _frame(_naver_chart("foreign/index", US_IDX[S], rng), "us"), f"네이버 해외지수({US_IDX[S]})"
        if S in KR_IDX:
            recs, note = _kr_fix_last(_naver_chart("domestic/index", KR_IDX[S], rng), idx_mkt=KR_IDX[S])
            return _frame(recs, "kr"), f"네이버 국내지수({KR_IDX[S]}) · {note}"
        if S.endswith(".KS") or S.endswith(".KQ"):
            c = S.split(".")[0]
            recs, n_ov = _krx_overlay(_naver_chart("domestic/item", c, rng), c)
            recs, note = _kr_fix_last(recs, code6=c)
            return _frame(recs, "kr"), f"네이버 국내종목 일봉 · 최근 {n_ov}봉 KRX 공식 일봉으로 교체 · {note}"
        if S == "BTC-USD":
            recs, src = _btc(rng)
            return _frame(recs, "utc"), src
        if S == "JPY=X":
            return _frame(_naver_mkt("exchangeWorld", "USDJPY", rng), "us"), "네이버 해외환율(USDJPY)"
        if S == "^VIX3M":
            return _frame(_fred("VXVCLS", rng), "us"), "FRED VXVCLS(하루 늦게 게시 — 날짜 병기)"
        if S in MKT_IDX:
            cat, code = MKT_IDX[S]
            return _frame(_naver_mkt(cat, code, rng), "kr" if S == "KRW=X" else "us"), f"네이버 {cat}({code})"
        if S.startswith("^") or "=" in S or S.endswith("-USD"):
            return pd.DataFrame(), "대체 경로 없음"
        for suf in ("", ".O", ".K"):                    # 네이버(빠름): 접미사 없음 = NYSE · .O = 나스닥 · .K = NYSE Arca(2026-12-04 KO·EWY·BRK.B 12/03 종가가 나스닥 API와 일치)
            try:
                recs = _naver_chart("foreign/item", s.replace("-", ".") + suf, rng)
            except Exception:
                recs = []
            if recs:
                return _frame(recs, "us"), f"네이버 해외종목({s}{suf})"
        recs = _nasdaq(s.replace("-", "."), rng)
        if recs:
            return _frame(recs, "us"), "나스닥 API(공식 종가)"
        return pd.DataFrame(), "네이버·나스닥 모두 빈 응답"
    except Exception as e:
        return pd.DataFrame(), f"대체 경로 오류: {str(e)[:100]}"


def record(symbol, rng, why, src, n):
    with _LOCK:
        try:
            L = json.load(open(LOGF, encoding="utf-8")) if os.path.exists(LOGF) else []
        except Exception:
            L = []
        L.append({"symbol": str(symbol), "range": rng, "why": str(why)[:120], "src": src, "bars": n,
                  "at": dt.datetime.now().isoformat(timespec="seconds")})
        try:
            json.dump(L[-2000:], open(LOGF, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:
            pass

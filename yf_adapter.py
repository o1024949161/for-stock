# -*- coding: utf-8 -*-
"""
yf_adapter.py — ★환경 어댑터 (클라우드 컨테이너 전용)

yfinance(curl_cffi)가 야후 egress에서 리셋/429로 죽는다. 야후 v8 차트 API를
브라우저 UA + urllib로 직접 호출해 동일 DataFrame을 돌려준다. 파이프라인 코드는 무수정.
전송 계층만 바꾼다(시세 정본은 여전히 야후 v8 = yfinance가 부르던 그 엔드포인트).

이 환경 최적화:
 1) 디스크 캐시(.yfcache) — 같은 (심볼,기간,간격,기준일)은 재호출 안 함(회차 반복·중단복구 대비).
    ★v61: 캐시 경로를 clone에 안 지워지는 곳(YF_CACHE_DIR, 기본 /root/.yfcache)으로 옮기고,
    캐시 키에 «기준일 D»를 넣는다 — 날짜가 바뀌면 자동 무효화라 «전일 봉 재사용» 오염이 원천 차단된다.
 2) 인트라데이(5m/1h) 스킵 — as-of 확정 일봉이 완결이면 5분봉 보정은 불필요(호출량 절반).
 3) ★v61 동시 수집 — 전역 직렬 페이싱을 «스레드 안전 토큰버킷»으로 바꿔, 요청 발사만
    최소 간격으로 띄우고 네트워크 대기는 겹치게 한다. prefetch_many/download가 스레드풀로
    캐시를 병렬 워밍한다. 429가 뜨면 기존 백오프가 스스로 조인다(안전). YF_CONC/YF_MIN_GAP로 튜닝.
    ※ as-of 절단·인트라데이 방어·반환 DataFrame 형태는 그대로 — 정확도·내용은 1도 안 바뀐다.
"""
import sys, json, time, urllib.request, urllib.error, random, os, hashlib, pickle, threading
import pandas as pd, numpy as np
from concurrent.futures import ThreadPoolExecutor

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
_MEM = {}
_MEM_LOCK = threading.Lock()
# ★v61 캐시는 clone(rm -rf /root/w)에 안 지워지는 곳에 둔다. 회차 재시도·같은 날 재실행이 즉시.
_CDIR = os.environ.get("YF_CACHE_DIR") or "/root/.yfcache"
try:
    os.makedirs(_CDIR, exist_ok=True)
except Exception:
    _CDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".yfcache")
    os.makedirs(_CDIR, exist_ok=True)
_RANGE = {"1d": "1d", "5d": "5d", "7d": "5d", "1mo": "1mo", "3mo": "3mo",
          "6mo": "6mo", "1y": "1y", "2y": "2y", "5y": "5y", "10y": "10y",
          "ytd": "ytd", "max": "max"}
_INTRADAY = {"1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h"}
# 야후가 «일봉을 1행만» 주는 지수는 5분봉으로 일봉을 재구성해야 한다(^VIX3M 실증).
_INTRA_OK = {"^VIX3M", "^VXV"}

# ── ★v61 동시 수집 파라미터 ───────────────────────────────────
_CONC = int(os.environ.get("YF_CONC", "8"))          # 동시 in-flight 상한(스레드풀 크기)
_MIN_GAP = float(os.environ.get("YF_MIN_GAP", "0.08"))  # 요청 «발사» 최소 간격(초) → 총 rate 상한
_pace_lock = threading.Lock()
_last = [0.0]


def _pace():
    # 발사 시각만 최소 간격으로 벌린다(락은 짧게 잡고 sleep 후 즉시 해제 → 네트워크 대기는 겹침).
    with _pace_lock:
        dt = time.time() - _last[0]
        if dt < _MIN_GAP:
            time.sleep(_MIN_GAP - dt)
        _last[0] = time.time()


def _cpath(symbol, rng, interval):
    # ★v61 기준일 D를 키에 포함 — 날짜가 바뀌면 다른 파일 → 전일 봉 재사용(오염) 불가.
    asof = (_asof() or "noasof") + ("_" + os.environ["YF_US_CUT"] if os.environ.get("YF_US_CUT") else "")
    h = hashlib.md5(f"{symbol}|{rng}|{interval}|{asof}".encode()).hexdigest()[:16]
    return os.path.join(_CDIR, f"{h}.pkl")


# ★v72 야후 차단 감지(서킷 브레이커) — 연속 실패가 쌓이면 «야후 다운»으로 보고 바로 대체 경로로 간다.
#   파일 표식(_yahoo_down, 30분 유효)으로 같은 회차의 다른 프로세스(screen_plus·mkchart 등)도 공유한다.
_FAIL = [0]
_DOWN_F = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_yahoo_down")
_DOWN_N = 12


def yahoo_down():
    try:
        return os.path.exists(_DOWN_F) and time.time() - os.path.getmtime(_DOWN_F) < 1800
    except Exception:
        return False


def _note_fail(ok):
    if ok:
        _FAIL[0] = 0
        return
    _FAIL[0] += 1
    if _FAIL[0] >= _DOWN_N and not yahoo_down():
        try:
            open(_DOWN_F, "w").write(time.strftime("%Y-%m-%dT%H:%M:%S"))
            print(f"  [adapter] ⚠ 야후 연속 실패 {_FAIL[0]}회 → 이후 대체 경로 직행(30분)", file=sys.stderr)
        except Exception:
            pass


def _get(url, tries=5):
    last = None
    if yahoo_down():
        raise RuntimeError("야후 다운 표식(연속 실패) — 대체 경로 직행")
    for i in range(tries):
        _pace()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA,
                                                       "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=18) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 999, 500, 502, 503):
                time.sleep(1.2 * (i + 1) + random.random())
                continue
            if e.code == 404:
                return None
            time.sleep(0.8 + i)
        except Exception as e:
            last = e
            time.sleep(1.0 * (i + 1))
    raise RuntimeError(f"chart API 실패({url.split('/chart/')[-1][:40]}): {last}")


def _chart_raw(symbol, rng="2y", interval="1d"):
    if interval in _INTRADAY and str(symbol) not in _INTRA_OK:  # 인트라데이 스킵(허용목록 제외)
        return pd.DataFrame()
    key = (symbol, rng, interval)
    with _MEM_LOCK:
        if key in _MEM:
            return _MEM[key].copy()
    cp = _cpath(symbol, rng, interval)
    if os.path.exists(cp):
        try:
            df = pickle.load(open(cp, "rb"))
            with _MEM_LOCK:
                _MEM[key] = df
            return df.copy()
        except Exception:
            pass
    r = _RANGE.get(rng, rng)
    sym = urllib.request.quote(str(symbol), safe="")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
           f"?range={r}&interval={interval}&includePrePost=false&events=div%2Csplit")
    # ★v72 야후 실패 → 대체 경로(alt_src) — 일봉만. YF_FORCE_ALT=1이면 야후를 건너뛴다(대체 경로 시험용).
    why = None
    if os.environ.get("YF_FORCE_ALT") == "1":
        j, why = None, "시험 모드(YF_FORCE_ALT=1)"
    else:
        try:
            j = _get(url)
            if not j or not j.get("chart", {}).get("result"):
                why = "야후 빈 응답"
            _note_fail(True)
        except Exception as e:
            j, why = None, f"야후 실패: {str(e)[:80]}"
            if "다운 표식" not in str(e):
                _note_fail(False)
    if why:
        df = pd.DataFrame()
        if interval == "1d":
            acp = cp + ".alt"                        # 대체 경로 결과 캐시(야후 실패 때만 읽는다 — 야후가 살아나면 야후 우선)
            try:
                import alt_src
                if os.path.exists(acp):
                    df, src = pickle.load(open(acp, "rb")), "캐시(대체 경로)"
                else:
                    df, src = alt_src.daily(symbol, rng)
                    if df is not None and not df.empty:
                        try:
                            pickle.dump(df, open(acp, "wb"))
                        except Exception:
                            pass
                alt_src.record(symbol, rng, why, src, len(df))
            except Exception as e:
                df = pd.DataFrame()
        if df is not None and not df.empty:
            df = df[df["Close"].notna()]
            df["Volume"] = df["Volume"].fillna(0)
        with _MEM_LOCK:
            _MEM[key] = df
        return df.copy()
    res = j["chart"]["result"][0]
    ts = res.get("timestamp") or []
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    tzname = res.get("meta", {}).get("exchangeTimezoneName") or "UTC"
    idx = pd.to_datetime(ts, unit="s", utc=True).tz_convert(tzname)
    if interval == "1d":
        idx = idx.normalize()
    df = pd.DataFrame({
        "Open": q.get("open"), "High": q.get("high"), "Low": q.get("low"),
        "Close": q.get("close"), "Volume": q.get("volume")}, index=idx)
    adj = ((res.get("indicators", {}).get("adjclose") or [{}])[0]).get("adjclose")
    df["Adj Close"] = adj if adj is not None else df["Close"]
    df = df[["Open", "High", "Low", "Close", "Adj Close", "Volume"]]
    df = df[df["Close"].notna()]
    df["Volume"] = df["Volume"].fillna(0)
    if not df.empty:
        with _MEM_LOCK:
            _MEM[key] = df.copy()
        try:
            pickle.dump(df, open(cp, "wb"))
        except Exception:
            pass
    return df


# ════════════════════════════════════════════════════════════
# ★v57 기준일(as-of) 결정적 절단 — «간밤 미국장» 고정을 회차마다 손대지 않게 내장.
#   · KR 심볼(.KS/.KQ/^KS*/KRW=X) → 손대지 않는다. D 확정봉 그대로(없으면 index_xcheck 주입).
#   · 그 외(US 지수·개별주·SOX·VIX·유가·BTC 등) → 날짜 < D 만 남긴다 = 직전 완결 세션(간밤).
#   기준일은 fetch_all이 os.environ["YF_ASOF"]로 넘기고, 이후 단계는 data.json.asof를 읽는다.
# ════════════════════════════════════════════════════════════
_ASOF_CACHE = [None, False]   # [값, 조회함?]


def _asof():
    if _ASOF_CACHE[1]:
        return _ASOF_CACHE[0]
    v = os.environ.get("YF_ASOF")
    if not v:
        for p in ("data.json", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")):
            try:
                v = json.load(open(p, encoding="utf-8")).get("asof")
                if v:
                    break
            except Exception:
                pass
    _ASOF_CACHE[0], _ASOF_CACHE[1] = (v or None), True
    return _ASOF_CACHE[0]


def _is_kr(sym):
    s = str(sym).upper()
    return s.endswith(".KS") or s.endswith(".KQ") or s in ("^KS11", "^KQ11", "^KS200") or s == "KRW=X"


def _us_cut():
    """★v62 — 비KR(간밤 US) 절단일. 기본은 기준일 D와 같다(평일 정상 회차에서 결과 불변).
    KR 휴장일(추석 등) 저녁에 «마감»을 돌리면 D는 직전 KR 세션(예: 9/23)인데, 간밤 US는
    그 다음 세션(9/23 미국장)까지 이미 끝나 있다 → YF_US_CUT(asof.py uscut)로 따로 받는다."""
    return os.environ.get("YF_US_CUT") or _asof()


def _asof_trim(df, symbol, interval):
    asof = _us_cut()
    if df is None or getattr(df, "empty", True) or interval != "1d" or not asof or _is_kr(symbol):
        return df
    try:
        ds = df.index.strftime("%Y-%m-%d").values
        out = df[ds < asof]              # 비KR: 절단일 «미만» = 간밤(직전 완결 세션)
        return out if not out.empty else df
    except Exception:
        return df


def _chart(symbol, rng="2y", interval="1d"):
    # 캐시는 raw로 저장하고(회차 asof에 오염되지 않게), 반환 시점에만 기준일로 절단한다.
    return _asof_trim(_chart_raw(symbol, rng, interval), symbol, interval)


# ── ★v61 병렬 캐시 워밍 ──────────────────────────────────────
def prefetch_many(pairs, workers=None):
    """(symbol, range, interval) 목록을 스레드풀로 병렬 수집해 _MEM·디스크 캐시를 채운다.
    이후 직렬 hist()/download() 호출은 전부 캐시 히트가 되어 즉시 반환된다.
    반환값·DataFrame 형태·절단 로직은 기존과 동일 — 오직 «수집 순서»만 병렬."""
    seen, todo = set(), []
    for p in pairs:
        s, r, i = (list(p) + ["1d"])[:3] if len(p) == 2 else p
        k = (str(s), r, i)
        if k in seen:
            continue
        seen.add(k)
        todo.append((s, r, i))
    ok = 0
    w = max(1, workers or _CONC)
    if yahoo_down() or os.environ.get("YF_FORCE_ALT") == "1":
        w = max(w, 16)                              # ★v72 대체 경로(네이버·나스닥·KRX)는 야후 속도 제한과 무관 — 동시 수 확대
    with ThreadPoolExecutor(max_workers=w) as ex:
        futs = [ex.submit(_chart_raw, s, r, i) for (s, r, i) in todo]
        for f in futs:
            try:
                df = f.result()
                if df is not None and not getattr(df, "empty", True):
                    ok += 1
            except Exception:
                pass
    return ok


def _install():
    import yfinance as yf

    def history(self, period="1mo", interval="1d", start=None, end=None,
                auto_adjust=False, actions=True, prepost=False, **kw):
        sym = getattr(self, "ticker", None) or getattr(self, "_ticker", None)
        df = _chart(sym, period or "1mo", interval)
        if df.empty:
            return df
        if auto_adjust and "Adj Close" in df.columns:
            f = (df["Adj Close"] / df["Close"]).replace([np.inf, -np.inf], np.nan).fillna(1.0)
            for c in ("Open", "High", "Low", "Close"):
                df[c] = df[c] * f
        return df.copy()

    yf.Ticker.history = history

    class _FI(dict):
        def __getitem__(self, k):
            raise KeyError(k)
        def get(self, k, d=None):
            return d
    try:
        yf.Ticker.fast_info = property(lambda self: _FI())
    except Exception:
        pass
    yf.Ticker.get_info = lambda self, *a, **k: {}
    try:
        yf.Ticker.info = property(lambda self: {})
    except Exception:
        pass

    def download(tickers, period="1mo", interval="1d", group_by="column",
                 auto_adjust=False, threads=True, progress=False, **kw):
        if isinstance(tickers, str):
            tickers = tickers.replace(",", " ").split()
        tickers = [t for t in tickers if t]
        # ★v61 threads=True면 병렬로 캐시 워밍(원래 무시되던 인자를 실제로 존중).
        if threads and len(tickers) > 1:
            prefetch_many([(t, period, interval) for t in tickers])
        frames = {}
        for t in tickers:                       # 워밍 후엔 전부 캐시 히트 → 즉시
            try:
                d = _chart(t, period, interval)
            except Exception:
                d = pd.DataFrame()
            if auto_adjust and not d.empty and "Adj Close" in d.columns:
                f = (d["Adj Close"] / d["Close"]).replace([np.inf, -np.inf], np.nan).fillna(1.0)
                for c in ("Open", "High", "Low", "Close"):
                    d[c] = d[c] * f
            frames[t] = d
        if len(tickers) == 1:
            return frames[tickers[0]]
        good = {t: d for t, d in frames.items() if not d.empty}
        if not good:
            return pd.DataFrame()
        return pd.concat(good, axis=1)

    yf.download = download
    if os.environ.get("BRIEF_QUIET") != "1":
        print(f"  [adapter] yfinance → 야후 v8 직접호출(영구캐시·인트라데이스킵·동시수집 {_CONC}스레드)", file=sys.stderr)


try:
    _install()
except Exception as _e:
    print(f"  [adapter] 설치 실패(무시): {_e}", file=sys.stderr)


# ════════════════════════════════════════════════════════════
# ★v69 KR 개별종목 일봉 «고정 경로» — 돌파 레이더(screen_plus.py)·스크린 백테스트가 이 두 함수만 쓴다.
#   검증된 경로만 코드에 박는다(회차마다 소스를 고르지 않는다):
#   ① 야후 v8(.KS/.KQ) 2년 일봉 — 과거 봉 = 정규장 공식 종가(2026-09·11 다음/네이버 정규장 체인과 일치 확인)
#   ② ①이 비거나 실패 → FinanceDataReader(네이버) 일봉
#   ③ 최신 세션 봉 → 다음 시세 API «regularTradePrice»(정규장 종가)와 대조·정정(regular_reconcile)
#   ✗ 포털 일별 «종가»·tradePrice(NXT 시간외 최종가) — 쓰지 않는다
#   ✗ fdr.StockListing(KRX 시세표)의 Close/Volume — 장중 스냅샷이 남아 있다. 시총 순위에만 쓴다
#     (2026-11-27 17:45 실측 삼성전자: 야후 179,100 = 다음 regularTradePrice 179,100 · 다음 tradePrice(NXT) 179,200
#      · 네이버 NXT 179,000 · KRX 시세표 178,500(스냅샷) — 야후·다음 정규장 두 소스 일치, SK하이닉스·한진칼도 일치)
# ════════════════════════════════════════════════════════════
def _tz_naive(df):
    if df is None or df.empty:
        return df
    d = df.copy()
    idx = pd.to_datetime(d.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    d.index = idx.normalize()
    d = d[~d.index.duplicated(keep="last")]
    return d


def kr_daily(sym, cut=None, rng="2y"):
    """→ (DataFrame[Open,High,Low,Close,Volume] tz-naive, 'yahoo'|'naver') · cut(YYYY-MM-DD) 이하 봉만."""
    df, how = None, None
    try:
        df = _tz_naive(_chart_raw(sym, rng, "1d"))
        how = "yahoo"
    except Exception:
        df = None
    if df is None or df.empty or len(df) < 30:
        try:
            import FinanceDataReader as fdr
            start = (pd.Timestamp.today() - pd.Timedelta(days=760 if rng == "2y" else 1900)).strftime("%Y-%m-%d")
            f = fdr.DataReader(str(sym).split(".")[0], start)
            if f is not None and not f.empty:
                df, how = _tz_naive(f), "naver"
        except Exception:
            pass
    if df is None or df.empty:
        return None, None
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    df = df[df["Close"] > 0]
    if cut:
        df = df[df.index <= pd.Timestamp(cut)]
    return df, how


_DAUM_H = {"User-Agent": _UA, "Referer": "https://finance.daum.net/domestic"}


def daum_regular(code6):
    """다음 시세 → {'date','close'(정규장 종가),'open','high','low','volume','status'} 또는 None."""
    try:
        req = urllib.request.Request(f"https://finance.daum.net/api/quotes/A{code6}?summary=false&changeStatistics=false", headers=_DAUM_H)
        with urllib.request.urlopen(req, timeout=10) as r:
            q = json.loads(r.read())
    except Exception:
        return None
    st = str(q.get("marketStatus") or "")
    px = q.get("regularTradePrice")
    if not px and not q.get("afterMarketAvailable") and st not in ("OPEN", "PRE_MARKET"):
        px = q.get("tradePrice")                     # NXT 미거래 종목 — 체결가 = 정규장 종가
    if not px:
        px = q.get("prevClosingPrice")               # 새 세션 시작 전후 — 정규장 종가는 prev 쪽(호출측이 날짜로 판단)
    if not px or not q.get("date"):
        return None
    return {"date": str(q["date"])[:10], "close": float(px), "prev": float(q.get("prevClosingPrice") or 0),
            "open": float(q.get("openingPrice") or px),
            "high": float(q.get("highPrice") or px), "low": float(q.get("lowPrice") or px),
            "volume": float(q.get("accTradeVolume") or 0), "status": st}


def regular_reconcile(df, q, sess):
    """세션 sess(YYYY-MM-DD) 봉을 다음 정규장 종가 q와 맞춘다 → (df, None|'fix'|'add'|'skip').
       q['date'] == sess → regularTradePrice · q['date']가 sess 다음 세션(q['prev_session'] == sess) → prevClosingPrice."""
    if q and q["date"] > sess and q.get("prev") and q.get("prev_session") == sess:
        q = {**q, "date": sess, "close": q["prev"], "open": None}     # 다음 세션 시작 후 = prevClosingPrice가 sess 공식 종가
    if not q or q["date"] != sess or df is None or df.empty:
        return df, "skip"
    ts = pd.Timestamp(sess)
    if ts not in df.index:
        if df.index[-1] < ts and q.get("open"):
            row = {"Open": q["open"], "High": max(q["high"], q["close"]), "Low": min(q["low"], q["close"]),
                   "Close": q["close"], "Volume": q["volume"]}
            return pd.concat([df, pd.DataFrame([row], index=[ts])]).sort_index(), "add"
        return df, "skip"
    if abs(df.at[ts, "Close"] / q["close"] - 1) > 1e-6:
        df = df.copy()
        df.at[ts, "Close"] = q["close"]
        df.at[ts, "High"] = max(df.at[ts, "High"], q["close"])
        df.at[ts, "Low"] = min(df.at[ts, "Low"], q["close"])
        return df, "fix"
    return df, None

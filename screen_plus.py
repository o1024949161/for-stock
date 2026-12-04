# -*- coding: utf-8 -*-
"""
screen_plus.py — ★v69 «돌파 레이더» (코스피 시총 상위 200 + 코스닥 시총 상위 200 · 개별 종목만)

  python3 screen_plus.py D [장전|마감]   → screen.json (build.py ⑦ 페이지 · gate.py G20이 읽는다)

조건 (사용자 지정 2026-11-27):
  ① 거래량   — 최근 3거래일 모두 거래량 25만 주 이상
  ② 구름대   — 20일선이 일봉 일목 구름 상단을, 또는 20주선이 주봉 일목 구름 상단을
                 · 상승 돌파: 일봉 최근 5거래일 / 주봉 최근 2주 안에 아래→위로 넘어섬
                 · 돌파 임박: 아직 상단 아래지만 거리 3% 이내이고 이평선이 오르는 중(일 5봉 전 / 주 2봉 전보다 높음)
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
UNIV_CACHE = os.path.join(HERE, "screen_universe.json")
OUT = os.path.join(HERE, "screen.json")
try:
    from zoneinfo import ZoneInfo
    _KST = ZoneInfo("Asia/Seoul")
except Exception:
    _KST = dt.timezone(dt.timedelta(hours=9))

COND_TXT = {
    "c1": f"최근 3거래일 모두 거래량 {VOL_MIN:,}주 이상",
    "c2": f"20일선(일봉) 또는 20주선(주봉)이 일목 구름 상단을 상승 돌파(일 {CROSS_D}일·주 {CROSS_W}주 이내) 또는 돌파 임박(상단 아래 {GAP_CLOUD:.0%} 이내·이평 상승 중)",
    "c3": f"전달 대비(21거래일 전) +{R1M:.0%} 이상 또는 전주 대비(5거래일 전) +{R1W:.0%} 이상",
    "c4": f"전고점(최근 {HI_WEEKS}주 고가 최고치, 최근 {HI_SKIP}거래일 제외) 아래 {HI_NEAR:.0%} 이내(돌파 임박) 또는 최근 3거래일 안 첫 돌파",
}


# ════════════════════════════════════════════════════════════
# 1) 유니버스 — KRX 종목 시세표(시총 순) · 7일 캐시 폴백
# ════════════════════════════════════════════════════════════
def _listing(mkt):
    import FinanceDataReader as fdr
    for i in range(6):
        try:
            d = fdr.StockListing(mkt)
            if d is not None and len(d) > 500:
                return d
        except Exception:
            pass
        time.sleep(2 + i)
    return None


def _clean(d):
    d = d.copy()
    d["Code"] = d["Code"].astype(str).str.zfill(6)
    nm = d["Name"].astype(str)
    bad = (d["Code"].str[-1] != "0") | nm.str.contains(r"(?:우$|우B$|[0-9]우$|우선주|스팩|리츠|SPAC)", regex=True, na=False)
    if "Dept" in d.columns:
        bad |= d["Dept"].astype(str).str.contains("SPAC", na=False)
    d = d[~bad].dropna(subset=["Marcap"])
    d = d.drop_duplicates("Code")
    return d.sort_values("Marcap", ascending=False)


def universe(log):
    """★v72: KRX 시세표 단일 소스 → kr_listing 다중 소스(KRX → 다음 → 네이버 → 주식수×종가) + 교차검증."""
    import kr_listing as KL
    out, srcs = {}, []
    for mkt, sfx in (("KOSPI", ".KS"), ("KOSDAQ", ".KQ")):
        d, s = KL.listing(mkt, log, top=TOP_N, clean=_clean)
        if d is None or len(d) == 0:
            log.append(f"{mkt} 시총 소스 전부 실패 → 캐시 폴백")
            continue
        d = d.head(TOP_N)
        out[mkt] = [{"name": str(r["Name"]), "code": r["Code"], "sym": r["Code"] + sfx,
                     "marcap": float(r["Marcap"])} for _, r in d.iterrows()]
        srcs.append(s)
        log.append(f"{mkt} 시총 상위 {len(out[mkt])}종(컷 {out[mkt][-1]['marcap']/1e12:.2f}조) — 소스 {s}")
    if len(out) == 2:
        json.dump({"date": dt.date.today().isoformat(), "u": out}, open(UNIV_CACHE, "w"), ensure_ascii=False)
        return out, "+".join(dict.fromkeys(srcs))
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
    return pd.DataFrame({"close": c, "ma20": ma20, "ctop": ctop, "st_d": st_d, "gap_d": gap_d,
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
    _, _, sa, sb = ichimoku_raw(w)
    a, b = cloud_at_today(sa, sb)
    ctop = pd.concat([a, b], axis=1).max(axis=1, skipna=False)
    st_w, gap_w = _cloud_state(ma20w, ctop, CROSS_W, 2)
    return pd.DataFrame({"ma20w": ma20w, "ctop_w": ctop, "st_w": st_w, "gap_w": gap_w})


def evaluate(df):
    """마지막 봉 기준 판정 dict."""
    if df is None or len(df) < 30:
        return None
    f = daily_frame(df).iloc[-1]
    w = weekly_frame(df)
    wl = w.iloc[-1] if len(w) else None
    st_w = (wl["st_w"] if wl is not None else "") or ""
    c2 = bool(f["st_d"] or st_w)
    r = {"close": float(f["close"]), "ma20": _f(f["ma20"]), "above20": bool(pd.notna(f["ma20"]) and f["close"] > f["ma20"]),
         "ctop_d": _f(f["ctop"]), "st_d": f["st_d"] or "", "gap_d": _f(f["gap_d"]),
         "ma20w": _f(wl["ma20w"]) if wl is not None else None, "ctop_w": _f(wl["ctop_w"]) if wl is not None else None,
         "st_w": st_w, "gap_w": _f(wl["gap_w"]) if wl is not None else None,
         "r1m": _f(f["r1m"]), "r1w": _f(f["r1w"]), "hi": _f(f["hi"]), "st_h": f["st_h"] or "",
         "gap_hi": _f(f["close"] / f["hi"] - 1) if pd.notna(f["hi"]) else None,
         "vol3": _f(f["vol3"]), "bars": int(len(df)),
         "c1": bool(f["c1"]), "c2": c2, "c3": bool(f["c3"]), "c4": bool(f["c4"])}
    r["n"] = sum(r[k] for k in ("c1", "c2", "c3", "c4"))
    r["tier"] = "A" if r["n"] == 4 else ("B" if r["c1"] and r["n"] == 3 else "")
    r["hist_short"] = len(df) < 130
    return r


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
        e = evaluate(df)
        if e is None:
            short.append(x["name"]); continue
        e.update({"name": x["name"], "code": x["code"], "mkt": m, "marcap": x["marcap"],
                  "last": df.index[-1].strftime("%Y-%m-%d")})
        rows.append(e)
    bars_through = max(last_dates, key=lambda k: (last_dates[k], k)) if last_dates else None
    stale = [r["name"] for r in rows if bars_through and r["last"] < bars_through]
    key = lambda r: (-r["n"], -(r["r1m"] or -9))
    A = sorted([r for r in rows if r["tier"] == "A"], key=key)
    B = sorted([r for r in rows if r["tier"] == "B"], key=key)
    cnt = {k: sum(1 for r in rows if r[k]) for k in ("c1", "c2", "c3", "c4")}
    out = {"asof": D, "mode": mode, "bars_through": bars_through, "generated": dt.datetime.now(_KST).isoformat(timespec="seconds"),
           "universe": {m: len(U.get(m, [])) for m in ("KOSPI", "KOSDAQ")}, "universe_src": usrc,
           "scanned": len(rows), "src": src, "fail": fail, "short": short, "stale": stale,
           "cond": COND_TXT, "counts": cnt,
           "tierA": A, "tierB": B,
           "n_by_mkt": {m: {"A": sum(1 for r in A if r["mkt"] == m), "B": sum(1 for r in B if r["mkt"] == m)} for m in ("KOSPI", "KOSDAQ")},
           "log": log}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"⑦ 돌파 레이더 {D}({mode}) 봉 {bars_through}까지 · 스캔 {len(rows)}/{len(items)} · "
          f"A {len(A)}종 · B {len(B)}종 (코스피 {out['n_by_mkt']['KOSPI']} · 코스닥 {out['n_by_mkt']['KOSDAQ']}) · "
          f"소스 {src} · 조회 실패 {len(fail)}" + (f" {fail[:5]}" if fail else ""))
    return out


if __name__ == "__main__":
    D = sys.argv[1] if len(sys.argv) > 1 else None
    if not D:
        sys.exit("사용법: python3 screen_plus.py YYYY-MM-DD [장전|마감]")
    mode = sys.argv[2] if len(sys.argv) > 2 else ("마감" if dt.datetime.now(_KST).time() >= dt.time(15, 40) else "장전")
    os.environ.setdefault("YF_ASOF", D)
    run(D, mode)

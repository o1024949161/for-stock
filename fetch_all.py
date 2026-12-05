# -*- coding: utf-8 -*-
"""
fetch_all.py — 실측 수집 1회 실행으로 data.json 생성.
"""
import yfinance as yf, pandas as pd, numpy as np, json, io, subprocess, warnings
warnings.filterwarnings("ignore")
from lib_ind import *
from lib_ind import expected_edge, enh_gate, pick_metrics
import lib_ind as L_
import pick_engine as PE
import pick_plus as PP
import config as C

import sys as _sys, time as _time
ASOF_PIN = _sys.argv[1] if len(_sys.argv) > 1 else None
if ASOF_PIN:                     # ★v57 어댑터에 기준일 전달 — 비KR(간밤 US)을 D 미만으로 자동 절단
    import os as _os; _os.environ["YF_ASOF"] = ASOF_PIN

import lib_idx
import os as _os2
import yf_adapter as _AD
QUIET = _os2.environ.get("BRIEF_QUIET") == "1"
FIXLOG = []

def _warm(pairs):
    try:
        return _AD.prefetch_many(pairs)
    except Exception:
        return 0

# ★v61 주의: 매크로·지수(^KS200/^VIX3M 등)는 불안정 티커라 재시도·프록시 복원이 «매번 새 요청»에
#   의존한다. 이들은 병렬 워밍하지 않고 원래 직렬 경로 그대로 둔다 — 병렬화는 병목인 «유니버스
#   300종»에만 적용한다(아래 universe 로드 후). 이렇게 해야 정확도·복원 로직이 1도 안 흔들린다.

def _intraday_daily(t):
    for iv in ("5m", "1h"):
        try:
            x = yf.Ticker(t).history(period="7d", interval=iv, auto_adjust=False)
            if x is None or len(x) == 0:
                continue
            x = x.dropna(subset=["Close"])
            g = x.groupby(x.index.normalize())
            return pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(),
                                 "Low": g["Low"].min(), "Close": g["Close"].last(),
                                 "Volume": g["Volume"].sum()})
        except Exception:
            continue
    return None

def _fill_lagging_session(t, d):
    try:
        agg = _intraday_daily(t)
        if agg is None or len(agg) == 0:
            return d
        last = d.index[-1].normalize()
        today = pd.Timestamp.now(tz=d.index.tz).normalize()
        add = agg[(agg.index > last) & (agg.index < today)]
        if len(add) == 0:
            return d
        for ts, r in add.iterrows():
            for col in d.columns:
                if col in ("Open", "High", "Low", "Close"):
                    d.loc[ts, col] = float(r[col])
                elif col == "Adj Close":
                    d.loc[ts, col] = float(r["Close"])
                elif col == "Volume":
                    d.loc[ts, col] = float(r["Volume"])
                else:
                    d.loc[ts, col] = 0.0
        d = d.sort_index()
        FIXLOG.append({"item": f"{t} 일봉 지연", "kind": "보정(동일 제공자 인트라데이)",
            "detail": f"<b>시도</b>: yfinance 일봉 {t} — 최종 유효 {last.strftime('%Y-%m-%d')}로 "
                      f"직전 확정 거래일 누락(개별 종목 일봉은 정상 → 지수 피드 지연). "
                      f"<b>반환</b>: 같은 yfinance 인트라데이(5분봉) 종료 세션 집계로 "
                      f"{', '.join(x.strftime('%m/%d') for x in add.index)} 봉 복원 "
                      f"(종가 {float(add['Close'].iloc[-1]):,.2f}). "
                      f"<b>대체</b>: 외부 사이트 값 이식 아님 — 동일 제공자 실측 재집계."})
        return d
    except Exception:
        return d

PREFETCH = {}

def prefetch(tickers, per="2y", chunk=50):
    tickers = [t for t in dict.fromkeys(tickers) if t not in PREFETCH]
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i+chunk]
        try:
            bulk = yf.download(part, period=per, group_by="ticker", threads=True,
                               auto_adjust=False, progress=False)
        except Exception:
            continue
        for t in part:
            try:
                d = bulk[t] if len(part) > 1 else bulk
                d = d.dropna(subset=["Close"])
                if str(t).endswith((".KS", ".KQ")):       # ★v70 코스닥 보유 종목도 공식 종가 대조
                    d = _apply_official(t, d.copy())
                if len(d) > 120:
                    PREFETCH[t] = d
            except Exception:
                pass


OFFICIAL = {}          # ★v62 KR 개별종목 공식 OHLC(다음 KRX × 네이버 대조) — ticker → {date: row}
OFFSTAT = {"fixed": 0, "bars": 0, "tick": set(), "ex": []}


def _apply_official(t, d):
    """★v62 야후 .KS 종가를 «정규장 공식 종가»(다음·네이버 전일종가 체인 일치분)와 대조.
    다를 때만 종가를 공식값으로 정정한다(시·고·저·거래량은 야후 유지 — 포털 OHLC는 NXT 시간외가 섞여 쓰지 않는다)."""
    rows = OFFICIAL.get(t)
    if not rows or d is None or len(d) == 0:
        return d
    try:
        idx = {ts.strftime("%Y-%m-%d"): ts for ts in d.index}
        for ds, r in rows.items():
            ts = idx.get(ds)
            if ts is None:
                continue
            OFFSTAT["bars"] += 1
            cur = float(d.at[ts, "Close"])
            if abs(cur / r["close"] - 1) > 0.0005:
                OFFSTAT["fixed"] += 1; OFFSTAT["tick"].add(t)
                if len(OFFSTAT["ex"]) < 3:
                    OFFSTAT["ex"].append(f"{t} {ds} {cur:,.0f}→{r['close']:,.0f}")
                d.at[ts, "Close"] = r["close"]
                if "Adj Close" in d.columns:
                    d.at[ts, "Adj Close"] = r["close"]
                d.at[ts, "High"] = max(float(d.at[ts, "High"]), r["close"])
                d.at[ts, "Low"] = min(float(d.at[ts, "Low"]), r["close"])
    except Exception:
        pass
    return d


def hist(t, per="2y", _tries=3):
    d = None
    _best = None
    for i in range(_tries):
        try:
            d = yf.Ticker(t).history(period=per, auto_adjust=False)
            if d is not None and len(d) > 0:
                if _best is None or len(d) > len(_best):
                    _best = d
                if per not in ("2y", "1y") or len(d) >= 100:
                    break
        except Exception:
            d = None
        _time.sleep(1.2 * (i + 1))
    d = _best if (_best is not None and (d is None or len(_best) > len(d))) else d
    if d is None or len(d) == 0:
        raise RuntimeError(f"[hist] {t} 빈 응답 — {_tries}회 재시도 실패(§8 기록 후 상위에서 대체 처리)")
    d = d[~d.index.duplicated()].dropna(subset=["Close"])
    d = _fill_lagging_session(t, d)
    d = lib_idx.reconcile(t, d, FIXLOG, ASOF_PIN)
    if str(t).endswith((".KS", ".KQ")):
        d = _apply_official(t, d.copy())
    if ASOF_PIN:
        d = _pin_cut(d, t)
    return d

def _pin_cut(d, t):
    """★v62.2 KR은 기준일 D 이하, 비KR(간밤 US)은 YF_US_CUT 미만으로 절단(추석 등 KR 휴장일 저녁에 최신 US 세션 반영)."""
    import os as _o
    idx = pd.to_datetime(d.index).tz_localize(None).normalize()
    ts = str(t).upper()
    kr = ts.endswith(".KS") or ts.endswith(".KQ") or ts in ("^KS11", "^KQ11", "^KS200", "KRW=X")
    uc = _o.environ.get("YF_US_CUT")
    if not kr and uc and uc > ASOF_PIN:
        return d[idx < pd.Timestamp(uc)]
    return d[idx <= pd.Timestamp(ASOF_PIN)]

def ret(c, n):
    return float(c.iloc[-1]/c.iloc[-1-n] - 1) if len(c) > n else 0.0

OUT = {"log8": []}

# ★v62 KR 공식 OHLC를 «백그라운드 스레드»로 먼저 받아 둔다(매크로 수집과 겹쳐서 임계경로에서 뺀다)
import threading as _th
_OFF_RES = {}
def _off_worker(tks):
    try:
        import fetch_kr_extra as _F
        _OFF_RES["r"] = _F.kr_official(sorted(tks), ASOF_PIN or "9999-12-31")
    except Exception as _e:
        _OFF_RES["err"] = str(_e)
try:
    _seed = json.load(open("universe_cache.json", encoding="utf-8"))
    _seed_kr = set((_seed.get("kr") or {}).values()) if isinstance(_seed.get("kr"), dict) else set()
except Exception:
    _seed_kr = set()
_seed_kr |= set(C.KR_UNIVERSE.values()) | {tk for m in C.SECTORS.values() for _, tk in m} \
            | {t for _, _, t, cur in C.WATCH if cur == "₩"}
_OFF_T = _th.Thread(target=_off_worker, args=(_seed_kr,), daemon=True); _OFF_T.start()
if ASOF_PIN:
    OUT["log8"].append({"item": "기준일 고정(as-of)", "kind": "정상",
        "detail": f"<b>시도</b>: 모든 시계열을 <b>{ASOF_PIN}</b> 이하로 절단해 회차를 재현. "
                  f"<b>반환</b>: 정상. <b>대체</b>: 불필요 — 지난 회차 동일 조건 재현·검증용(v40 신설)."})

MACRO_PROXY = {"KOSPI200": "069500.KS"}

def hist_nocut(t, per="2y", _tries=3):
    _p = ASOF_PIN
    globals()["ASOF_PIN"] = None
    try:
        return hist(t, per, _tries)
    finally:
        globals()["ASOF_PIN"] = _p

def _rebuild_from_proxy(k, t, d, stale=False):
    p = MACRO_PROXY.get(k)
    if not p:
        agg = _intraday_daily(t)
        if agg is not None and len(agg) >= 2:
            anchor = float(d["Close"].iloc[-1])
            agg = agg[agg.index.normalize() <= d.index[-1].normalize()]
            agg.loc[agg.index[-1], "Close"] = anchor
            FIXLOG.append({"item": f"{t} 일봉 이력 결손", "kind": "보정(동일 제공자 인트라데이 복원)",
                "detail": f"<b>시도</b>: yfinance {t} 일봉 요청 → 1행만 반환(이력 결손, 3회 재현). "
                          f"<b>반환</b>: 최신 실측 종가 {anchor:,.2f}는 유효. "
                          f"<b>대체</b>: 같은 yfinance 인트라데이(5분봉)에서 종료 세션 {len(agg)}개를 "
                          f"일봉으로 재집계해 직전 대비 등락률만 복원. "
                          f"20일선·52주 고점은 표본 부족 → 해당 칸 참고용."})
            return agg
        return d
    raw = hist_nocut(t, "2y")
    e_raw = hist_nocut(p, "2y")
    e = e_raw["Close"]
    ri, ei = raw.index.normalize(), e.index.normalize()
    common = [x for x in ri if (ei == x).any()]
    if common:
        anchor_d = max(common)
        e_at = float(e[ei == anchor_d].iloc[0])
    else:
        # ★v61 강건화: ^KS200이 1행짜리(겹치는 날짜 없음)로 와도 복원한다 —
        #   ^KS200 최신 실측값을 KODEX200의 최근접(≤) 날짜에 앵커링(롤포워드). 값은 ETF 실측 스케일.
        anchor_d = ri.max()
        _le = ei[ei <= anchor_d]
        _use = _le.max() if len(_le) else ei.max()
        e_at = float(e[ei == _use].iloc[0])
    scale = float(raw["Close"][ri == anchor_d].iloc[0]) / e_at
    s = (e * scale).to_frame("Close")
    for col in ("Open", "High", "Low"):
        s[col] = s["Close"]
    s["Volume"] = 0.0
    if ASOF_PIN:
        s = _pin_cut(s, t)
    FIXLOG.append({"item": f"{t} 일봉 {'지연' if stale else '이력 결손'}", "kind": "보정(추종 ETF 스케일 복원)",
        "detail": f"<b>시도</b>: yfinance {t} 일봉 요청(6mo·2y·3회 재시도). <b>반환</b>: "
                  f"요청마다 <b>1행짜리 응답</b>과 <b>{anchor_d.strftime('%Y-%m-%d')}까지의 절단본</b>이 번갈아 반환되는 "
                  f"불안정 상태 — 이 티커만의 재현되는 결함이다. "
                  f"<b>대체</b>: 추종 ETF <b>KODEX200({p})</b> 실측 시계열에 "
                  f"공통 최종일 {anchor_d.strftime('%Y-%m-%d')} 기준 계수 {scale:.6f}를 곱해 전 구간 복원 "
                  f"(v37 「KODEX200 롤포워드」 규격의 확장). ETF 추적오차가 섞이므로 20일선·52주 고점은 참고용이며, "
                  f"등락률·야간선물 베이시스 판정에는 영향이 없다."})
    return s

mac = {}
for k, t in C.MACRO.items():
    try:
        d = hist(t, "6mo")
        if len(d) < 2:
            try:
                d2 = hist(t, "2y")
                if len(d2) >= 2:
                    d = d2.iloc[-130:]
            except Exception:
                pass
        if k in MACRO_PROXY and "코스피" in mac:
            _stale = (len(d) < 2) or (d.index[-1].strftime("%Y-%m-%d") < mac["코스피"]["date"])
            if _stale:
                d = _rebuild_from_proxy(k, t, d, stale=(len(d) >= 2))
        elif len(d) < 2:
            d = _rebuild_from_proxy(k, t, d)
        c = d["Close"]
        if len(d) < 2: raise ValueError("empty")
        mac[k] = {"ticker": t, "date": d.index[-1].strftime("%Y-%m-%d"),
                  "close": float(c.iloc[-1]), "prev": float(c.iloc[-2]),
                  "chg_pct": float(c.iloc[-1]/c.iloc[-2]-1)*100,
                  "ma20": float(c.rolling(20, min_periods=1).mean().iloc[-1]),
                  "hi252": float(d["High"].max())}
    except Exception as e:
        mac[k] = {"err": str(e)}
        OUT["log8"].append({"item": k, "kind": "실패", "detail": f"yfinance {t} → {e}"})
mac = lib_idx.macro_fix(mac, FIXLOG)
OUT["macro"] = mac

try:
    ks_date = mac["코스피"]["date"]
    if mac["KOSPI200"]["date"] != ks_date:
        last200 = mac["KOSPI200"]["date"]
        etf = hist("069500.KS", "6mo")["Close"]
        e_at = float(etf.loc[etf.index.strftime("%Y-%m-%d") == last200].iloc[0])
        e_now = float(etf.iloc[-1])
        est = mac["KOSPI200"]["close"] * (e_now / e_at)
        mac["KOSPI200"]["estimated"] = est
        mac["KOSPI200"]["stale_date"] = last200
        mac["KOSPI200"]["method"] = "KODEX200 롤포워드"
        OUT["log8"].append({"item": "^KS200", "kind": "보정(실측 ETF)",
            "detail": f"yfinance 최종 유효값 {last200}({mac['KOSPI200']['close']:,.2f}) — 갱신 지연. "
                      f"KODEX200(069500.KS) {e_at:,.0f}→{e_now:,.0f} 등락으로 롤포워드 → {est:,.2f}. "
                      f"추정이 아니라 ETF 실측 기반 보정."})
    else:
        mac["KOSPI200"]["estimated"] = mac["KOSPI200"]["close"]
except Exception as e:
    OUT["log8"].append({"item": "^KS200", "kind": "실패", "detail": str(e)})

try:
    if mac["VIX3M"]["date"] != mac["VIX"]["date"]:
        OUT["log8"].append({"item": "^VIX3M", "kind": "지연값",
            "detail": f"최종 유효값 {mac['VIX3M']['date']} ({mac['VIX3M']['close']:.2f}) — 최근 행 NaN(알려진 현상). "
                      f"기간구조 비율에 '지연' 꼬리표 병기"})
except Exception:
    pass

fred = {}
for name, fid in C.FRED.items():
    try:
        r = subprocess.run(["curl", "-sL", "--max-time", "60",
                            f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fid}"],
                           capture_output=True, text=True)
        df = pd.read_csv(io.StringIO(r.stdout)); df.columns = ["date", "val"]
        df["val"] = pd.to_numeric(df["val"], errors="coerce"); df = df.dropna()
        fred[name] = {"id": fid, "date": str(df["date"].iloc[-1]),
                      "val": float(df["val"].iloc[-1]), "prev": float(df["val"].iloc[-2]),
                      "m1": float(df["val"].iloc[-22]) if len(df) > 22 else None}
    except Exception as e:
        fred[name] = {"err": str(e)}
        OUT["log8"].append({"item": f"FRED {fid}", "kind": "실패", "detail": str(e)})
OUT["fred"] = fred

ks  = hist("^KS11"); spx = hist("^GSPC")
ks_r20, spx_r20 = ret(ks["Close"], 20), ret(spx["Close"], 20)

def analyze(name, tk, bench20, bench_close=None):
    d = hist(tk)
    if len(d) < 130: return None
    c, h, l, o, v = d["Close"], d["High"], d["Low"], d["Open"], d["Volume"]
    sc, on, det = signals19(d, bench20)
    dual = dual_score(d, bench_close, on) if bench_close is not None else None
    _pm = pick_metrics(d)
    _mk = "KR" if tk.endswith((".KS", ".KQ")) else "US"
    _edge = expected_edge(dual)
    _pgate = enh_gate(dual, _pm, market=_mk)
    ub, mb, lb, _ = boll(c); r = rsi(c); a = atr(d)
    ml, ms, mh = macd(c); conv, base, sA, sB = ichimoku_raw(d)
    ca, cb = cloud_at_today(sA, sB)
    C_ = float(c.iloc[-1]); A = float(a.iloc[-1])
    hi22 = float(h.iloc[-22:].max()); hi60 = float(h.iloc[-60:].max()); hi252 = float(h.iloc[-252:].max())
    wk = c.resample("W").last().dropna()
    va20 = float(v.iloc[-20:].mean())
    try:
        _stp = stop_tiers({"close": C_, "atr": A, "atr_pct": A / C_ * 100,
                           "hi22": hi22, "bb_low": float(lb.iloc[-1]),
                           "conv": float(conv.iloc[-1]), "base": float(base.iloc[-1]),
                           "ma20": float(sma(c, 20).iloc[-1]), "cloud_bot": cb})
        _stop_px = float(min(v for _, _, v in _stp["tiers"]))
    except Exception:
        _stop_px = float(lb.iloc[-1])
    _tgt_px = float(hi252) if C_ < hi252 else float(C_ * (1 + 2 * A / C_))

    w = d.iloc[-60:]; ph = float(w["Close"].iloc[:30].max()); pr = float(r.iloc[-60:-30].max())
    # ★v62 주도성·수급·앵커드 VWAP·변동폭
    _rs = PP.rs_raw(c)
    _rs_lead = False
    try:
        if bench_close is not None:
            _b = bench_close.copy(); _b.index = pd.to_datetime(_b.index).tz_localize(None).normalize()
            _c = c.copy(); _c.index = pd.to_datetime(_c.index).tz_localize(None).normalize()
            _rl = (_c / _b.reindex(_c.index, method="ffill")).dropna()
            _rs_lead = bool(len(_rl) > 200 and _rl.iloc[-1] >= _rl.tail(252).max() * 0.98
                            and (C_ / hi252 - 1) * 100 < -3)
    except Exception:
        pass
    def _avwap(i0):
        _w = d.iloc[i0:]; _tp = (_w["High"] + _w["Low"] + _w["Close"]) / 3
        _vv = _w["Volume"].astype(float)
        return float((_tp * _vv).sum() / _vv.sum()) if _vv.sum() > 0 else None
    _n = min(120, len(d))
    _ilo = len(d) - _n + int(np.argmin(l.iloc[-_n:].values))
    _ihi = len(d) - _n + int(np.argmax(h.iloc[-_n:].values))
    _sig20 = float(c.pct_change().tail(20).std() * 100)
    return {
      "rs_raw": _rs, "rs_lead": _rs_lead, "ud20": PP.ud_ratio(d), "sig20": _sig20,
      "lo252": float(l.iloc[-252:].min()),
      "avwap_lo": _avwap(_ilo), "avwap_lo_d": d.index[_ilo].strftime("%Y-%m-%d"),
      "avwap_hi": _avwap(_ihi), "avwap_hi_d": d.index[_ihi].strftime("%Y-%m-%d"),
      "name": name, "ticker": tk, "date": d.index[-1].strftime("%Y-%m-%d"),
      "close": C_, "prev": float(c.iloc[-2]), "chg": float(C_/c.iloc[-2]-1)*100,
      "score": sc, "nsig": sum(1 for x in on.values() if x), "on": on, "det": det,
      "dual": dual, "edge": round(_edge, 2), "pick_gate": _pgate,
      "tgt_px": _tgt_px, "stop_px": _stop_px,
      "vs_ma120": round(_pm["vs120"], 1), "sl120": round(_pm["sl120"], 2),
      "turnover": _pm["turn20"], "turn_ratio": round(_pm["turn_ratio"], 2),
      "ma10": float(sma(c,10).iloc[-1]), "ma20": float(sma(c,20).iloc[-1]), "ma60": float(sma(c,60).iloc[-1]),
      "ema9": float(ema(c,9).iloc[-1]),
      "bb_up": float(ub.iloc[-1]), "bb_mid": float(mb.iloc[-1]), "bb_low": float(lb.iloc[-1]),
      "pb": float((C_-lb.iloc[-1])/(ub.iloc[-1]-lb.iloc[-1])),
      "rsi": float(r.iloc[-1]), "rsi_prev": float(r.iloc[-2]), "rsi_w": float(rsi(wk).iloc[-1]),
      "rsi_div": bool(C_ >= ph*0.99 and float(r.iloc[-1]) < pr - 3),
      "atr": A, "atr_pct": A/C_*100,
      "macd": float(ml.iloc[-1]), "macd_sig": float(ms.iloc[-1]),
      "macd_hist": float(mh.iloc[-1]), "macd_hist_prev": float(mh.iloc[-2]),
      "conv": float(conv.iloc[-1]), "base": float(base.iloc[-1]),
      "cloud_top": float(max(ca.iloc[-1], cb.iloc[-1])), "cloud_bot": float(min(ca.iloc[-1], cb.iloc[-1])),
      "bull_cloud": bool(ca.iloc[-1] > cb.iloc[-1]),
      "hi22": hi22, "hi60": hi60, "hi252": hi252,
      "gap_hi60": (C_/hi60-1)*100, "gap_hi252": (C_/hi252-1)*100,
      "vol": float(v.iloc[-1]), "vol_avg20": va20, "vol_ratio": float(v.iloc[-1])/va20 if va20 else 0,
      "ret5": ret(c,5), "ret20": ret(c,20), "ret60": ret(c,60),
      "vs_ma20": (C_/float(sma(c,20).iloc[-1])-1)*100,
      "vs_ma60": (C_/float(sma(c,60).iloc[-1])-1)*100,
    }

OUT["kr"], OUT["us"] = {}, {}
import universe as _UNI
UKR, UUS, ULOG, USRC = _UNI.load(n_kr=getattr(C, "UNIVERSE_N_KR", 150),
                                 n_us=getattr(C, "UNIVERSE_N_US", 150))
UMETA = _UNI.load_meta(list(UKR.values()) + list(UUS.values()), ULOG)
print(f"■ 유니버스[{USRC}] KR {len(UKR)}종 · US {len(UUS)}종")
for _l in ULOG:
    print("   ·", _l)
# ★v62 KR 공식 OHLC 로드(야후 NXT 혼입 종가 정정) — 프리페치·분석 전에
try:
    import fetch_kr_extra as _FXO
    _kr_all = set(UKR.values()) | _seed_kr
    _t0 = _time.time()
    _OFF_T.join(timeout=120)
    if "err" in _OFF_RES:
        raise RuntimeError(_OFF_RES["err"])
    _of = _OFF_RES.get("r") or {"bars": {}, "checked": 0, "agree": 0, "disagree": [], "fail": []}
    _miss = sorted(_kr_all - set(_of["bars"]) - set(_of["fail"]))
    if _miss:                                   # 캐시 밖 신규 편입 종목만 추가로
        _of2 = _FXO.kr_official(_miss, ASOF_PIN or "9999-12-31")
        _of["bars"].update(_of2["bars"]); _of["checked"] += _of2["checked"]; _of["agree"] += _of2["agree"]
        _of["disagree"] += _of2["disagree"]; _of["fail"] += _of2["fail"]
    for _t, _b in _of["bars"].items():
        OFFICIAL[_t] = {r["date"]: r for r in _b}
    _kx = dict(_of.get("krx") or {})
    if _miss and (_of2.get("krx") or {}).get("checked"):
        for _k in ("checked", "agree"):
            _kx[_k] = _kx.get(_k, 0) + _of2["krx"][_k]
        for _k in ("fixed", "added"):
            _kx[_k] = (_kx.get(_k) or []) + _of2["krx"][_k]
    OFFSTAT["meta"] = {k: _of[k] for k in ("checked", "agree")} | {"disagree": _of["disagree"][:5], "fail": _of["fail"][:5],
                                                                  "n": len(OFFICIAL), "sec": round(_time.time() - _t0),
                                                                  "krx": _kx}
except Exception as _e:
    OFFSTAT["meta"] = {"err": str(_e)}
prefetch(list(UKR.values()) + list(UUS.values()))
# ★v61 ADR·유동성 판정용 6mo도 병렬 워밍(직렬 재수집 제거) — 값·산출 불변, 순서만 병렬
_warm([(t, "6mo", "1d") for t in list(UKR.values()) + list(UUS.values())])
if not QUIET:
    print(f"■ 배치 프리페치 {len(PREFETCH)}종")
if USRC == "legacy":
    OUT["log8"].append({"item": "유니버스 폴백(legacy)", "kind": "경고",
        "detail": "<b>시도</b>: 시총 상위 150+150 조회. <b>반환</b>: 실패. "
                  "<b>대체</b>: 레거시 13+13종. <b class='warn'>이 회차 강화 선정은 신뢰도가 낮다.</b>"})

for n, t in UKR.items():
    x = analyze(n, t, ks_r20, ks["Close"])
    if x: OUT["kr"][n] = x
for n, t in UUS.items():
    x = analyze(n, t, spx_r20, spx["Close"])
    if x: OUT["us"][n] = x

OUT["holdings"] = {}
for _n, _p in getattr(C, "POSITIONS", {}).items():
    if _p.get("ccy") == "$" and _n not in OUT["us"]:
        _x = analyze(_n, _p.get("ticker", _n), spx_r20, spx["Close"])
        if _x: OUT["holdings"][_n] = _x
        else: OUT["log8"].append({"item": f"보유종목 {_n}", "kind": "실패", "detail": f"yfinance {_p.get('ticker')} 데이터 부족"})

PP.add_rs_pct(OUT["kr"]); PP.add_rs_pct(OUT["us"])
for _n, _x in OUT["holdings"].items():          # 보유 미장 종목이 유니버스 밖이면 US 분포에서 위치만 계산
    _vals = [v.get("rs_raw") for v in OUT["us"].values() if v.get("rs_raw") is not None]
    if _x.get("rs_raw") is not None and _vals:
        _x["rs_pct"] = int(max(1, min(99, round(sum(1 for v in _vals if v <= _x["rs_raw"]) / len(_vals) * 99))))

c = ks["Close"]; ub, mb, lb, _ = boll(c); conv, base, sA, sB = ichimoku_raw(ks)
ca, cb = cloud_at_today(sA, sB); K = float(c.iloc[-1])
OUT["kospi"] = {
  "close": K, "chg": float(K/c.iloc[-2]-1)*100,
  "ma10": float(sma(c,10).iloc[-1]), "ma20": float(sma(c,20).iloc[-1]), "ma60": float(sma(c,60).iloc[-1]),
  "bb_up": float(ub.iloc[-1]), "bb_mid": float(mb.iloc[-1]), "bb_low": float(lb.iloc[-1]),
  "pb": float((K-lb.iloc[-1])/(ub.iloc[-1]-lb.iloc[-1])), "rsi": float(rsi(c).iloc[-1]),
  "conv": float(conv.iloc[-1]), "base": float(base.iloc[-1]),
  "ctop": float(max(ca.iloc[-1], cb.iloc[-1])), "cbot": float(min(ca.iloc[-1], cb.iloc[-1])),
  "hi60": float(ks["High"].iloc[-60:].max()), "hi252": float(ks["High"].iloc[-252:].max()),
  "lo22": float(ks["Low"].iloc[-22:].min()),
  "ret5": ret(c,5)*100, "ret20": ret(c,20)*100,
  "recent": [{"d": ks.index[i].strftime("%m/%d"), "c": float(c.iloc[i]),
              "p": float(c.iloc[i]/c.iloc[i-1]-1)*100} for i in range(-10, 0)],
}

ks_w, ks_m = ret(c,5)*100, ret(c,20)*100
sec = {}
for s, mem in C.SECTORS.items():
    ws, ms = [], []
    for nm, tk in mem:
        try:
            d = hist(tk, "6mo")["Close"]
            if len(d) > 25: ws.append(ret(d,5)*100); ms.append(ret(d,20)*100)
        except Exception: pass
    if ws:
        w, m = float(np.mean(ws)), float(np.mean(ms))
        sec[s] = {"rep": ", ".join(x[0] for x in mem), "w": w, "m": m,
                  "rs_w": w-ks_w, "rs_m": m-ks_m}
OUT["sector"] = {"ks_w": ks_w, "ks_m": ks_m, "data": sec}

_T2G = {tk: nm for nm, tks in getattr(C, "THEMES", {}).items() for tk in tks}
for _pool in (OUT["kr"], OUT["us"]):
    byg = {}
    for k, x in _pool.items():
        mt = UMETA.get(x["ticker"], {})
        x["sector"] = mt.get("sector", "기타")
        x["industry"] = mt.get("industry", "기타")
        x["mcap"] = mt.get("cap", 0.0)
        x["group"] = _T2G.get(x["ticker"]) or x["industry"]
        byg.setdefault(x["group"], []).append(k)
    for g, mem in byg.items():
        if g == "기타" or len(mem) < 3:
            for k in mem:
                _pool[k]["leader"] = ""
            continue
        rc = sorted(mem, key=lambda k: -_pool[k]["mcap"])
        re_ = sorted(mem, key=lambda k: -(_pool[k].get("edge") or 0))
        for k in mem:
            ic, ir = rc.index(k) + 1, re_.index(k) + 1
            _pool[k]["leader"] = (f"{g} 대장주(시총{ic}위·기대수익{ir}위)"
                                  if (ic <= 3 and ir <= 3) else "")
            _pool[k]["group_n"] = len(mem)


# ★v65 강화 카드 선정 = 차트 망가짐 필터(주봉 먼저) → 합성 모멘텀 순위 (백테스트 채택 2026-10-07)
#   1단계 후보 풀(위 유니버스) → 2단계 차트 점수(chart_pick.scan) → 3단계 판독 에이전트가 후보 차트를 보고 3+3 선정
#   하드 필터·선정 점수 v49·6기둥 v2는 선정에 쓰지 않는다. enhance_kr/us는 «잠정»(차트 점수 상위)이며
#   run_finish의 apply_pick.py가 판독 결과(chart_pick.json)로 교체한다.
import chart_pick as CPK
_naive_close = PE._naive
OUT["regime"] = PE.market_regime(_naive_close(ks["Close"]))
OUT["chartscan"] = {}
# ★v66 보유 장부(brief_state.book) — 점검일(REBAL_WEEKS)에만 교체(버퍼 10위), 사이에는 비상 손절(−25%)만 반영.
#   장부가 없으면(첫 회차) 지난 회차 picks를 장부로 보고 오늘을 점검일로 처리한다.
import datetime as _dtb
try:
    _BS = json.load(open("brief_state.json", encoding="utf-8"))
except Exception:
    _BS = {}
_BOOK = _BS.get("book") or {}
_BSP = ((_BS.get("rounds") or [{}])[-1].get("picks")) or []
_asof_s = (OUT["kr"].get("삼성전자") or next(iter(OUT["kr"].values())))["date"]
_asof_d = _dtb.date.fromisoformat(_asof_s)
_RW = getattr(C, "REBAL_WEEKS", 2)
# ★v66 전략 가동 조건 — 지수(코스피·S&P500)가 REGIME_MA일선 위일 때만 가동(점검일 판정, 사이에는 직전 판정 유지)
_RM = getattr(C, "REGIME_MA", 200)
_REG = {}
for _mk2, _ser in (("kr", ks["Close"]), ("us", spx["Close"])):
    _ma = float(_ser.rolling(_RM).mean().iloc[-1]); _cl = float(_ser.iloc[-1])
    _REG[_mk2] = {"close": _cl, "ma": _ma, "on": bool(_cl > _ma), "gap": (_cl / _ma - 1) * 100, "ma_days": _RM,
                  "index": "코스피" if _mk2 == "kr" else "S&P500"}
# ★v68 강화 카드 제외 = «보유 종목»만, config.POSITIONS에서 매 회차 자동 계산(티커 기준 + 같은 회사 다른 클래스).
#   팔아서 POSITIONS에서 지우면 다음 회차부터 자동으로 후보 풀(시총 상위 150+150)에 복귀한다. 손으로 고치는 제외 목록 없음.
_HELD_TK = set()
for _pn, _pp in getattr(C, "POSITIONS", {}).items():
    _t = _pp.get("ticker") or ""
    _HELD_TK.add(_t)
    _HELD_TK.update(getattr(C, "EXCLUDE_ALIAS", {}).get(_t, ()))
def _auto_excl(pool):
    return {n for n, x in pool.items() if n in C.POSITIONS or x.get("ticker") in _HELD_TK}
# ★v71 넓은 후보 풀(선정 스캔 전용) — 국장 코스피+코스닥 거래량 20만·주가 1,000원·거래대금 10억 · 미장 거래대금 상위 300.
#   분석 유니버스(OUT["kr"/"us"], 시총 150+150)는 그대로 두고, 관찰 목록에 든 종목만 analyze()로 추가한다.
_WLOG = []
try:
    _WKR = _UNI.kr_wide(_asof_s, getattr(C, "KR_POOL", None), _WLOG)
except Exception as _e:
    _WKR = {n: {"ticker": x["ticker"], "close": x["close"]} for n, x in OUT["kr"].items()}
    _WLOG.append(f"국장 넓은 풀 실패({_e}) → 시총 150 유니버스로 대체")
try:
    _WUS = _UNI.us_wide(getattr(C, "UNIVERSE_N_US_POOL", 300), _WLOG)
except Exception as _e:
    _WUS = {n: {"ticker": x["ticker"]} for n, x in OUT["us"].items()}
    _WLOG.append(f"미장 넓은 풀 실패({_e}) → 시총 150 유니버스로 대체")
for _l in _WLOG:
    print("   ·", _l)
OUT["log8"].append({"item": "★v71 강화 카드 후보 풀", "kind": "해결" if _WKR and _WUS else "경고", "detail": " · ".join(_WLOG)})
def _getdf_kr(t):
    return Y_ADP.kr_daily(t, cut=_asof_s)[0]
def _getdf_us(t):
    return Y_ADP._tz_naive(Y_ADP._chart(t, "2y", "1d"))
import yf_adapter as Y_ADP
_NAME2TK = {**{n: x["ticker"] for n, x in OUT["kr"].items()}, **{n: x["ticker"] for n, x in OUT["us"].items()},
            **{p["name"]: p.get("ticker") for r_ in (_BS.get("rounds") or []) for p in (r_.get("picks") or []) if p.get("ticker")}}
def _yahoo_outage(why=False):
    """★v72 «야후 장애 회차» 판정 — 야후 다운 표식(연속 실패) · 시험 모드 · 이번 회차 대체 경로 성공 30건 이상.
    평소에도 야후 표기 문제(BRKB·BFB 등)로 대체 경로가 2~4건 쓰이므로 건수 기준을 둔다."""
    n = 0
    try:
        n = sum(1 for a in json.load(open("_altsrc_log.json", encoding="utf-8")) if a.get("bars"))
    except Exception:
        pass
    down = Y_ADP.yahoo_down()
    force = _os2.environ.get("YF_FORCE_ALT") == "1"
    hit = down or force or n >= 30
    if why:
        return ("야후 다운 표식" if down else "시험 모드" if force else "") + (f" · 대체 경로 {n}건" if n else "")
    return hit


for _mk, _pool, _wide in (("kr", OUT["kr"], _WKR), ("us", OUT["us"], _WUS)):
    _wide = dict(_wide)
    _ex = _auto_excl(_wide) | _auto_excl(_pool)      # ★v71 넓은 풀 + 분석 유니버스 양쪽의 보유 종목(ETF처럼 넓은 풀에 없는 보유도 표기)
    try:
        _bk = _BOOK.get(_mk) or {}
        _held = [p for p in (_bk.get("picks") or [])] or \
                [{"name": p["name"], "entry": p.get("entry") or p.get("close"), "entry_date": None} for p in _BSP if p.get("mk") == _mk]
        for p in _held:                              # ★v71 장부 종목이 넓은 풀에서 빠졌어도 점검·손절 판정을 위해 넣는다
            if p["name"] not in _wide and _NAME2TK.get(p["name"]):
                _wide[p["name"]] = {"ticker": _NAME2TK[p["name"]]}
        _held = [p for p in _held if p["name"] in _wide]
        _rule_new = (_BOOK.get("rule") != "v71")      # ★v71 규칙이 바뀐 첫 회차 = 점검일(옛 규칙 장부는 승계하지 않는다)
        if _rule_new:
            _held = []
        _held = [p for p in _held if p["name"] not in _ex]   # ★v68 장부 종목을 실제로 매수(보유)하면 장부에서 빼고 다음 순위로 채운다
        _last = _bk.get("rebal_date")
        _due = _rule_new or (not _last) or (_asof_d - _dtb.date.fromisoformat(_last)).days >= _RW * 7 - 3
        # ★v72 야후 장애 회차는 점검(교체)을 다음 회차로 미룬다(사용자 지정 2026-12-05) — 대체 경로 일봉은 1년 넘은 봉이
        #   포털 값이라 순위가 근사치다. 장부(_held)가 있을 때만 미룬다(첫 회차·규칙 변경 회차는 미룰 장부가 없다).
        _defer = False
        if _due and not _rule_new and _held and _yahoo_outage():
            _due, _defer = False, True
            OUT["log8"].append({"item": f"강화 카드 점검 연기({_mk})", "kind": "보정(대체 소스)",
                "detail": f"<b>시도</b>: 오늘은 점검일(직전 {_last}). <b>반환</b>: 야후 장애 회차({_yahoo_outage(True)}) — 대체 경로 일봉은 순위가 근사치. "
                          f"<b>대체</b>: 교체를 다음 회차로 미루고 보유 장부 유지(비상 손절 판정은 그대로)."})
        _prev = [p["name"] for p in _held]
        _R = CPK.scan(_wide, _getdf_kr if _mk == "kr" else _getdf_us, exclude=_ex, k=CPK.CAND_K, prev=_prev,
                      force=([] if _due else _prev), mk=_mk)
        # ★v71 관찰 목록·판독 후보에 든 종목은 카드·차트에 필요한 전체 분석을 붙인다(분석 유니버스 밖이면 새로 analyze)
        for _r in _R["all"]:
            if _r["name"] not in _pool:
                _x = analyze(_r["name"], _r["ticker"], ks_r20 if _mk == "kr" else spx_r20, (ks if _mk == "kr" else spx)["Close"])
                if _x:
                    _x.setdefault("group", (UMETA.get(_r["ticker"]) or {}).get("sector", "—") if isinstance(UMETA, dict) else "—")
                    _pool[_r["name"]] = _x
        _R["all"] = [r for r in _R["all"] if r["name"] in _pool]
        _R["cand"] = [r for r in _R["cand"] if r["name"] in _pool]
        _stopped = []
        _on = _REG[_mk]["on"] if _due else _bk.get("on", True)
        if _due:
            _default, _mode, _rdate = _R["default"], "점검일", _asof_s
        else:
            _default, _mode, _rdate = [], "유지", _last
            for p in _held:
                _c = (_pool.get(p["name"]) or {}).get("close") or float(( _getdf_kr if _mk == "kr" else _getdf_us)(_wide[p["name"]]["ticker"])["Close"].iloc[-1])
                if p.get("entry") and _c <= p["entry"] * (1 - CPK.em(_mk)):
                    _stopped.append({"name": p["name"], "entry": p["entry"], "close": _c})
                else:
                    _default.append(p["name"])
            for _r in _R["all"]:                     # 비상 손절로 빈자리 → 순위대로 채움(점검일 전 임시 편입)
                if len(_default) >= CPK.PICK_N:
                    break
                if _r.get("rank") and _r["name"] not in _default and _r["name"] not in [x["name"] for x in _stopped]:
                    _default.append(_r["name"])
        _next = (_dtb.date.fromisoformat(_rdate) + _dtb.timedelta(days=_RW * 7)).isoformat()
        if _defer:                                   # 미룬 점검 = 다음 거래일 회차
            try:
                import asof as _AS
                _next = _AS.next_trading(_asof_d).isoformat()
            except Exception:
                pass
        for _o in _R["cand"]:
            _o["default"] = _o["name"] in _default
            _o["kept"] = _o["name"] in _prev and _o["name"] in _default
        OUT["chartscan"][_mk] = {"cand": _R["cand"], "rank": _R["rank"], "week": _R["week"], "default": _default,
                                 "kept": [n for n in _default if n in _prev], "prev": _prev, "held": _held,
                                 "mode": _mode, "rebal_date": _rdate, "next_rebal": _next, "rebal_weeks": _RW,
                                 "on": bool(_on), "regime": _REG[_mk],
                                 "stopped": _stopped, "n_scanned": _R["n_scanned"], "n_pass": _R["n_pass"],
                                 "pool_n": len(_wide), "excluded": sorted(_ex), "stop_pct": CPK.em(_mk),
                                 "deferred": _defer}
        for _r in _R["all"]:
            _pool[_r["name"]]["chart"] = {k: _r.get(k) for k in ("score", "rank", "comp", "mom12_1", "mom6_1", "slope126", "chk", "nsig", "sig5", "ref", "trend",
                                                             "wscore", "dscore", "main", "main_w", "main_d",
                                                             "sig", "sig_w", "sig_d", "levels_w", "plan", "bars_since",
                                                             "w_partial", "w_last")}
            _pool[_r["name"]]["chart"].update({"default": _r["name"] in _default, "kept": _r["name"] in _prev and _r["name"] in _default})
    except Exception as _e:
        OUT["chartscan"][_mk] = {"cand": [], "rank": [], "week": [], "default": [], "kept": [], "prev": [], "held": [],
                                 "mode": "오류", "rebal_date": None, "next_rebal": None, "rebal_weeks": _RW, "stopped": [],
                                 "n_scanned": 0, "n_pass": 0, "err": str(_e), "pool_n": len(_wide), "excluded": sorted(_ex)}
        OUT["log8"].append({"item": f"선정 스캔({_mk})", "kind": "실패", "detail": str(_e)})
OUT["enhance_kr"] = list(OUT["chartscan"]["kr"]["default"])
OUT["enhance_us"] = list(OUT["chartscan"]["us"]["default"])
OUT["enhance_cand"] = {mk: [r["name"] for r in OUT["chartscan"][mk]["cand"]] for mk in ("kr", "us")}

OUT["watchlist_rev"] = {
  mk: sorted([{"name": k, "edge": x.get("edge"),
               "rev_score": (x.get("dual") or {}).get("rev_score"),
               "trend_score": (x.get("dual") or {}).get("trend_score"),
               "score19": x.get("score"), "band": (x.get("dual") or {}).get("band"),
               "band_note": (x.get("dual") or {}).get("band_note"),
               "char": (x.get("dual") or {}).get("char"),
               "rev_on": [s for s, v in ((x.get("dual") or {}).get("rev_on") or {}).items() if v],
               "leader": x.get("leader", ""), "gate": x.get("pick_gate", [])}
              for k, x in pool.items()
              if (x.get("dual") or {}).get("is_rev")
                 and (x.get("edge") or 0) >= getattr(L_, "ENH_MIN_EDGE", 0.5)
                 and not (x.get("dual") or {}).get("is_warn")
                 and "유동성 미달" not in (x.get("pick_gate") or [])],
             key=lambda d: -(d["edge"] or 0))[:6]
  for mk, pool in (("kr", OUT["kr"]), ("us", OUT["us"]))}

try:
    _fx = mac["원/달러"]["close"]
    _hr, _hw = {}, {}
    for _n, _p in C.POSITIONS.items():
        _x = OUT["kr"].get(_n) or OUT["us"].get(_n) or OUT["holdings"].get(_n)
        _s = hist(_x["ticker"], "1y")["Close"]
        _s.index = pd.to_datetime(_s.index).tz_localize(None).normalize()
        _hr[_n] = _s
        _hw[_n] = _x["close"] * _p["qty"] * (_fx if _p.get("ccy") == "$" else 1)
    _hdf = pd.DataFrame(_hr).dropna().pct_change().dropna().tail(120)
    _tot = sum(_hw.values())
    _pr = sum(_hdf[k] * (_hw[k] / _tot) for k in _hw)
    _base = float(_pr.std() * np.sqrt(252) * 100)
    EM = {"port_vol": round(_base, 1), "win": int(len(_pr)), "items": {}}
    for _n in OUT["enhance_cand"]["kr"] + OUT["enhance_cand"]["us"]:
        _x = OUT["kr"].get(_n) or OUT["us"].get(_n)
        _s = hist(_x["ticker"], "1y")["Close"]
        _s.index = pd.to_datetime(_s.index).tz_localize(None).normalize()
        _j = pd.concat([_pr.rename("p"), _s.pct_change().rename("s")], axis=1).dropna().tail(120)
        _c = float(np.corrcoef(_j["p"], _j["s"])[0, 1])
        _new = float((_j["p"] * 0.9 + _j["s"] * 0.1).std() * np.sqrt(252) * 100)
        EM["items"][_n] = {"corr": round(_c, 2),
                           "vol": round(float(_j["s"].std() * np.sqrt(252) * 100), 1),
                           "port_after": round(_new, 1), "delta": round(_new - _base, 1)}
    OUT["enhance_meta"] = EM
except Exception as e:
    OUT["enhance_meta"] = {"err": str(e)}
    OUT["log8"].append({"item": "강화 후보 분산 효과", "kind": "실패", "detail": str(e)})

print("■ ★v71 선정 — 국장 필터·추세 확인 → 5신호 개수 순 / 미장 필터 → 합성 모멘텀 순위 (최종 5+5는 판독 에이전트가 기본 선정을 확인):")
for _mk, _lab in (("kr", "국내"), ("us", "미국")):
    _cs = OUT["chartscan"][_mk]
    print(f"   {_lab}: 스캔 {_cs['n_scanned']}종 · 필터 통과 {_cs['n_pass']}종 · {_cs.get('mode')}(점검일 {_cs.get('rebal_date')} → 다음 {_cs.get('next_rebal')}) · 기본 선정 {_cs['default']} (유지 {_cs['kept']}) · 비상 손절 {[x['name'] for x in _cs.get('stopped', [])]}")
    for _r in _cs["cand"]:
        print(f"     - {_r.get('rank') or '순위 밖'}위 {_r['name']}: 합성 {_r['score']} · 12-1M {_r['mom12_1']*100:+.0f}% · 6-1M {_r['mom6_1']*100:+.0f}%")

_k2 = mac.get("KOSPI200", {})   # ★v61 최종 안전망 — KOSPI200 전면 실패라도 크래시 금지(코스피로 대체)
k200 = _k2.get("estimated") or _k2.get("close") or mac.get("코스피", {}).get("close")
nf = {"tier": None, "value": None, "chg": None, "note": ""}
try:
    r = subprocess.run(["curl", "-sL", "--max-time", "25", C.NF_TIER1], capture_output=True, text=True)
    j = json.loads(r.stdout)
    q, ss = j.get("quote", {}), j.get("session", {})
    px, vol = float(q["price"]), float(q.get("volume", 0))
    basis = abs(px / k200 - 1) * 100
    fails = []
    if ss.get("holiday_suspended") or ss.get("status") not in ("OPEN", "CLOSED_REGULAR", "CLOSED"):
        fails.append(f"세션={ss.get('status')}/휴장플래그={ss.get('holiday_suspended')}")
    if vol <= 0: fails.append("거래량 0(시드·플레이스홀더 의심)")
    if basis > C.NF_BASIS_MAX: fails.append(f"베이시스 {basis:.1f}% > {C.NF_BASIS_MAX}%")
    if not fails:
        nf = {"tier": 1, "value": px, "chg": float(q["change_pct"]), "src": "nfutures API",
              "basis": basis, "note": f"Tier1 실측 (베이시스 {basis:+.1f}%)"}
    else:
        OUT["log8"].append({"item": "코스피200 야간선물", "kind": "Tier1 게이트 탈락",
            "detail": f"<b>시도</b>: Tier1 정본 API 호출 성공(price {px:,.1f}, vol {vol:.0f}, "
                      f"session {ss.get('session_key')}). <b>반환</b>: 정합성 게이트 탈락 — {' / '.join(fails)}. "
                      f"현물 K200 {k200:,.2f} 대비 괴리 {basis:.1f}%. <b>대체</b>: Tier2 프록시."})
except Exception as e:
    OUT["log8"].append({"item": "코스피200 야간선물", "kind": "Tier1 호출 실패",
        "detail": f"<b>시도</b>: {C.NF_TIER1}. <b>반환</b>: {e}. <b>대체</b>: Tier2 프록시."})

if nf["tier"] is None:
    imp = (0.5*mac["필라델피아반도체(SOX)"]["chg_pct"] + 0.3*mac["나스닥"]["chg_pct"]
           + 0.2*mac["S&P500"]["chg_pct"])
    nf = {"tier": 2, "value": k200*(1+imp/100), "chg": imp, "src": "프록시",
          "note": "Tier2 프록시 추정 (0.5·SOX + 0.3·나스닥 + 0.2·S&P500)"}
OUT["night_futures"] = nf
OUT["night_futures_proxy"] = nf

# ★v62 시장 폭 확대 — 13종 표본 ADR → 시총 상위 150종(국장)·150종(미장) 폭 지표
def _breadth(uni, label):
    px = pd.DataFrame({n: hist(t, "6mo")["Close"] for n, t in uni.items()})
    px.index = pd.to_datetime(px.index).tz_localize(None).normalize()
    px = px[~px.index.duplicated(keep="last")]
    px = px.loc[:, px.notna().sum() >= max(60, int(len(px) * 0.8))].ffill().dropna()
    ch = px.pct_change().dropna()
    up = (ch > 0).sum(axis=1); dn = (ch < 0).sum(axis=1)
    adr = (up / dn.replace(0, np.nan)).fillna(float(px.shape[1]))
    a20 = (px > px.rolling(20).mean()).mean(axis=1) * 100
    a60 = (px > px.rolling(60).mean()).mean(axis=1) * 100
    # 52주 신고가·신저가(2년 프리페치 기준, 종가 기준 ±1% 이내)
    nh = nl = 0; nn = 0
    for n, t in uni.items():
        d2 = PREFETCH.get(t)
        if d2 is None or len(d2) < 200:
            continue
        cc = d2["Close"]
        if ASOF_PIN:
            cc = _pin_cut(cc, t)
        w = cc.tail(252); nn += 1
        if cc.iloc[-1] >= w.max() * 0.99: nh += 1
        if cc.iloc[-1] <= w.min() * 1.01: nl += 1
    return {"today": float(adr.iloc[-1]), "ma20": float(adr.rolling(20).mean().iloc[-1]),
            "up": int(up.iloc[-1]), "dn": int(dn.iloc[-1]), "n": int(px.shape[1]),
            "above20": round(float(a20.iloc[-1]), 1), "above20_5d": round(float(a20.iloc[-6]), 1),
            "above20_20d": round(float(a20.iloc[-21]), 1),
            "above60": round(float(a60.iloc[-1]), 1), "above60_20d": round(float(a60.iloc[-21]), 1),
            "nh": nh, "nl": nl, "nn": nn, "date": px.index[-1].strftime("%Y-%m-%d"),
            "note": f"{label} 시총 상위 {int(px.shape[1])}종 · 상승/하락 종목비 + 20·60일선 위 비율 + 52주 신고가/신저가"}
try:
    OUT["adr"] = _breadth(UKR, "코스피")
except Exception as e:
    OUT["log8"].append({"item": "시장 폭(국장)", "kind": "실패", "detail": str(e)})
try:
    OUT["breadth_us"] = _breadth(UUS, "미장")
except Exception as e:
    OUT["log8"].append({"item": "시장 폭(미장)", "kind": "실패", "detail": str(e)})

import glob, os
# ★v62 판단 채점표 — brief_state.json(프로젝트 지식에 회차마다 저장)에서 지난 추천·판단을 불러 채점한다
BS = None
try:
    BS = json.load(open("brief_state.json", encoding="utf-8"))
except Exception:
    BS = None
OUT["prev_state"] = (BS or {}).get("rounds", [None])[-1] if BS and BS.get("rounds") else None
if not OUT["prev_state"]:
    OUT["log8"].append({"item": "직전 회차 성과 검증", "kind": "최초 회차",
        "detail": "<b>시도</b>: brief_state.json 로드. <b>반환</b>: 없음(채점표 기록 시작 회차). "
                  "<b>대체</b>: 이번 회차 판단·추천을 기록 — 다음 회차부터 자동 채점."})

def _score_calls(bs):
    out = {"picks": [], "watch": [], "kospi": []}
    if not bs:
        return out
    _asof = ASOF_PIN or "9999-12-31"
    for rd in bs.get("rounds", [])[-15:]:
        d0 = rd.get("asof")
        if not d0 or d0 >= _asof:
            continue
        for pk in rd.get("picks", []):
            try:
                d = hist(pk["ticker"], "6mo")
                d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
                after = d[d.index > pd.Timestamp(d0)]
                if after.empty:
                    continue
                st, tg, e = pk.get("stop"), pk.get("target"), pk.get("close")
                res, when = "진행중", None
                for ts, row in after.iterrows():
                    if st and row["Low"] <= st:
                        res, when = "손절선 도달", ts.strftime("%m/%d"); break
                    if tg and row["High"] >= tg:
                        res, when = "목표 도달", ts.strftime("%m/%d"); break
                now = float(after["Close"].iloc[-1])
                out["picks"].append({"asof": d0, "name": pk["name"], "grade": pk.get("grade"),
                                     "entry": e, "stop": st, "target": tg, "now": now,
                                     "ret": (now / e - 1) * 100 if e else None, "res": res, "when": when,
                                     "days": int(len(after))})
            except Exception:
                continue
        for n, w in (rd.get("watch") or {}).items():
            x = OUT["kr"].get(n) or OUT["us"].get(n) or OUT["holdings"].get(n)
            if x and w.get("close"):
                out["watch"].append({"asof": d0, "name": n, "badge": w.get("badge"), "rule": w.get("rule"),
                                     "then": w["close"], "now": x["close"],
                                     "ret": (x["close"] / w["close"] - 1) * 100})
        if rd.get("kospi_close"):
            out["kospi"].append({"asof": d0, "verdict": rd.get("verdict"), "then": rd["kospi_close"],
                                 "ret": (OUT["kospi"]["close"] / rd["kospi_close"] - 1) * 100})
    pk = out["picks"]
    if pk:
        done = [p for p in pk if p["res"] != "진행중"]
        out["sum"] = {"n": len(pk), "hit": sum(1 for p in pk if p["res"] == "목표 도달"),
                      "stop": sum(1 for p in pk if p["res"] == "손절선 도달"),
                      "open": sum(1 for p in pk if p["res"] == "진행중"),
                      "win": sum(1 for p in pk if (p["ret"] or 0) > 0),
                      "avg": float(np.mean([p["ret"] for p in pk if p["ret"] is not None]))}
    return out
OUT["scorecard"] = _score_calls(BS)

def _px(t, period="2y"):
    d = hist(t, period)["Close"]
    d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
    return d[~d.index.duplicated(keep="last")]

OUT["perf"] = {"ok": False}
try:
    POS = getattr(C, "POSITIONS", {})
    if POS:
        tick = {n: (p.get("ticker") or {**UKR, **UUS}.get(n)) for n, p in POS.items()}
        cols = {n: _px(t) for n, t in tick.items()}
        cols["_KOSPI"] = _px("^KS11"); cols["_FX"] = _px("KRW=X")
        df = pd.concat(cols, axis=1).ffill().dropna()
        vals = pd.DataFrame({n: df[n] * POS[n]["qty"] * (df["_FX"] if POS[n].get("ccy") == "$" else 1.0)
                             for n in POS})
        V = vals.sum(axis=1)
        rr = pd.concat([V.pct_change().rename("p"), df["_KOSPI"].pct_change().rename("m")], axis=1).dropna()

        rf = C.RF_FALLBACK; rf_src = f"폴백 상수 {C.RF_FALLBACK*100:.2f}%"
        try:
            txt = subprocess.run(["curl", "-s", "--max-time", "25",
                f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={C.RF_FRED}"],
                capture_output=True, text=True).stdout.strip().split("\n")
            last = [l for l in txt if l and l[0].isdigit() and l.split(",")[-1] not in ("", ".")][-1]
            rf = float(last.split(",")[-1]) / 100
            rf_src = f"FRED {C.RF_FRED} {last.split(',')[0]} · 연 {rf*100:.2f}%"
        except Exception as e:
            OUT["log8"].append({"item": "무위험수익률(샤프 계산용)", "kind": "폴백",
                "detail": f"<b>시도</b>: FRED {C.RF_FRED}. <b>반환</b>: {e}. <b>대체</b>: 상수 {C.RF_FALLBACK*100:.1f}%."})

        wins = {}
        for w in C.PERF_WINDOWS:
            a, b = rr["p"].tail(w), rr["m"].tail(w)
            lv_p, lv_m = V.tail(w), df["_KOSPI"].tail(w)
            sp, sm = ann_vol(a), ann_vol(b)
            wins[str(w)] = {
                "n": int(len(a)), "ret_p": ann_ret(a)*100, "ret_m": ann_ret(b)*100,
                "vol_p": sp, "vol_m": sm, "ratio": sp/sm if sm else 0,
                "beta": beta_of(a, b), "corr": float(np.corrcoef(a, b)[0, 1]),
                "sharpe_p": sharpe(a, rf), "sharpe_m": sharpe(b, rf),
                "sortino_p": sortino(a, rf), "sortino_m": sortino(b, rf),
                "mdd_p": mdd(lv_p), "mdd_m": mdd(lv_m),
                "te": track_err(a, b), "alpha": jensen_alpha(a, b, rf)}

        mctr, pvol = risk_contrib(vals, C.PERF_MCTR_WIN)
        wts = (vals.iloc[-1] / vals.iloc[-1].sum() * 100).to_dict()
        rr120 = vals.pct_change().dropna().tail(C.PERF_MCTR_WIN)
        m120 = rr["m"].reindex(rr120.index).fillna(0)
        legs = {n: {"w": float(wts[n]), "mctr": mctr.get(n, 0.0),
                    "vol": ann_vol(rr120[n]), "beta": beta_of(rr120[n], m120),
                    "whatif": vol_without(vals, n, C.PERF_MCTR_WIN)} for n in vals.columns}

        base_w = {n: legs[n]["w"]/100 for n in legs}
        top = max(legs, key=lambda n: legs[n]["mctr"])
        hedge = min(legs, key=lambda n: legs[n]["mctr"])
        sc = {}
        w1 = dict(base_w); w1[top] = base_w[top]*0.5
        w2 = dict(base_w); w2[top] = base_w[top]*0.5; w2[hedge] = base_w[hedge] + base_w[top]*0.5
        w3 = {k: v*0.8 for k, v in base_w.items()}
        vals_sc = vals
        if hedge == top:   # ★v62.1: 보유 1종이면 «자기 자신으로 이동»이 되므로 코스피 지수(ETF 대용)로 분산
            hedge = "코스피 지수(ETF)"
            vals_sc = vals.assign(**{hedge: df["_KOSPI"]})
            w2 = dict(base_w); w2[top] = base_w[top]*0.5; w2[hedge] = base_w[top]*0.5
        for key, ww, lab in [("half_cash", w1, f"{top} 비중 절반 축소 → 현금"),
                             ("half_shift", w2, f"{top} 절반을 {hedge}로 이동"),
                             ("cash20", w3, "전 종목 20% 균등 축소(현금 20%)")]:
            v, b = vol_beta_scenario(vals_sc, rr["m"], ww, C.PERF_MCTR_WIN)
            sc[key] = {"label": lab, "vol": v, "beta": b,
                       "d_vol": v - pvol, "ratio": v / wins[str(C.PERF_MCTR_WIN)]["vol_m"]}
        OUT_SC = {"top": top, "hedge": hedge, "scen": sc}

        since = min(p.get("since", "1900-01-01") for p in POS.values())
        Vs, Ks = V[V.index >= since], df["_KOSPI"][df.index >= since]
        rc = roll_vol(rr["p"], C.PERF_ROLLVOL).dropna()
        rm_ = roll_vol(rr["m"], C.PERF_ROLLVOL).dropna()

        OUT["perf"] = {"ok": True, "scenario": OUT_SC, "rf": rf, "rf_src": rf_src, "windows": wins, "legs": legs,
            "pvol": pvol, "value": float(V.iloc[-1]), "since": since,
            "since_p": float((Vs.iloc[-1]/Vs.iloc[0]-1)*100) if len(Vs) > 1 else 0.0,
            "since_m": float((Ks.iloc[-1]/Ks.iloc[0]-1)*100) if len(Ks) > 1 else 0.0,
            "since_days": int(len(Vs)),
            "curve": {"idx": [d.strftime("%Y-%m-%d") for d in V.tail(252).index],
                      "p": list((V.tail(252)/V.tail(252).iloc[0]*100).round(2)),
                      "m": list((df["_KOSPI"].tail(252)/df["_KOSPI"].tail(252).iloc[0]*100).round(2))},
            "rollvol": {"idx": [d.strftime("%Y-%m-%d") for d in rc.tail(180).index],
                        "p": list(rc.tail(180).round(2)), "m": list(rm_.tail(180).round(2))}}

        # ★v60 헤지 유효성 — 반도체 대비 롤링 상관 + 시장 베타(현대해상·구글 등 비반도체)
        try:
            SEMI = {"삼성전자", "SK하이닉스", "샌디스크", "마이크론"}
            semis = [n for n in POS if n in SEMI]
            hedges = [n for n in POS if n not in SEMI]
            rets = df[list(POS)].pct_change()
            mret = df["_KOSPI"].pct_change()
            _vs_idx = False
            if hedges and not semis:
                # ★v62 반도체 보유가 없으면(구글 단독 등) «반도체 지수(SOX)» 대비로 측정 — 반도체 쏠림 재발 감시
                _sox = _px("^SOX").pct_change()
                semi_ret = _sox.reindex(df.index).fillna(0.0)
                _vs_idx = True
            if hedges and (semis or _vs_idx):
                if not _vs_idx:
                    sw = {n: float(vals[n].iloc[-1]) for n in semis}; tw = sum(sw.values()) or 1.0
                    semi_ret = sum(rets[n] * (sw[n] / tw) for n in semis)
                items = {}
                jall = pd.concat([semi_ret.rename("s"), mret.rename("m")], axis=1)
                for h in hedges:
                    j = pd.concat([rets[h].rename("h"), jall], axis=1).dropna()
                    def _corr(w):
                        t = j.tail(w)
                        return float(np.corrcoef(t["h"], t["s"])[0, 1]) if len(t) > 5 else None
                    c60, c20 = _corr(60), _corr(20)
                    t60 = j.tail(60)
                    bta = beta_of(t60["h"], t60["m"]) if len(t60) > 5 else None
                    items[h] = {"corr60": round(c60, 2) if c60 is not None else None,
                                "corr20": round(c20, 2) if c20 is not None else None,
                                "beta": round(bta, 2) if bta is not None else None}
                # 헤지 평균 60일 롤링 상관 추세(마지막 40틱)
                _hr = pd.concat([rets[h] for h in hedges], axis=1).mean(axis=1)
                _rollc = pd.concat([_hr.rename("h"), semi_ret.rename("s")], axis=1).dropna()
                _rc = _rollc["h"].rolling(60).corr(_rollc["s"]).dropna()
                OUT["hedge"] = {"ok": True, "semis": semis or ["필라델피아반도체지수(SOX)"], "hedges": hedges,
                                "vs_index": _vs_idx, "items": items,
                                "roll_idx": [d.strftime("%Y-%m-%d") for d in _rc.tail(40).index],
                                "roll_corr": list(_rc.tail(40).round(2))}
                print("■ ★헤지 유효성:", {h: f"corr60 {v['corr60']}·β {v['beta']}" for h, v in items.items()})
            else:
                OUT["hedge"] = {"ok": False, "why": "반도체 또는 비반도체(헤지) 보유가 없어 상관 계산 불가"}
        except Exception as _he:
            OUT["hedge"] = {"ok": False, "why": str(_he)}
except Exception as e:
    OUT["log8"].append({"item": "위험조정 성과(샤프·베타)", "kind": "실패",
        "detail": f"<b>시도</b>: POSITIONS 평가금액 시계열 + ^KS11 비교. <b>반환</b>: {e}. <b>대체</b>: 코너 미표기."})

_m = OFFSTAT.get("meta", {})
if _m.get("err"):
    OUT["log8"].append({"item": "KR 개별종목 공식 종가 대조", "kind": "실패",
        "detail": f"<b>시도</b>: 다음 금융(KRX 단독 OHLC) × 네이버 종가. <b>반환</b>: {_m['err']}. <b>대체</b>: 야후 일봉 그대로(넥스트레이드 체결 혼입 가능)."})
else:
    OUT["log8"].insert(0, {"item": "KR 개별종목 공식 종가 대조", "kind": "보정(정규장 공식 종가)" if OFFSTAT["fixed"] else "정상",
        "detail": f"<b>시도</b>: 야후 .KS 일봉 종가 × 한국거래소 정규장 공식 종가(다음 «전일종가» 체인 × 네이버 «종가−전일대비» 체인, "
                  f"두 체인 일치분만 사용 · {_m.get('agree')}/{_m.get('checked')}종 완전 일치 · {_m.get('sec')}초). "
                  f"<b>반환</b>: 대조 {OFFSTAT['bars']:,}봉 중 불일치 {OFFSTAT['fixed']:,}봉({len(OFFSTAT['tick'])}종)"
                  + (f" — 예: {' · '.join(OFFSTAT['ex'])}" if OFFSTAT['ex'] else "") + ". "
                  f"<b>대체</b>: " + ("불일치 봉만 종가를 공식값으로 정정. " if OFFSTAT['fixed'] else "불필요 — 야후 = 공식 종가. ")
                  + "※ 포털 일별 «종가»는 넥스트레이드 시간외(~20:00) 최종가라 쓰지 않는다. "
                  + ((lambda k: f"★KRX Open API(한국거래소 공식) 기준일 정규장 종가 {k.get('checked', 0)}종 대조 — 일치 {k.get('agree', 0)} · "
                               f"정정 {len(k.get('fixed') or [])} · 추가 {len(k.get('added') or [])}"
                               + (f"(예: {' · '.join((k.get('fixed') or [])[:3])})" if k.get('fixed') else "") + ".")
                     (_m["krx"]) if (_m.get("krx") or {}).get("checked") else
                     f"KRX Open API 기준일 종가 미사용({(_m.get('krx') or {}).get('err') or '미게시'}) — 최신일 종가는 다음 날 체인으로 사후 검증된다.")})

_seen, _fx = set(), []
for _e in FIXLOG:
    if _e["item"] in _seen: continue
    _seen.add(_e["item"]); _fx.append(_e)
OUT["log8"] = _fx + OUT["log8"]
OUT["asof"] = OUT["kr"]["삼성전자"]["date"]
json.dump(OUT, open("data.json", "w"), ensure_ascii=False, default=str)

print(f"■ 기준일 {OUT['asof']} · 코스피 {OUT['kospi']['close']:,.2f} ({OUT['kospi']['chg']:+.2f}%) "
      f"· 주간 {OUT['kospi']['ret5']:+.2f}% · 월간 {OUT['kospi']['ret20']:+.2f}%")
b = mac["비트코인"]
print(f"■ BTC ${b['close']:,.0f} ({b['chg_pct']:+.2f}%) · 6만$ 대비 {(b['close']/C.BTC_ALERT-1)*100:+.1f}% "
      f"· 고점 대비 {(b['close']/b['hi252']-1)*100:+.1f}%  → {'경보 아님' if b['close']>C.BTC_ALERT else '★유동성 경보★'}")
print("■ " + " · ".join(f"{k} {(mac.get(k) or {}).get('close', float('nan')):,.2f}" for k in ("원/달러", "VIX", "VIX3M")))   # ★v72 값이 비어도 멈추지 않는다
for k, v in fred.items():
    print(f"■ {k}: {v.get('val')} ({v.get('date')})" if "val" in v else f"■ {k}: 실패")
if not QUIET:
    print("■ KR 점수:", sorted([(v["score"], k) for k, v in OUT["kr"].items()], reverse=True))
    print("■ US 점수:", sorted([(v["score"], k) for k, v in OUT["us"].items()], reverse=True))
print("■ 섹터 RS(주):", sorted([(round(v["rs_w"],1), k) for k, v in sec.items()], reverse=True))
print("■ ★강화 6종 자동 선정 → 국내:", OUT["enhance_kr"], "/ 미국:", OUT["enhance_us"])
print(f"■ 야간선물 [Tier{OUT['night_futures']['tier']}] {OUT['night_futures']['value']:,.2f} ({OUT['night_futures']['chg']:+.2f}%) — {OUT['night_futures']['note']}")
print(f"■ KOSPI200 {mac['KOSPI200'].get('estimated', 0):,.2f} ({mac['KOSPI200'].get('method','실측')})")
if "adr" in OUT: print(f"■ 시장 폭(국장 {OUT['adr']['n']}종) ADR {OUT['adr']['today']:.2f} · 20일선 위 {OUT['adr']['above20']}% · 60일선 위 {OUT['adr']['above60']}% · 신고가 {OUT['adr']['nh']}/신저가 {OUT['adr']['nl']}")
if OUT.get("perf", {}).get("ok"):
    _w = OUT["perf"]["windows"]["120"]
    print(f"■ ★위험조정(120일) 포트 σ{_w['vol_p']:.1f}% vs 코스피 σ{_w['vol_m']:.1f}% "
          f"→ 초과위험 x{_w['ratio']:.2f} · β{_w['beta']:.2f} · 샤프 {_w['sharpe_p']:.2f} vs {_w['sharpe_m']:.2f}")
    print("■ ★리스크 기여도:", {k: f"비중{v['w']:.0f}%/위험{v['mctr']:.0f}%" for k, v in OUT["perf"]["legs"].items()})
print(f"■ 직전 state: {'로드됨' if OUT.get('prev_state') else '없음(최초)'}")
print(f"■ §8 자동 로그 {len(OUT['log8'])}건:", [x["item"] for x in OUT["log8"]])
print("\n→ data.json 저장 완료. 다음: 웹검색 8종 이행 후 research.json 작성 → build.py")

def _dl(pool):
    out = []
    for k, v in pool.items():
        d = v.get("dual") or {}
        out.append((v["score"], k, d.get("model", "-"), d.get("used"), d.get("band", "-"),
                    d.get("char"), "경고" if d.get("is_warn") else ""))
    return sorted(out, key=lambda t: -t[0])
if not QUIET:
    print("■ ★이중모델 KR:", [(k, m, u, b, c, w) for _, k, m, u, b, c, w in _dl(OUT["kr"])])
    print("■ ★이중모델 US:", [(k, m, u, b, c, w) for _, k, m, u, b, c, w in _dl(OUT["us"])])

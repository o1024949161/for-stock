# -*- coding: utf-8 -*-
"""
src_check.py — ★v72 수집 전 소스 점검(약 10초). run_collect.sh 맨 앞에서 돈다.
  각 소스가 «응답하는가» + «기준일 D(국내)·간밤 US 세션 값을 주는가»를 확인해 src_health.json과 로그에 남긴다.
  실패해도 수집은 계속한다(각 항목은 자기 대체·대조 경로로 넘어간다) — 이 점검은 «어디가 막혔는지»를 먼저 알리는 용도.

  python3 src_check.py D [US_CUT]
"""
import sys, os, json, time, datetime as dt, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
UA = {"User-Agent": "Mozilla/5.0"}


def _get(url, headers=UA, timeout=12):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def main(D, CUT):
    """CUT = 간밤 US 절단일(이 날짜 «미만»이 간밤 세션 — asof.py uscut). 간밤 값 = CUT 직전 4일 안의 최신 봉."""
    lo = (dt.date.fromisoformat(CUT) - dt.timedelta(days=4)).isoformat()
    us_ok = lambda d: lo <= d < CUT
    US = CUT
    d8 = D.replace("-", "")
    s0 = (dt.date.fromisoformat(US) - dt.timedelta(days=10)).strftime("%Y%m%d")
    e0 = (dt.date.fromisoformat(US) + dt.timedelta(days=1)).strftime("%Y%m%d")

    def yahoo():
        j = _get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=5d&interval=1d",
                 {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0", "Accept": "application/json"})
        ts = j["chart"]["result"][0]["timestamp"]
        last = dt.datetime.fromtimestamp(ts[-1] - 5 * 3600, dt.timezone.utc).date().isoformat()
        ok = any(us_ok(dt.datetime.fromtimestamp(t - 5 * 3600, dt.timezone.utc).date().isoformat()) for t in ts)
        return ok, f"S&P500 최신 봉 {last}"

    def nv_world():
        j = _get(f"https://api.stock.naver.com/chart/foreign/index/.INX/day?startDateTime={s0}0000&endDateTime={e0}0000")
        ds = [f"{r['localDate'][:4]}-{r['localDate'][4:6]}-{r['localDate'][6:8]}" for r in j]
        return any(us_ok(d) for d in ds), f"S&P500 최신 {ds[-1]}"

    def nasdaq():
        j = _get("https://api.nasdaq.com/api/quote/AAPL/historical?assetclass=stocks&limit=5&fromdate=" + lo,
                 {"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        ds = []
        for r in j["data"]["tradesTable"]["rows"]:
            m, d, y = r["date"].split("/"); ds.append(f"{y}-{m}-{d}")
        return any(us_ok(d) for d in ds), f"AAPL 최신 {ds[0]}"

    def kraken():
        j = _get("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440")
        rows = next(iter(v for k, v in j["result"].items() if k != "last"))
        last = dt.datetime.fromtimestamp(int(rows[-2][0]), dt.timezone.utc).date().isoformat()
        return last >= lo, f"BTC 일봉 {last} 종가 ${float(rows[-2][4]):,.0f}"

    def nv_kr():
        j = _get("https://m.stock.naver.com/api/index/KOSPI/price?pageSize=3&page=1")
        ds = [r["localTradedAt"][:10] for r in j]
        return D in ds, f"코스피 일별 {ds[0]}"

    def daum():
        j = _get("https://finance.daum.net/api/market_index/days?page=1&perPage=3&market=KOSPI&pagination=true",
                 {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/domestic"})
        ds = [r["date"][:10] for r in j["data"]]
        return D in ds, f"코스피 일별 {ds[0]}"

    def krx():
        import krx_api
        x = krx_api.index_close(D, "KOSPI")
        if x:
            return True, f"코스피 {D} {x['close']:,.2f}"
        return False, krx_api.LAST_ERR.get("kospi_idx", "응답 없음")

    def ecos():
        import fetch_kr_extra as F
        r = F.ecos_kr3y(D)
        return bool(r) and r[0]["date"] >= (dt.date.fromisoformat(D) - dt.timedelta(days=4)).isoformat(), \
            f"국고채 3년 최신 {r[0]['date'] if r else '없음'}"

    def fred():
        import subprocess
        txt = subprocess.run(["curl", "-sL", "--max-time", "15",
                              "https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10YIE&cosd="
                              + (dt.date.fromisoformat(US) - dt.timedelta(days=10)).isoformat()],
                             capture_output=True, text=True).stdout.strip().splitlines()
        return len(txt) >= 2, f"T10YIE 최신 {txt[-1].split(',')[0] if len(txt) >= 2 else '없음'}"

    def nv_trend():
        j = _get(f"https://m.stock.naver.com/api/index/FUT/trend?bizdate={d8}")
        return j.get("bizdate") == d8, f"K200 선물 투자자별 {j.get('bizdate')}"

    def nv_prog():
        j = _get("https://m.stock.naver.com/api/index/KOSPI/integration")
        bd = (j.get("programTrendInfo") or {}).get("bizdate")
        return bd == d8, f"프로그램 매매 {bd}"

    checks = [("야후 v8(1차 시세)", yahoo), ("네이버 해외지수(야후 대체)", nv_world), ("나스닥 API(야후 대체)", nasdaq),
              ("Kraken(BTC 대체)", kraken), ("네이버 국내지수", nv_kr), ("다음 국내지수·수급", daum),
              ("KRX Open API(공식)", krx), ("한국은행 ECOS(국고채)", ecos), ("FRED(실질금리·BEI)", fred),
              ("네이버 K200 선물 수급", nv_trend), ("네이버 프로그램 매매", nv_prog)]

    def run(c):
        name, f = c
        t = time.time()
        try:
            ok, note = f()
            st = "정상" if ok else "기준일 불일치"
        except Exception as e:
            st, note = "실패", str(e)[:90]
        return {"name": name, "status": st, "note": note, "sec": round(time.time() - t, 1)}

    with ThreadPoolExecutor(8) as ex:
        rows = list(ex.map(run, checks))
    json.dump({"asof": D, "us": US, "at": dt.datetime.now().isoformat(timespec="seconds"), "rows": rows},
              open(os.path.join(HERE, "src_health.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    bad = [r for r in rows if r["status"] != "정상"]
    print(f"■ 소스 점검 {len(rows) - len(bad)}/{len(rows)} 정상" + ("" if not bad else " — " + " · ".join(f"{r['name']}: {r['status']}({r['note']})" for r in bad)))
    return 0


if __name__ == "__main__":
    D = sys.argv[1]
    US = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else D
    sys.exit(main(D, US))

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fwd_eps.py — 시장 12개월 선행이익 프록시 + KOSPI 일봉 (매일 1회, 장 마감 풀 빌드 후)

배경: 기사(에프앤가이드 QuantiWise)의 'KOSPI 12개월 선행 EPS' 차트를 무료로 재현.
  QuantiWise 는 유료 → 스크리너 풀의 종목별 선행PER(네이버 컨센서스)로 자체 집계:
    시장 선행이익 E = Σ(시총 ÷ 선행PER)   (시총상위 KOSPI 200종 중 fper 보유분 — 실측 185종)
    시장 선행PER   = Σ시총 ÷ E
  ※ 컨센서스 과거 스냅샷은 무료 소스에 없어 백필 불가 — 수집 개시일부터 매일 누적.
KOSPI: 당일 종가는 네이버, 과거 2년은 ECOS 802Y001(차트 배경·DDR5 오버레이용)로 갱신.

산출: data/db/fwd_eps.json
  {"asof","t":[YYYYMMDD],"e":[조원],"fper":[],"kospi":[],"n":[표본수],
   "kospi_hist":{"t":[YYYYMMDD],"v":[]},
   "us":{"t","e"(십억$),"fper","n"}}   ← (2026-09-20) 미국 동일 산식(시총상위 500·fpe)
cron: 20 16 * * 1-5
"""
import json, urllib.request
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DB   = BASE / "data" / "db"
OUT  = DB / "fwd_eps.json"

def _ecos_key():
    for p in [BASE/"keys"/"ecos.txt"] + sorted(Path("/sessions").glob("*/mnt/claudeCowork/SECURITY/한국은행OPENAPI인증키.txt")) + [Path("D:/claudeCowork/SECURITY/한국은행OPENAPI인증키.txt")]:
        try: return Path(p).read_text(encoding="utf-8").strip()
        except Exception: pass
    return None

def _jget(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (namoobi)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))

def main():
    pool = json.loads((DB/"screener_pool.json").read_text(encoding="utf-8"))
    kr = [r for r in pool.get("kr") or [] if r.get("mk") == "KOSPI" and r.get("cap")]
    kr.sort(key=lambda r: -r["cap"])
    uni = [r for r in kr[:200] if r.get("fper") and r["fper"] > 0]
    E = sum(r["cap"]/r["fper"] for r in uni)              # 원
    C = sum(r["cap"] for r in uni)
    e_tril = round(E/1e12, 1)                              # 조원
    fper = round(C/E, 2)

    # 당일 KOSPI 종가 (네이버)
    kospi = None
    try:
        j = _jget("https://m.stock.naver.com/api/index/KOSPI/basic")
        kospi = float(str(j.get("closePrice") or "").replace(",", "")) or None
    except Exception as ex:
        print("  [warn] naver KOSPI 실패:", ex)

    prev = {}
    if OUT.exists():
        try: prev = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception: pass
    t = prev.get("t") or []; e = prev.get("e") or []; fp = prev.get("fper") or []
    ks = prev.get("kospi") or []; nn = prev.get("n") or []
    today = datetime.now().strftime("%Y%m%d")
    if t and t[-1] == today:                               # 같은 날 재실행 → 덮어쓰기
        t.pop(); e.pop(); fp.pop(); ks.pop(); nn.pop()
    t.append(today); e.append(e_tril); fp.append(fper); ks.append(kospi); nn.append(len(uni))
    legacy = {"t": t[-500:], "e": e[-500:], "fper": fp[-500:], "n": nn[-500:]}   # 구 산식(당해 회계연도 PER 역산) — 비교·검증용으로만 보존

    # KOSPI 과거 2년 (ECOS) — DDR5 오버레이 배경
    hist = prev.get("kospi_hist") or {"t": [], "v": []}
    ek = _ecos_key()
    if ek:
        try:
            s = (datetime.now()-timedelta(days=740)).strftime("%Y%m%d")
            j = _jget(f"https://ecos.bok.or.kr/api/StatisticSearch/{ek}/json/kr/1/600/802Y001/D/{s}/{today}/0001000")
            rows = (j.get("StatisticSearch") or {}).get("row") or []
            hist = {"t": [x["TIME"] for x in rows], "v": [float(x["DATA_VALUE"]) for x in rows]}
        except Exception as ex:
            print("  [warn] ECOS KOSPI 이력 실패:", ex)

    # (2026-09-20) 미국 동일 산식 — 풀 US 시총상위 500 중 선행PER(fpe, 야후 컨센) 보유분.
    #   목적: 블룸버그 '이익모멘텀(선행EPS 3개월 전 대비)' 차트를 한·미 나란히 자체 재현.
    #   E_us 단위 십억$. KR 과 같은 파일에 두어 3.1.15 패널이 한 번에 읽는다.
    us_blk = prev.get("us") or {"t": [], "e": [], "fper": [], "n": []}
    try:
        us = [r for r in pool.get("us") or [] if r.get("cap")]
        us.sort(key=lambda r: -r["cap"])
        uu = [r for r in us[:500] if r.get("fpe") and r["fpe"] > 0]
        Eu = sum(r["cap"]/r["fpe"] for r in uu); Cu = sum(r["cap"] for r in uu)
        if us_blk["t"] and us_blk["t"][-1] == today:
            for k in ("t", "e", "fper", "n"): us_blk[k].pop()
        us_blk["t"].append(today); us_blk["e"].append(round(Eu/1e9, 1))
        us_blk["fper"].append(round(Cu/Eu, 2)); us_blk["n"].append(len(uu))
        for k in ("t", "e", "fper", "n"): us_blk[k] = us_blk[k][-500:]
        print(f"  [us] 선행이익 {us_blk['e'][-1]}십억$ · 선행PER {us_blk['fper'][-1]} · 표본 {len(uu)}")
    except Exception as ex:
        print("  [warn] US 선행이익 실패:", ex)

    # (2026-12-12 산식 교체) 12개월 선행 순이익을 '진짜 12MF'로 — 기사(코스피 12개월 예상 순이익 1,104조·9월 말 대비 +11%)와 대조하니
    #   구 산식이 741조·−2.6% 로 금액도 방향도 달랐다. 원인: 네이버 '추정 PER'은 **당해 회계연도(2026E)** 기준이라 12개월 선행이 아니다.
    #   연말이 가까울수록 12MF 는 내년(2027E) 비중이 커지는데 구 산식은 2026E 에 고정 → 하향 조정만 반영돼 방향까지 반대.
    #   신 산식: kr_consensus.sqlite(종목별 FY 컨센 순이익 일별 스냅샷, 2026-08-09~)에서
    #     12MF 순이익 = w·FY(당해) + (1−w)·FY(내년),  w = 연말까지 남은 일수 ÷ 365   (KOSPI 전 종목 합, 적자 추정은 그대로 차감)
    #     12MF PER   = KOSPI 전체 시가총액 ÷ 12MF 순이익   (구 산식은 PER 있는 종목 시총만 분자에 넣어 과소)
    #   과거 시총은 저장돼 있지 않아 '오늘 전체 시총 × 그날 KOSPI ÷ 오늘 KOSPI' 로 환산(지수가 시총가중이라 근사 — 신규상장·증자분 오차).
    #   실측 2026-12-11: 12MF 1,174.8조(9/30 1,031.1조 대비 +13.9%) · FY26 842조 · FY27 1,194조 · PER 3.46 (MSCI Korea 11월말 P/E Fwd 3.23 과 정합).
    #   스냅샷 날짜 전체를 매번 다시 계산하므로 과거 구간도 같은 산식(혼합 없음).
    kr_new = None
    try:
        import sqlite3
        from datetime import date as _date
        con = sqlite3.connect(str(DB / "kr_consensus.sqlite"))
        allk = {r["c"]: r for r in pool.get("kr") or [] if r.get("mk") == "KOSPI"}
        cap_all = sum((r.get("cap") or 0) for r in allk.values())
        kh = dict(zip(hist.get("t") or [], hist.get("v") or []))
        if kospi: kh[today] = kospi
        k_today = kospi or (hist["v"][-1] if hist.get("v") else None)
        T, E12, E0, E1, PER, KS, NN = [], [], [], [], [], [], []
        for (d,) in con.execute("select distinct d from snap order by d"):
            y = int(d[:4]); w = max(0.0, (_date(y, 12, 31) - _date.fromisoformat(d)).days / 365)
            rows = {}
            for code, per, ni in con.execute("select code,period,ni from snap where d=? and period in (?,?)", (d, f"FY{y}", f"FY{y+1}")):
                if code in allk and ni is not None: rows.setdefault(code, {})[per] = ni
            if len(rows) < 200: continue                      # 수집 실패일(주말 등) 제외
            t0 = t1 = tot = 0.0
            for v in rows.values():
                a, b = v.get(f"FY{y}"), v.get(f"FY{y+1}")
                if a is None: a = b
                if b is None: b = a
                t0 += a; t1 += b; tot += w * a + (1 - w) * b
            dk = d.replace("-", ""); kv = kh.get(dk)
            T.append(dk); E12.append(round(tot / 1e4, 1)); E0.append(round(t0 / 1e4, 1)); E1.append(round(t1 / 1e4, 1)); NN.append(len(rows)); KS.append(kv)
            PER.append(round(cap_all * (kv / k_today) / (tot * 1e8), 2) if (kv and k_today and tot > 0) else None)
        if T:
            kr_new = {"t": T, "e": E12, "e_fy0": E0, "e_fy1": E1, "fper": PER, "kospi": KS, "n": NN, "cap_all": round(cap_all / 1e12, 1)}
            print(f"  [12MF] {T[-1]} 순이익 {E12[-1]}조(FY당해 {E0[-1]} · 내년 {E1[-1]}) · PER {PER[-1]} · 표본 {NN[-1]} · {len(T)}일")
    except Exception as ex:
        print("  [warn] 12MF 산출 실패 — 구 산식 유지:", repr(ex)[:120])

    DB.mkdir(parents=True, exist_ok=True)
    base = kr_new or {"t": t[-500:], "e": e[-500:], "fper": fp[-500:], "kospi": ks[-500:], "n": nn[-500:]}
    OUT.write_text(json.dumps({
        "asof": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "src": ("12MF 순이익=종목별 FY 컨센 순이익(네이버, kr_consensus 일별 스냅샷)의 시간가중 합(KOSPI 전 종목) · PER=전체 시총÷12MF 순이익(과거 시총은 지수 비례 환산) · KOSPI=네이버(당일)+ECOS(이력)"
                if kr_new else "선행이익=스크리너 풀 종목별 추정PER 역산(구 산식 — 당해 회계연도 기준)"),
        "method": "12mf" if kr_new else "legacy",
        **base, "legacy": legacy,
        "kospi_hist": hist, "us": us_blk}, ensure_ascii=False), encoding="utf-8")
    print(f"[fwd_eps] ✅ {today} (구 산식 참고) 선행이익 {e_tril}조 · PER {fper} · 표본 {len(uni)} · KOSPI {kospi} · 이력 {len(hist['t'])}일")

if __name__ == "__main__":
    main()

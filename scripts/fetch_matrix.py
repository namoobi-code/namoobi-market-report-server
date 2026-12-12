#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_matrix.py — 🧭 자산별 투자매력 매트릭스 + '지금 시장환경' 판정 (2026-12-12 신설)

사용자 제공 표(시장 환경 4종 × 주식·채권·금·달러)를 페이지로 만들고, **지금이 4개 환경 중 어디인지**를 매일 기계 판정한다.

  환경            주식   채권        금                  달러
  경기 회복        유리   보통        보통                보통
  물가 안정·금리 하락 유리   유리        우호적              약세 가능
  물가 재상승·고금리  부담   부담        실질금리에 따라 상이   상대적 우위 가능
  경기 침체·위험 회피 부담   우량채 유리   우호적              강세 가능

판정 = 두 축 10지표(전부 FRED, 2013~ 같은 규칙으로 소급 가능 — 발표 시차 반영):
  성장·위험선호 축 G(−5~+5): 비농업고용 3M평균 · 신규 실업수당청구 4주평균 · HY 가산금리 · VIX 20일평균 · S&P500 vs 200일선
  물가·금리 축   I(−5~+5): CPI YoY 3M 변화 · 기대인플레(BEI) 3M 변화 · WTI 3M 변화 · 美10Y 3M 변화 · 기준금리 6M 변화(오늘은 FF선물 반영분 추가)
  적합도: 회복 = G − 0.5|I| · 금리하락 = −I + 0.3G · 고금리 = I · 침체 = −G  → 최댓값(동률: 고금리 > 침체 > 금리하락 > 회복). 최댓값 < 1.5 면 '혼조'.
백테스트(house rule — 실측 후 제시): 2013~ 월말마다 같은 규칙으로 환경을 매기고 이후 3개월 S&P500·美 7-10년 국채(IEF)·금·달러지수 수익률 평균/승률을 환경별로 집계해
  표의 '유리/부담'이 실제로 맞았는지 화면에 같이 보여준다. 투자권유 아님.
산출: data/db/matrix.json     cron: 50 7 * * *  (bonds 07:40 뒤 — FF선물·실질/기대인플레 분해 재사용)
"""
import json, sys, time, urllib.parse as _up
from bisect import bisect_right
from datetime import datetime, timedelta, timezone, date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DB = BASE / "data" / "db"
OUT = DB / "matrix.json"
KST = timezone(timedelta(hours=9))
sys.path.insert(0, str(BASE / "scripts"))
from nmr_fred import fred_series

def log(m): print(m, flush=True)
def jload(p):
    try: return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception: return {}

REG = {"rec": "경기 회복", "dis": "물가 안정 · 금리 하락", "ref": "물가 재상승 · 고금리", "rsk": "경기 침체 · 위험 회피"}
MATRIX = {"rec": {"stock": ["유리", 1], "bond": ["보통", 0], "gold": ["보통", 0], "usd": ["보통", 0]},
          "dis": {"stock": ["유리", 1], "bond": ["유리", 1], "gold": ["우호적", 1], "usd": ["약세 가능", -1]},
          "ref": {"stock": ["부담", -1], "bond": ["부담", -1], "gold": ["실질금리에 따라 상이", 0], "usd": ["상대적 우위 가능", 1]},
          "rsk": {"stock": ["부담", -1], "bond": ["우량채 유리", 1], "gold": ["우호적", 1], "usd": ["강세 가능", 1]}}

class S:
    """[[date,value]] 오름차순 시계열 — as-of 조회"""
    def __init__(self, rows): self.d = [r[0] for r in rows]; self.v = [r[1] for r in rows]
    def at(self, d):
        i = bisect_right(self.d, d) - 1
        return self.v[i] if i >= 0 else None
    def idx(self, d): return bisect_right(self.d, d) - 1
    def ago(self, d, days): return self.at((date.fromisoformat(d) - timedelta(days=days)).isoformat())
    def mean(self, d, n):
        i = self.idx(d)
        return sum(self.v[max(0, i - n + 1):i + 1]) / len(self.v[max(0, i - n + 1):i + 1]) if i >= 0 else None

def load():
    st = "2011-01-01"; X = {}
    for k, sid in (("cpi", "CPIAUCSL"), ("bei", "T10YIE"), ("y10", "DGS10"), ("dff", "DFF"), ("hy", "BAMLH0A0HYM2"), ("vix", "VIXCLS"),
                   ("icsa", "ICSA"), ("nfp", "PAYEMS"), ("wti", "DCOILWTICO"), ("spx", "SP500"), ("usd", "DTWEXBGS"), ("real", "DFII10")):
        for _ in range(3):
            try:
                r = fred_series(sid, start=st)
                if r: X[k] = S(r); break
            except Exception as e: log(f"  ⚠ {sid}: {repr(e)[:50]}")
            time.sleep(2)
        if k not in X: log(f"  ❌ {sid} 없음")
    return X

def lagd(d, days): return (date.fromisoformat(d) - timedelta(days=days)).isoformat()

def score(X, d, fut_bp=None):
    """d 시점 as-of 판정. CPI·고용은 발표 시차(각 45·35일)만큼 과거 관측만 사용. → (G, I, feats)"""
    F = []
    def add(axis, key, name, val, sc, rule): F.append({"axis": axis, "k": key, "name": name, "val": val, "s": sc, "rule": rule})
    # ── 성장·위험선호
    nf = X["nfp"]; i = nf.idx(lagd(d, 35))
    if i >= 3:
        a = (nf.v[i] - nf.v[i - 3]) / 3
        add("G", "nfp", "비농업고용 3개월 평균 증감", f"{a:+,.0f}천명", 1 if a > 100 else -1 if a < 0 else 0, "+100천↑ 확장 / 감소 = 침체")
    c = X["icsa"].mean(lagd(d, 7), 4)
    if c: add("G", "icsa", "신규 실업수당청구 4주 평균", f"{c/1e4:.1f}만건", 1 if c < 230000 else -1 if c >= 280000 else 0, "23만↓ 견조 / 28만↑ 악화")
    h = X["hy"].at(d); h3 = X["hy"].ago(d, 91)
    if h is not None and h3 is not None:
        add("G", "hy", "하이일드 가산금리", f"{h:.2f}%p (3M {h-h3:+.2f})", -1 if (h >= 5 or h - h3 >= 0.75) else 1 if (h - h3 <= 0 and h < 4) else 0, "5%p↑ 또는 3M +0.75↑ = 신용 경색 / 4%p↓·축소 = 위험선호")
    vx = X["vix"].mean(d, 20)
    if vx: add("G", "vix", "VIX 20일 평균", f"{vx:.1f}", 1 if vx < 17 else -1 if vx >= 26 else 0, "17↓ 안정 / 26↑ 공포")
    sp = X["spx"].at(d); ma = X["spx"].mean(d, 200)
    if sp and ma:
        g = (sp / ma - 1) * 100
        add("G", "spx", "S&P500 vs 200일선", f"{g:+.1f}%", 1 if g > 2 else -1 if g < -5 else 0, "+2%↑ 상승 추세 / −5%↓ 추세 붕괴")
    # ── 물가·금리
    cp = X["cpi"]; i = cp.idx(lagd(d, 45))
    if i >= 15:
        y0 = (cp.v[i] / cp.v[i - 12] - 1) * 100; y3 = (cp.v[i - 3] / cp.v[i - 15] - 1) * 100
        add("I", "cpi", "CPI 전년비 (3개월 전 대비)", f"{y0:.1f}% ({y0-y3:+.1f}%p)", 1 if y0 - y3 >= 0.2 else -1 if y0 - y3 <= -0.2 else 0, "+0.2%p↑ 재가속 / −0.2%p↓ 둔화")
    b = X["bei"].at(d); b3 = X["bei"].ago(d, 91)
    if b is not None and b3 is not None: add("I", "bei", "기대인플레(10Y BEI) 3M 변화", f"{b:.2f}% ({b-b3:+.2f})", 1 if b - b3 >= 0.10 else -1 if b - b3 <= -0.10 else 0, "±0.10%p")
    w = X["wti"].at(d); w3 = X["wti"].ago(d, 91)
    if w and w3 and w3 > 0:
        ch = (w / w3 - 1) * 100
        add("I", "wti", "WTI 3M 변화", f"${w:.0f} ({ch:+.0f}%)", 1 if ch >= 10 else -1 if ch <= -10 else 0, "±10%")
    y = X["y10"].at(d); y3 = X["y10"].ago(d, 91)
    if y is not None and y3 is not None: add("I", "y10", "美 10년물 3M 변화", f"{y:.2f}% ({y-y3:+.2f}%p)", 1 if y - y3 >= 0.25 else -1 if y - y3 <= -0.25 else 0, "±0.25%p")
    f = X["dff"].at(d); f6 = X["dff"].ago(d, 182)
    if f is not None and f6 is not None:
        sc = 1 if f - f6 >= 0.2 else -1 if f - f6 <= -0.2 else 0; txt = f"{f:.2f}% (6M {f-f6:+.2f}%p)"
        if fut_bp is not None:
            txt += f" · FF선물 {fut_bp:+d}bp"
            if fut_bp >= 12: sc = 1
            elif fut_bp <= -12: sc = -1
        add("I", "dff", "기준금리 방향 (6M 변화 · 선물 반영)", txt, sc, "인상 중/인상 반영 = +1 · 인하 = −1")
    G = sum(x["s"] for x in F if x["axis"] == "G"); I = sum(x["s"] for x in F if x["axis"] == "I")
    return G, I, F

def pick(G, I):
    # 금리하락(dis)은 성장이 버텨 줄 때만 — G<0 이면 G 를 그대로 감점(1차 실측: 감점이 약해 2013~ 침체 판정이 2개월뿐, 2020-03 급락도 '금리 하락'으로 분류됐다)
    fits = {"ref": I, "rsk": -G, "dis": -I + (0.3 * G if G >= 0 else G), "rec": G - 0.5 * abs(I)}
    best = max(fits, key=lambda k: (fits[k], -list(fits).index(k)))      # 동률이면 dict 순서(ref>rsk>dis>rec)
    order = sorted(fits, key=lambda k: -fits[k])
    return best, {k: round(v, 2) for k, v in fits.items()}, fits[best] < 1.5, order[1]

def yahoo_m(sym):
    import ta_screen as T
    op, _ = T.yahoo_opener()
    j = T.jget(f"https://query1.finance.yahoo.com/v8/finance/chart/{_up.quote(sym)}?period1=1293840000&period2={int(time.time())}&interval=1d", opener=op, timeout=25)
    r = j["chart"]["result"][0]; q = r["indicators"]["quote"][0]["close"]
    adj = ((r["indicators"].get("adjclose") or [{}])[0].get("adjclose")) or q
    return S([[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"), v] for t, v in zip(r["timestamp"], adj) if v])

def main():
    log("[matrix] 시작")
    X = load()
    need = ("cpi", "bei", "y10", "dff", "hy", "vix", "icsa", "nfp", "wti", "spx")
    if any(k not in X for k in need): log("[matrix] ❌ 필수 계열 누락 — 기존 파일 유지"); return
    bd = jload(DB / "bonds.json"); regb = bd.get("regime") or {}
    fut = ((regb.get("cycle") or {}).get("US") or {}).get("futures") or []
    fut_bp = fut[0].get("vs_dff") if fut else None
    today = date.today().isoformat()
    G, I, F = score(X, today, fut_bp)
    best, fits, mixed, second = pick(G, I)
    tie = (max(fits.values()) - sorted(fits.values())[-2]) < 0.5      # 1·2위 적합도가 붙어 있으면 어느 쪽이라 말하기 어렵다
    # 금 세부 판정 — '실질금리에 따라 상이'
    dc = (regb.get("decomp") or {}).get("m3") or {}
    gold_sub = None
    if dc.get("real") is not None:
        gold_sub = {"real": dc["real"], "bei": dc.get("bei"), "us10": dc.get("us10"),
                    "txt": ("실질금리가 오르는 중(3M %+.2f%%p) — 금에 부담(이자 없는 자산의 기회비용↑)" % dc["real"]) if dc["real"] >= 0.1 else
                           ("실질금리 하락(3M %+.2f%%p) — 금에 우호" % dc["real"]) if dc["real"] <= -0.1 else "실질금리 횡보 — 금은 중립, 달러·지정학이 좌우"}
    # ── 소급 타임라인 + 백테스트 (월말, 2013~). FF선물은 과거에 없어 6M 기준금리 변화만 사용
    assets = {"stock": X["spx"]}
    try: assets["bond"] = yahoo_m("IEF")
    except Exception as e: log(f"  ⚠ IEF: {repr(e)[:60]}")
    try: assets["gold"] = yahoo_m("GC=F")
    except Exception as e: log(f"  ⚠ gold: {repr(e)[:60]}")
    if "usd" in X: assets["usd"] = X["usd"]
    tl = []; d0 = date(2013, 1, 31); cur = date.today()
    y, m = d0.year, d0.month
    while True:
        nm = date(y + (m == 12), (m % 12) + 1, 1); me = nm - timedelta(days=1)
        if me >= cur: break
        ds = me.isoformat()
        try:
            g, i, _f = score(X, ds); b, _ft, mx, _s = pick(g, i)
            row = {"d": ds[:7], "k": b, "G": g, "I": i, "mix": mx}
            fwd = (me + timedelta(days=91)).isoformat()
            if fwd <= today:
                for a, s in assets.items():
                    p0 = s.at(ds); p1 = s.at(fwd)
                    if p0 and p1: row[a] = round((p1 / p0 - 1) * 100, 2)
            # 동행 수익률(그 환경으로 판정된 직전 3개월) — 표는 '그 환경일 때' 자산이 어땠는지를 말하므로 이쪽이 표의 직접 검증. 이후 3개월은 '판정 뒤에 사도 통하나'
            bk = (me - timedelta(days=91)).isoformat()
            for a, s in assets.items():
                p0 = s.at(bk); p1 = s.at(ds)
                if p0 and p1: row["c_" + a] = round((p1 / p0 - 1) * 100, 2)
            tl.append(row)
        except Exception as e: log(f"  ⚠ {ds}: {repr(e)[:50]}")
        y, m = nm.year, nm.month
    bt = {}
    for k in REG:
        rows = [r for r in tl if r["k"] == k]
        o = {"n": len(rows), "share": round(len(rows) / max(1, len(tl)) * 100)}
        for a in ("stock", "bond", "gold", "usd"):
            v = [r[a] for r in rows if a in r]
            if v: o[a] = {"avg": round(sum(v) / len(v), 2), "hit": round(sum(1 for x in v if x > 0) / len(v) * 100), "n": len(v)}
            v = [r["c_" + a] for r in rows if "c_" + a in r]
            if v: o["c_" + a] = {"avg": round(sum(v) / len(v), 2), "hit": round(sum(1 for x in v if x > 0) / len(v) * 100), "n": len(v)}
        bt[k] = o
    allv = {a: [r[a] for r in tl if a in r] for a in ("stock", "bond", "gold", "usd", "c_stock", "c_bond", "c_gold", "c_usd")}
    base = {a: {"avg": round(sum(v) / len(v), 2), "hit": round(sum(1 for x in v if x > 0) / len(v) * 100)} for a, v in allv.items() if v}
    # 혼조+동률이면 임의로 고르지 않고 직전 월의 환경을 '유지 추정'으로 표시한다
    carried = False
    if mixed and tie and tl:
        best = tl[-1]["k"]; carried = True
        second = next(k for k in sorted(fits, key=lambda k: -fits[k]) if k != best)
    # 현재 환경 지속 개월
    streak = 1
    for r in reversed(tl):
        if r["k"] == best: streak += 1
        else: break
    # 자산 최근 실적(1M·3M)
    now_ret = {}
    for a, s in assets.items():
        c = s.at(today); p1 = s.ago(today, 30); p3 = s.ago(today, 91)
        if c: now_ret[a] = {"m1": round((c / p1 - 1) * 100, 1) if p1 else None, "m3": round((c / p3 - 1) * 100, 1) if p3 else None}
    out = {"as_of": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "regime": {"k": best, "label": REG[best], "mixed": mixed, "second": second, "G": G, "I": I, "fits": fits, "streak": streak, "carried": carried},
           "feats": F, "labels": REG, "matrix": MATRIX, "gold_sub": gold_sub, "timeline": tl[-60:], "backtest": bt, "base": base, "bt_from": tl[0]["d"] if tl else None, "bt_n": len(tl), "now_ret": now_ret,
           "note": "임계값은 통상 기준으로 사전에 정했고, 백테스트를 본 뒤 고친 것은 '성장 음수일 때 금리하락 감점' 1건(침체가 전혀 안 잡히던 논리 오류). 백테스트 수익률: S&P500 지수(배당 제외) · IEF(수정주가) · 금 선물 · 달러지수(광의). 이후 3개월(91일) 기준, 월말 표본이라 구간이 겹친다."}
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    log(f"[matrix] ✅ 지금 = {REG[best]}{' (혼조)' if mixed else ''} · G {G:+d} · I {I:+d} · 적합도 {fits} · 타임라인 {len(tl)}개월 → {OUT}")
    for k, o in bt.items():
        log(f"   {REG[k]:<14} n={o['n']:>3} " + " ".join(f"{a} {o[a]['avg']:+.1f}%/{o[a]['hit']}%" for a in ("stock", "bond", "gold", "usd") if a in o))
    for k, o in bt.items():
        log(f"   [동행] {REG[k]:<12} " + " ".join(f"{a} {o['c_'+a]['avg']:+.1f}%/{o['c_'+a]['hit']}%" for a in ("stock", "bond", "gold", "usd") if "c_" + a in o))
    log("   전체 평균        " + " ".join(f"{a} {base[a]['avg']:+.1f}%/{base[a]['hit']}%" for a in base))

if __name__ == "__main__":
    main()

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
한국판(2026-12-12 추가): 같은 틀을 ECOS 10지표로 — 수출·선행지수·소비자심리·회사채 스프레드·KOSPI 200일선 / CPI·국고3년·국고10년·기준금리·원달러.
  자산 = KOSPI · 국고채10년 ETF · 원화 금 · 원/달러. 산출 JSON 은 {us:{…}, kr:{…}}.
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

def pick(G, I, pol=0):
    """pol = 기준금리 항목 점수(+1 인상 중·인상 반영 / −1 인하). (2026-12-12 사용자 지적 "기준금리 인상했는데 금리 하락이 맞나")
       중앙은행이 올리는 중이면 '금리 하락' 환경이라 부를 수 없다 → 금리하락 적합도 −1.5, 반대로 인하 중인데 '고금리'도 −1.5.
       실측: 2013~ 167개월 중 '금리하락 판정 & 인상 중'은 한국 2개월(2019-01·2026-10)뿐 — 과거 판정은 거의 안 바뀌고 지금 같은 엇갈림만 '혼조'로 내려간다."""
    # 금리하락(dis)은 성장이 버텨 줄 때만 — G<0 이면 G 를 그대로 감점(1차 실측: 감점이 약해 2013~ 침체 판정이 2개월뿐, 2020-03 급락도 '금리 하락'으로 분류됐다)
    fits = {"ref": I, "rsk": -G, "dis": -I + (0.3 * G if G >= 0 else G), "rec": G - 0.5 * abs(I)}
    if pol > 0: fits["dis"] -= 1.5
    if pol < 0: fits["ref"] -= 1.5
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

# ══ 한국판 (2026-12-12 사용자 요청) ══════════════════════════════════════════════
#  성장·위험선호 G: 수출 3M 평균 YoY · 선행지수 순환변동치 3M 변화 · 소비자심리지수 · 회사채(AA-) 신용스프레드 · KOSPI vs 200일선
#  물가·금리   I: CPI YoY 3M 변화 · 국고 3년 3M 변화 · 국고 10년 3M 변화 · 기준금리 6M 변화(오늘은 국고3년−기준금리 선반영 추가) · 원/달러 3M 변화(원화 약세=수입물가↑)
#  전부 한국은행 ECOS. 월 자료는 '공표 가능일'로 날짜를 찍어 미래참조를 막는다(수출 익월 1일 · CPI 익월 5일 · 선행지수 약 2개월 뒤 · CSI 당월 말).
def _ecos(stat, cyc, item, s0, lag_days=0, n=5000):
    import urllib.request
    K = (BASE / "keys" / "ecos.txt").read_text().strip()
    e = date.today().strftime("%Y%m%d" if cyc == "D" else "%Y%m")
    for _ in range(3):
        try:
            j = json.loads(urllib.request.urlopen(f"https://ecos.bok.or.kr/api/StatisticSearch/{K}/json/kr/1/{n}/{stat}/{cyc}/{s0}/{e}/{item}", timeout=40).read())
            rows = (j.get("StatisticSearch") or {}).get("row") or []
            out = []
            for r in rows:
                t = r.get("TIME"); v = r.get("DATA_VALUE")
                if not t or v in (None, ""): continue
                if cyc == "D": ds = f"{t[:4]}-{t[4:6]}-{t[6:]}"
                else:
                    y, m = int(t[:4]), int(t[4:6]); me = date(y + (m == 12), (m % 12) + 1, 1) - timedelta(days=1)
                    ds = (me + timedelta(days=lag_days)).isoformat()
                out.append([ds, float(v)])
            if out: return S(out)
        except Exception as ex: log(f"  ⚠ ecos {stat}/{item}: {repr(ex)[:60]}")
        time.sleep(2)
    return None

def load_kr():
    X = {}
    for k, a in (("exp", ("901Y118", "M", "T002", "201001", 1)), ("cli", ("901Y067", "M", "I16E", "201001", 60)), ("csi", ("511Y002", "M", "FME/99988", "201001", 0)),
                 ("cpi", ("901Y009", "M", "0", "201001", 5)), ("base", ("722Y001", "M", "0101000", "201001", -15)),
                 ("y3", ("817Y002", "D", "010200000", "20110101", 0)), ("y10", ("817Y002", "D", "010210000", "20110101", 0)), ("corp", ("817Y002", "D", "010300000", "20110101", 0)),
                 ("kospi", ("802Y001", "D", "0001000", "20110101", 0)), ("fx", ("731Y001", "D", "0000001", "20110101", 0))):
        r = _ecos(a[0], a[1], a[2], a[3], a[4])
        if r: X[k] = r
        else: log(f"  ❌ KR {k} 없음")
    return X

def score_kr(X, d, pre_bp=None):
    F = []
    def add(axis, key, name, val, sc, rule): F.append({"axis": axis, "k": key, "name": name, "val": val, "s": sc, "rule": rule})
    ex = X["exp"]; i = ex.idx(d)
    if i >= 15:
        yo = (sum(ex.v[i - 2:i + 1]) / sum(ex.v[i - 14:i - 11]) - 1) * 100
        add("G", "exp", "수출 3개월 합 전년비", f"{yo:+.1f}%", 1 if yo > 5 else -1 if yo < -5 else 0, "+5%↑ 확장 / −5%↓ 수축")
    cl = X["cli"]; i = cl.idx(d)
    if i >= 3:
        dv = cl.v[i] - cl.v[i - 3]
        add("G", "cli", "경기선행지수 순환변동치 3M 변화", f"{cl.v[i]:.1f} ({dv:+.1f})", 1 if dv >= 0.3 else -1 if dv <= -0.3 else 0, "+0.3↑ 개선 / −0.3↓ 둔화 (약 2개월 늦게 공표)")
    cs = X["csi"].at(d)
    if cs is not None: add("G", "csi", "소비자심리지수", f"{cs:.1f}", 1 if cs >= 103 else -1 if cs < 95 else 0, "103↑ 낙관 / 95↓ 비관 (100=장기평균)")
    c = X["corp"].at(d); y3 = X["y3"].at(d); c3 = X["corp"].ago(d, 91); y33 = X["y3"].ago(d, 91)
    if None not in (c, y3, c3, y33):
        sp = c - y3; dsp = sp - (c3 - y33)
        add("G", "corp", "회사채(AA-) 신용스프레드", f"{sp:.2f}%p (3M {dsp:+.2f})", -1 if (sp >= 1.0 or dsp >= 0.15) else 1 if (dsp <= 0 and sp < 0.7) else 0, "1.0%p↑ 또는 3M +0.15↑ = 신용 경색 / 0.7%p↓·축소 = 위험선호")
    k = X["kospi"].at(d); ma = X["kospi"].mean(d, 200)
    if k and ma:
        g = (k / ma - 1) * 100
        add("G", "kospi", "KOSPI vs 200일선", f"{g:+.1f}%", 1 if g > 2 else -1 if g < -5 else 0, "+2%↑ 상승 추세 / −5%↓ 추세 붕괴")
    cp = X["cpi"]; i = cp.idx(d)
    if i >= 15:
        y0 = (cp.v[i] / cp.v[i - 12] - 1) * 100; yb = (cp.v[i - 3] / cp.v[i - 15] - 1) * 100
        add("I", "cpi", "소비자물가 전년비 (3개월 전 대비)", f"{y0:.1f}% ({y0-yb:+.1f}%p)", 1 if y0 - yb >= 0.2 else -1 if y0 - yb <= -0.2 else 0, "+0.2%p↑ 재가속 / −0.2%p↓ 둔화")
    if y3 is not None and y33 is not None: add("I", "y3", "국고채 3년 3M 변화", f"{y3:.2f}% ({y3-y33:+.2f}%p)", 1 if y3 - y33 >= 0.25 else -1 if y3 - y33 <= -0.25 else 0, "±0.25%p")
    t = X["y10"].at(d); t3 = X["y10"].ago(d, 91)
    if t is not None and t3 is not None: add("I", "y10", "국고채 10년 3M 변화", f"{t:.2f}% ({t-t3:+.2f}%p)", 1 if t - t3 >= 0.25 else -1 if t - t3 <= -0.25 else 0, "±0.25%p")
    b = X["base"].at(d); b6 = X["base"].ago(d, 182)
    if b is not None and b6 is not None:
        sc = 1 if b - b6 >= 0.2 else -1 if b - b6 <= -0.2 else 0; txt = f"{b:.2f}% (6M {b-b6:+.2f}%p)"
        if pre_bp is not None:
            txt += f" · 국고3년−기준금리 {pre_bp:+d}bp"
            if pre_bp >= 50: sc = 1
            elif pre_bp <= -15: sc = -1
        add("I", "base", "기준금리 방향 (6M 변화 · 시장 선반영)", txt, sc, "인상 중 또는 3년물이 +50bp↑ 선반영 = +1 · 인하 = −1")
    f = X["fx"].at(d); f3 = X["fx"].ago(d, 91)
    if f and f3:
        ch = (f / f3 - 1) * 100
        add("I", "fx", "원/달러 3M 변화", f"{f:,.0f}원 ({ch:+.1f}%)", 1 if ch >= 3 else -1 if ch <= -3 else 0, "+3%↑ 원화 약세=수입물가 압력 / −3%↓ 원화 강세=물가 완화")
    G = sum(x["s"] for x in F if x["axis"] == "G"); I = sum(x["s"] for x in F if x["axis"] == "I")
    return G, I, F

def build(tag, scorer, X, assets, extra_today, note, asset_names):
    """공통: 오늘 판정 + 2013~ 월말 소급 타임라인 + 동행/이후 3개월 백테스트"""
    today = date.today().isoformat()
    G, I, F = scorer(X, today, extra_today)
    pol = next((f["s"] for f in F if f["k"] in ("dff", "base")), 0)
    best, fits, mixed, second = pick(G, I, pol)
    tie = (max(fits.values()) - sorted(fits.values())[-2]) < 0.5      # 1·2위 적합도가 붙어 있으면 어느 쪽이라 말하기 어렵다
    tl = []; cur = date.today(); y, m = 2013, 1
    while True:
        nm = date(y + (m == 12), (m % 12) + 1, 1); me = nm - timedelta(days=1)
        if me >= cur: break
        ds = me.isoformat()
        try:
            g, i, _f = scorer(X, ds); b, _ft, mx, _s = pick(g, i, next((f["s"] for f in _f if f["k"] in ("dff", "base")), 0))
            row = {"d": ds[:7], "k": b, "G": g, "I": i, "mix": mx}
            fwd = (me + timedelta(days=91)).isoformat(); bk = (me - timedelta(days=91)).isoformat()
            for a, s in assets.items():
                p0 = s.at(ds)
                if fwd <= today:
                    p1 = s.at(fwd)
                    if p0 and p1: row[a] = round((p1 / p0 - 1) * 100, 2)
                # 동행(그 환경으로 판정된 직전 3개월) = 표의 직접 검증 · 이후 3개월 = '판정 뒤에 사도 통하나'
                pb = s.at(bk)
                if pb and p0: row["c_" + a] = round((p0 / pb - 1) * 100, 2)
            tl.append(row)
        except Exception as e: log(f"  ⚠ {tag} {ds}: {repr(e)[:50]}")
        y, m = nm.year, nm.month
    AK = ("stock", "bond", "gold", "usd"); bt = {}
    st = lambda v: {"avg": round(sum(v) / len(v), 2), "hit": round(sum(1 for x in v if x > 0) / len(v) * 100), "n": len(v)}
    for k in REG:
        rows = [r for r in tl if r["k"] == k]
        o = {"n": len(rows), "share": round(len(rows) / max(1, len(tl)) * 100)}
        for a in AK:
            for pre in ("", "c_"):
                v = [r[pre + a] for r in rows if pre + a in r]
                if v: o[pre + a] = st(v)
        bt[k] = o
    base = {}
    for a in AK:
        for pre in ("", "c_"):
            v = [r[pre + a] for r in tl if pre + a in r]
            if v: base[pre + a] = st(v)
    carried = False
    if mixed and tie and tl:      # 혼조+동률이면 임의로 고르지 않고 직전 월의 환경을 '유지 추정'으로 표시
        best = tl[-1]["k"]; carried = True
        second = next(k for k in sorted(fits, key=lambda k: -fits[k]) if k != best)
    # 정책금리와 시장금리가 엇갈릴 때 안내 문구
    warn = None
    mk = {f["k"]: f for f in F}
    if pol > 0 and I < 0:
        warn = "기준금리는 인상 중인데 시장금리·물가 지표는 내려가는 중입니다 — 시장이 '인상 막바지'를 먼저 반영하는 구간. 중앙은행이 실제로 멈추기 전까지는 '금리 하락' 환경으로 확정하지 않습니다(적합도 −1.5)."
    elif pol < 0 and I > 0:
        warn = "기준금리는 인하 중인데 시장금리·물가 지표는 오르는 중입니다 — '고금리' 환경으로 확정하지 않습니다(적합도 −1.5)."
    streak = 1
    for r in reversed(tl):
        if r["k"] == best: streak += 1
        else: break
    now_ret = {}
    for a, s in assets.items():
        c = s.at(today); p1 = s.ago(today, 30); p3 = s.ago(today, 91)
        if c: now_ret[a] = {"m1": round((c / p1 - 1) * 100, 1) if p1 else None, "m3": round((c / p3 - 1) * 100, 1) if p3 else None}
    log(f"[matrix:{tag}] ✅ 지금 = {REG[best]}{' (혼조)' if mixed else ''} · G {G:+d} · I {I:+d} · 적합도 {fits} · {len(tl)}개월")
    for pre, lab in (("c_", "동행"), ("", "이후")):
        for k, o in bt.items():
            log(f"   [{lab}] {REG[k]:<13} n={o['n']:>3} " + " ".join(f"{a} {o[pre+a]['avg']:+.1f}%/{o[pre+a]['hit']}%" for a in AK if pre + a in o))
    log("   전체 " + " ".join(f"{a} {v['avg']:+.1f}%/{v['hit']}%" for a, v in base.items()))
    return {"regime": {"k": best, "label": REG[best], "mixed": mixed, "second": second, "G": G, "I": I, "fits": fits, "streak": streak, "carried": carried, "pol": pol, "warn": warn},
            "feats": F, "timeline": tl[-60:], "backtest": bt, "base": base, "bt_from": tl[0]["d"] if tl else None, "bt_n": len(tl), "now_ret": now_ret, "note": note, "assets": asset_names}

NOTE0 = "임계값은 통상 기준으로 사전에 정했고, 백테스트를 본 뒤 고친 것은 '성장 음수일 때 금리하락 감점' 1건(침체가 전혀 안 잡히던 논리 오류). 3개월(91일) 기준, 월말 표본이라 구간이 겹친다. "

def main():
    log("[matrix] 시작")
    prev = jload(OUT)
    bd = jload(DB / "bonds.json"); regb = bd.get("regime") or {}
    out = {"as_of": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "labels": REG, "matrix": MATRIX}
    # ── 미국
    try:
        X = load()
        need = ("cpi", "bei", "y10", "dff", "hy", "vix", "icsa", "nfp", "wti", "spx")
        if any(k not in X for k in need): raise RuntimeError("FRED 필수 계열 누락")
        fut = ((regb.get("cycle") or {}).get("US") or {}).get("futures") or []
        assets = {"stock": X["spx"]}
        for a, sym in (("bond", "IEF"), ("gold", "GC=F")):
            try: assets[a] = yahoo_m(sym)
            except Exception as e: log(f"  ⚠ {sym}: {repr(e)[:60]}")
        if "usd" in X: assets["usd"] = X["usd"]
        us = build("us", score, X, assets, fut[0].get("vs_dff") if fut else None, NOTE0 + "수익률: S&P500 지수(배당 제외) · IEF(수정주가) · 금 선물 · 달러지수(광의).",
                   {"stock": "S&P500", "bond": "美 7-10년 국채(IEF)", "gold": "금 선물($)", "usd": "달러지수(광의)"})
        dc = (regb.get("decomp") or {}).get("m3") or {}
        if dc.get("real") is not None:      # 금 — '실질금리에 따라 상이'
            us["gold_sub"] = {"real": dc["real"], "bei": dc.get("bei"), "us10": dc.get("us10"),
                              "txt": ("실질금리가 오르는 중(3M %+.2f%%p) — 금에 부담(이자 없는 자산의 기회비용↑)" % dc["real"]) if dc["real"] >= 0.1 else
                                     ("실질금리 하락(3M %+.2f%%p) — 금에 우호" % dc["real"]) if dc["real"] <= -0.1 else "실질금리 횡보 — 금은 중립, 달러·지정학이 좌우"}
        out["us"] = us; gold_us = assets.get("gold")
    except Exception as e:
        log(f"[matrix] ❌ US: {repr(e)[:100]} — 직전 값 유지"); out["us"] = prev.get("us"); gold_us = None
    # ── 한국
    try:
        K = load_kr()
        need = ("exp", "cli", "csi", "cpi", "base", "y3", "y10", "corp", "kospi", "fx")
        if any(k not in K for k in need): raise RuntimeError("ECOS 필수 계열 누락")
        assets = {"stock": K["kospi"], "usd": K["fx"]}
        try: assets["bond"] = yahoo_m("148070.KS")      # KIWOOM(구 KOSEF) 국고채10년 — 2011~ 수정주가
        except Exception as e: log(f"  ⚠ 148070: {repr(e)[:60]}")
        try:
            g = gold_us or yahoo_m("GC=F")
            assets["gold"] = S([[d, v * K["fx"].at(d)] for d, v in zip(g.d, g.v) if K["fx"].at(d)])      # 원화 금 = 금 선물($) × 원/달러
        except Exception as e: log(f"  ⚠ krw gold: {repr(e)[:60]}")
        y3 = K["y3"].at(date.today().isoformat()); b = K["base"].at(date.today().isoformat())
        kr = build("kr", score_kr, K, assets, round((y3 - b) * 100) if (y3 is not None and b is not None) else None,
                   NOTE0 + "수익률: KOSPI 지수(배당 제외) · 국고채10년 ETF(148070, 수정주가) · 원화 금(금 선물×환율) · 원/달러(오르면 달러 강세).",
                   {"stock": "KOSPI", "bond": "국고채 10년 ETF", "gold": "원화 금(금 선물×환율)", "usd": "원/달러"})
        us_gs = (out.get("us") or {}).get("gold_sub")
        fx3 = next((f for f in kr["feats"] if f["k"] == "fx"), None)
        if us_gs and fx3: kr["gold_sub"] = dict(us_gs, txt=us_gs["txt"] + f" · 원화 투자자는 환율이 한 번 더 곱해진다(원/달러 {fx3['val']})")
        out["kr"] = kr
    except Exception as e:
        log(f"[matrix] ❌ KR: {repr(e)[:100]} — 직전 값 유지"); out["kr"] = prev.get("kr")
    if not out.get("us") and not out.get("kr"): log("[matrix] ❌ 둘 다 실패 — 파일 유지"); return
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    log(f"[matrix] → {OUT}")

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""today.json 자동 갱신 (UPDATE.md 고정 규칙). 표준 라이브러리만 사용.
usage: update_today.py [close|morning]"""
import json, re, sys, time, html
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
BASE = "https://www.judal.co.kr"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
      "Accept-Language": "ko-KR,ko;q=0.9"}
WD = "월화수목금토일"
TH_SEC, TH_THEME, MAX_PICKS, MIN_THEME_N = 2.0, 4.0, 5, 3


def get(path, tries=3):
    for i in range(tries):
        try:
            return urlopen(Request(BASE + path, headers=UA), timeout=25).read().decode("utf-8", "replace")
        except Exception as e:
            err = e
            time.sleep(1.5 * (i + 1))
    print("FETCH FAIL", path, err, file=sys.stderr)
    return None


def app_sectors():
    t = open("index.html", encoding="utf-8").read()
    i = t.index("const MARKETS = ") + len("const MARKETS = ")
    d, _ = json.JSONDecoder().raw_decode(t[i:])
    kr = [m for m in d if m["id"] == "kr"][0]
    return {s["name"]: [c[0] for c in s["cards"]] for s in kr["sets"]}


def norm(s):
    return re.sub(r"\s+", "", html.unescape(s))


def parse_list():
    """judal 시총 상위 목록 -> {정규화이름: (코드, 원래이름)}, {코드: [테마명]}"""
    codes, themes = {}, {}
    for p in range(1, 11):
        h = get(f"/?view=stockList&type=marketCapDesc&page={p}")
        if not h:
            continue
        for row in re.split(r"(?i)<tr", h):
            m = re.search(r'/stock/code/([0-9A-Z]{6})["\'][^>]*>\s*<b[^>]*>\s*([^<]+?)\s*</b>', row)
            if not m:
                continue
            code, name = m.group(1), html.unescape(m.group(2)).strip()
            codes.setdefault(norm(name), (code, name))
            ts = re.findall(r'themeIdx=\d+[^>]*>\s*([^<]+?)\s*<', row)
            if ts:
                themes.setdefault(code, [])
                for x in ts:
                    x = html.unescape(x).strip()
                    if x and x not in themes[code]:
                        themes[code].append(x)
    return codes, themes


def quote_rows(code):
    h = get(f"/stock/code/{code}/quote")
    if not h:
        return None
    rows = {}
    for tr in re.findall(r"(?is)<tr.*?</tr>", h):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)]
        if not cells or not re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", cells[0]):
            continue
        rate = next((c for c in cells[1:] if "%" in c), None)
        if rate is None and len(cells) > 2:
            rate = cells[2]
        m = re.search(r"[+-]?\d+(?:\.\d+)?", (rate or "").replace(",", ""))
        if m:
            rows[cells[0]] = float(m.group(0))
    return rows


def fmt(x):
    s = f"{x:+.1f}%"
    return "0.0%" if s in ("+0.0%", "-0.0%") else s


def main(mode):
    d = json.load(open("today.json", encoding="utf-8"))
    day = {x["key"]: x for x in d["days"]}
    if NOW.weekday() >= 5:
        print("주말: 종료"); return
    stamp = NOW.strftime("%Y-%m-%d %H:%M KST")
    md = f"{NOW.month}/{NOW.day}({WD[NOW.weekday()]})"

    if mode == "morning":
        t = day["t"]
        if t.get("picks"):
            day["y"].update({k: t[k] for k in ("date", "asof", "picks", "stocks")})
            t.update({"date": f"{md} 장 마감 후 업데이트", "asof": NOW.strftime("%Y-%m-%d"),
                      "picks": [], "stocks": {}})
        else:
            t.update({"date": f"{md} 장 마감 후 업데이트", "asof": NOW.strftime("%Y-%m-%d")})
        d["updated"] = stamp
        json.dump(d, open("today.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("morning done"); return

    if NOW.hour * 60 + NOW.minute < 15 * 60 + 40:
        print("장 마감 전: 종료(장중 값은 쓰지 않음)"); return
    today_key = NOW.strftime("%y.%m.%d")
    sectors = app_sectors()
    codes, themes_by_code = parse_list()
    print("list stocks:", len(codes), "with themes:", len(themes_by_code))
    if len(codes) < 300:
        h = get("/?view=stockList&type=marketCapDesc&page=1") or ""
        i = h.find("/stock/code/")
        print("DEBUG len", len(h), "SAMPLE:", h[max(0, i - 600):i + 1500].replace("\n", " "))
    names = sorted({n for v in sectors.values() for n in v})
    todo = {n: codes[norm(n)][0] for n in names if norm(n) in codes}
    print("app stocks:", len(names), "matched:", len(todo))
    if len(todo) < 250:
        sys.exit("종목 목록 파싱 실패(매칭 부족): 갱신 중단")

    # 휴장일 확인: 삼성전자 최신 행이 오늘이 아니면 종료
    chk = quote_rows(codes.get(norm("삼성전자"), ("005930",))[0])
    if not chk or today_key not in chk:
        print("오늘 종가 행 없음(휴장일 또는 미반영): 종료"); return

    def job(n):
        r = quote_rows(todo[n])
        return n, (r.get(today_key) if r else None)
    with ThreadPoolExecutor(8) as ex:
        rate = {n: v for n, v in ex.map(job, todo) if v is not None}
    print("rates:", len(rate))
    if len(rate) < 0.8 * len(todo):
        sys.exit("오늘 종가 확보 종목 부족: 갱신 중단(기존 값 유지)")

    cands = []
    for sn, mem in sectors.items():
        v = [rate[m] for m in mem if m in rate]
        if len(v) >= 3:
            cands.append(dict(n=sn, avg=sum(v) / len(v), mem=mem, v=v, theme=False))
    # 테마: 앱 종목 5개 이상
    tmem = {}
    for n, c in todo.items():
        for th in themes_by_code.get(c, []):
            tmem.setdefault(th, []).append(n)
    for th, mem in tmem.items():
        v = [rate[m] for m in mem if m in rate]
        if len(v) >= MIN_THEME_N:
            cands.append(dict(n=th, avg=sum(v) / len(v), mem=mem, v=v, theme=True))
    for c in sorted(cands, key=lambda c: -abs(c["avg"]))[:30] + [c for c in cands if any(k in c["n"] for k in ("지역화폐", "로봇"))]:
        print("CAND", "T" if c["theme"] else "S", c["n"], f"{c['avg']:+.1f}%", f"{len(c['v'])}/{len(c['mem'])}")
    for th in tmem:
        if "지역화폐" in th or "로봇" in th:
            print("THEMEMEM", th, [(m, rate.get(m)) for m in tmem[th]])
    ok = [c for c in cands if abs(c["avg"]) >= (TH_THEME if c["theme"] else TH_SEC)]
    ok.sort(key=lambda c: -abs(c["avg"]))
    secs = [c for c in ok if not c["theme"]]
    picks = []
    for c in ok:
        if c["theme"]:
            same = [s for s in secs if s["avg"] * c["avg"] > 0 and abs(s["avg"]) >= TH_SEC]
            if any(len(set(c["mem"]) & set(s["mem"])) / len(c["mem"]) >= 0.6 for s in same):
                continue
        picks.append(c)
        if len(picks) == MAX_PICKS:
            break
    picks.sort(key=lambda c: -c["avg"])

    out, stocks = [], {}
    for c in picks:
        vv = [rate[m] for m in c["mem"] if m in rate]
        up, dn = sum(1 for x in vv if x > 0), sum(1 for x in vv if x < 0)
        p = {"n": c["n"], "rate": fmt(c["avg"]), "why": f"{c['n']} {len(vv)}종목 평균 {fmt(c['avg'])}"}
        if c["theme"]:
            p["theme"] = True
            p["members"] = c["mem"]
        out.append(p)
        for m in c["mem"]:
            if m in rate:
                stocks[m] = fmt(rate[m])
        print(p["why"], f"(상승 {up}·하락 {dn})")
    t = day["t"]
    t["date"] = f"{md} 국장 마감 기준 · 섹터·테마 중 평균 등락률(절댓값)이 가장 큰 {MAX_PICKS}개"
    t["asof"] = NOW.strftime("%Y-%m-%d")
    t["picks"], t["stocks"] = out, stocks
    d["updated"] = stamp
    json.dump(d, open("today.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("close done:", len(out), "picks")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "close")

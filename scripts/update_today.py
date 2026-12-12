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


def pick_for(sectors, themes_by_code, todo, rate):
    """한 거래일의 등락률 맵 -> (picks, stocks, 요약줄)"""
    cands = []
    for sn, mem in sectors.items():
        v = [rate[m] for m in mem if m in rate]
        if len(v) >= 3:
            cands.append(dict(n=sn, avg=sum(v) / len(v), mem=mem, theme=False))
    tmem = {}
    for n, c in todo.items():
        for th in themes_by_code.get(c, []):
            tmem.setdefault(th, []).append(n)
    for th, mem in tmem.items():
        v = [rate[m] for m in mem if m in rate]
        if len(v) >= MIN_THEME_N:
            cands.append(dict(n=th, avg=sum(v) / len(v), mem=mem, theme=True))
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
        vs = sorted(((rate[m], m) for m in c["mem"] if m in rate), reverse=True)
        up, dn = sum(1 for x, _ in vs if x > 0), sum(1 for x, _ in vs if x < 0)
        p = {"n": c["n"], "rate": fmt(c["avg"]), "why": f"{c['n']} {len(vs)}종목 평균 {fmt(c['avg'])}"}
        top = ", ".join(f"{m} {fmt(x)}" for x, m in vs[:2] if x > 0)
        bot = ", ".join(f"{m} {fmt(x)}" for x, m in vs[::-1][:2] if x < 0)
        parts = ([f"상승 상위는 {top}"] if top else []) + ([f"하락 상위는 {bot}"] if bot else [])
        lines = [f"이 {'테마' if c['theme'] else '섹터'} {len(vs)}종목의 평균 등락률은 {fmt(c['avg'])}였어요(상승 {up} · 하락 {dn})."]
        if parts:
            lines.append(", ".join(parts) + "였어요.")
        lines.append("업종 개별 원인은 확인하지 못했어요.")
        p["reason"] = "\n".join(lines)
        if c["theme"]:
            p["theme"] = True
            p["members"] = c["mem"]
        out.append(p)
        for x, m in vs:
            stocks[m] = fmt(x)
        print(p["why"], f"(상승 {up}·하락 {dn})")
    return out, stocks


def label(dkey, prefix_title, kospi=None):
    yy, mm, dd = (int(x) for x in dkey.split("."))
    dt = datetime(2000 + yy, mm, dd)
    return f"{mm}/{dd}({WD[dt.weekday()]})", dt.strftime("%Y-%m-%d")


def main(mode):
    """언제 실행해도 같은 결과(멱등): 가장 최근 두 거래일(오늘=최신 마감일, 어제=그 전 거래일)을 계산해 쓴다.
    주말·휴장일이면 직전 거래일이 '오늘'이 된다."""
    d = json.load(open("today.json", encoding="utf-8"))
    day = {x["key"]: x for x in d["days"]}
    sectors = app_sectors()
    codes, themes_by_code = parse_list()
    print("list stocks:", len(codes), "with themes:", len(themes_by_code))
    names = sorted({n for v in sectors.values() for n in v})
    todo = {n: codes[norm(n)][0] for n in names if norm(n) in codes}
    print("app stocks:", len(names), "matched:", len(todo))
    if len(todo) < 250:
        sys.exit("종목 목록 파싱 실패(매칭 부족): 갱신 중단")

    def job(n):
        return n, quote_rows(todo[n])
    with ThreadPoolExecutor(8) as ex:
        rows = {n: r for n, r in ex.map(job, todo) if r}
    print("quote rows:", len(rows))
    if len(rows) < 0.8 * len(todo):
        sys.exit("종가 확보 종목 부족: 갱신 중단(기존 값 유지)")

    # 거래일 목록: 종목들의 날짜 합집합 중 충분히 많은 종목이 가진 날짜만
    cnt = {}
    for r in rows.values():
        for k in r:
            cnt[k] = cnt.get(k, 0) + 1
    dates = sorted((k for k, c in cnt.items() if c >= 0.8 * len(rows)), reverse=True)
    if NOW.weekday() < 5 and NOW.hour * 60 + NOW.minute < 15 * 60 + 40:
        today = NOW.strftime("%y.%m.%d")
        dates = [k for k in dates if k != today]  # 장중 값은 쓰지 않음
    print("trading dates:", dates[:4])
    if len(dates) < 2:
        sys.exit("거래일 데이터 부족: 갱신 중단")
    for key, dk in (("t", dates[0]), ("y", dates[1])):
        rate = {n: r[dk] for n, r in rows.items() if dk in r}
        if len(rate) < 0.8 * len(todo):
            print("skip", key, dk, "coverage", len(rate)); continue
        md, iso = label(dk, key)
        out, stocks = pick_for(sectors, themes_by_code, todo, rate)
        x = day[key]
        x["date"] = f"{md} 국장 마감 기준 · 섹터·테마 중 평균 등락률(절댓값)이 가장 큰 {MAX_PICKS}개"
        x["asof"] = iso
        x["picks"], x["stocks"] = out, stocks
        print(key, dk, [p["why"] for p in out])
    d["updated"] = NOW.strftime("%Y-%m-%d %H:%M KST")
    json.dump(d, open("today.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("done")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "refresh")

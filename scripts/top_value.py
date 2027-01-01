#!/usr/bin/env python3
"""가장 최근 거래일 거래대금 상위 종목 -> top_value.json (표준 라이브러리만)"""
import json, sys, re, time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode
KST = timezone(timedelta(hours=9))
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/124 Safari/537.36",
     "Referer": "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201020101",
     "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "Accept": "application/json, text/javascript, */*"}
def krx(day):
    body = urlencode({"bld": "dbms/MDC/STAT/standard/MDCSTAT01501", "locale": "ko_KR", "mktId": "ALL", "trdDd": day,
                      "share": "1", "money": "1", "csvxls_isNo": "false"}).encode()
    r = urlopen(Request("https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", data=body, headers=H), timeout=40)
    return json.loads(r.read().decode("utf-8", "replace"))
out = None
d = datetime.now(KST)
for i in range(12):
    day = (d - timedelta(days=i)).strftime("%Y%m%d")
    try:
        j = krx(day)
    except Exception as e:
        print("KRX fail", day, repr(e)[:200]); continue
    rows = j.get("OutBlock_1") or []
    print(day, "rows", len(rows))
    if len(rows) > 500:
        rows = [r for r in rows if re.fullmatch(r"[\d,]+", r.get("ACC_TRDVAL") or "") and re.fullmatch(r"[\d,]+", r.get("MKTCAP") or "")]
        if len(rows) < 500:
            print("휴장/미집계", day); continue
        rows.sort(key=lambda r: -int(r["ACC_TRDVAL"].replace(",", "")))
        json.dump({"date": day, "all": [{"code": r["ISU_SRT_CD"], "name": r["ISU_ABBRV"], "market": r["MKT_NM"], "cap": int(r["MKTCAP"].replace(",", ""))} for r in rows]}, open("all_caps.json", "w", encoding="utf-8"), ensure_ascii=False)
        out = {"date": day, "top": [{"rank": k + 1, "code": r["ISU_SRT_CD"], "name": r["ISU_ABBRV"], "market": r["MKT_NM"],
               "sector": r.get("SECT_TP_NM", ""), "value": int(r["ACC_TRDVAL"].replace(",", "")),
               "cap": int(r["MKTCAP"].replace(",", "")), "rate": r.get("FLUC_RT")} for k, r in enumerate(rows[:200])]}
        break
if not out:
    sys.exit("KRX 실패")
json.dump(out, open("top_value.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", out["date"], len(out["top"]))

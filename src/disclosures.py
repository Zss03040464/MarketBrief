"""Public HKEXnews announcement index. Metadata only, not PDF analysis."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import html
import json
import re
import urllib.parse
import urllib.request
from src.feeds import FeedItem

HK = ZoneInfo("Asia/Hong_Kong")
BASE = "https://www1.hkexnews.hk"
SEARCH = BASE + "/search/titleSearchServlet.do"
PUBLIC = BASE + "/search/titlesearch.xhtml?lang=zh"
LIMIT = 500

def category_of(text):
    if any(w in text for w in ("盈利警告","盈利預喜","盈利預警","盈利預告","溢利預警")):
        return "盈利预警"
    if any(w in text for w in ("董事會召開日期","董事會會議日期","董事會會議召開日期","董事會會議通告")):
        return "董事会日期"
    if any(w in text for w in ("中期業績","年度業績","季度業績","全年業績","末期業績")):
        return "业绩公告"
    if any(w in text for w in ("須予披露的交易","重大交易","非常重大","關連交易","收購及合併","合併及收購")):
        return "交易及并购"
    if any(w in text for w in ("股份購回","股份回購")):
        return "股份回购"
    if any(w in text for w in ("股息或分派","股息","派息")):
        return "股息分派"
    if any(w in text for w in ("停牌","復牌","內幕消息","內幕信息")):
        return "内幕消息或停复牌"
    return "其他公告"

def parse_disclosures(payload, now, watchlist):
    raw=payload.get("result")
    rows=json.loads(raw) if isinstance(raw,str) else raw
    if not isinstance(rows,list):
        raise ValueError("missing disclosure rows")
    watch={x["symbol"]:x for x in watchlist if x["market"]=="HK"}
    cutoff=now.timestamp()-48*3600
    output=[]; seen=set()
    for r in rows:
        try:
            code=str(r["STOCK_CODE"]).strip()
            if not re.fullmatch(r"\d{1,5}",code):
                continue
            symbol=str(int(code)).zfill(4)+".HK"
            title=" ".join(html.unescape(str(r["TITLE"])).split())
            company=" ".join(html.unescape(str(r["STOCK_NAME"])).split())
            stamp=datetime.strptime(r["DATE_TIME"],"%d/%m/%Y %H:%M").replace(tzinfo=HK)
            ts=int(stamp.timestamp())
            if ts<cutoff or ts>now.timestamp()+300 or not title:
                continue
            category=html.unescape(str(r.get("LONG_TEXT") or r.get("SHORT_TEXT") or ""))
            category=" ".join(re.sub(r"<[^>]*>"," ",category).split())
            kind=category_of(category+" "+title)
            path=r.get("FILE_LINK") or ""
            url=urllib.parse.urljoin(BASE,path)
            if urllib.parse.urlsplit(url).hostname not in {"www1.hkexnews.hk","www.hkexnews.hk"} or not path.startswith(("/listedco/","https://")):
                url=""
            nid=str(r["NEWS_ID"])
            key=(nid,symbol)
            if key in seen:
                continue
            seen.add(key)
            output.append(dict(id=nid,symbol=symbol,company=company,title=title,category=category,kind=kind,
                ts=ts,time=stamp.strftime("%m-%d %H:%M"),url=url,watch=symbol in watch,
                file_type=str(r.get("FILE_TYPE","")),size=str(r.get("FILE_INFO",""))))
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
    try:
        total=int(payload.get("recordCnt") or (rows[0].get("TOTAL_COUNT") if rows else 0) or 0)
    except (ValueError,TypeError):
        total=None
    return dict(ok=True,rows=sorted(output,key=lambda r:(r["ts"],r["id"]),reverse=True),returned=len(rows),
                total=total,limited=bool(total is not None and total>len(rows)),fetched_at=now.isoformat(timespec="seconds"))

def fetch_disclosures(watchlist):
    now=datetime.now(HK)
    params=dict(sortDir=0,sortByOptions="DateTime",category=0,market="SEHK",stockId=-1,documentType=-1,
                fromDate=(now-timedelta(days=2)).strftime("%Y%m%d"),toDate=now.strftime("%Y%m%d"),lang="ZH",rowRange=LIMIT)
    try:
        req=urllib.request.Request(SEARCH+"?"+urllib.parse.urlencode(params),headers={
            "User-Agent":"MarketBrief/1.0 (public announcement index)","Referer":PUBLIC,"Accept":"application/json"})
        with urllib.request.urlopen(req,timeout=15) as response:
            return parse_disclosures(json.load(response),now,watchlist)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        return dict(ok=False,rows=[],returned=0,total=None,limited=False,error=type(exc).__name__)

def disclosure_feeds(result):
    """Only selected material titles enter the editorial feed, not routine filings."""
    priority={"盈利预警","业绩公告","交易及并购","内幕消息或停复牌"}
    items=[]
    for row in result.get("rows",[]):
        if row["kind"] not in priority or not row["url"]:
            continue
        # Keep selected watchlist disclosures, plus a small sample of latest material market disclosures.
        items.append(row)
    items.sort(key=lambda r:(r["watch"],r["kind"] in {"盈利预警","内幕消息或停复牌"},r["ts"]),reverse=True)
    out=[]
    for row in items[:12]:
        topic={"盈利预警":"财报与业绩","业绩公告":"财报与业绩","交易及并购":"港股公司动态","内幕消息或停复牌":"港股公司动态"}[row["kind"]]
        out.append(FeedItem("hkex-"+row["id"]+"-"+row["symbol"],"港交所披露易","港股",row["time"],row["ts"],
            2 if row["watch"] or row["kind"] in {"盈利预警","内幕消息或停复牌"} else 1,
            row["company"]+"："+row["title"],
            "披露易公告索引："+row["category"]+"。仅采集标题及公告元数据，尚未解析正文；请打开原始公告核对。",
            row["url"],[row["symbol"]],topic))
    return out

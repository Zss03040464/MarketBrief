"""Market discovery, earnings calendar and explainable editorial event groups."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from difflib import SequenceMatcher
import hashlib
import html
import json
import math
from pathlib import Path
import re
import urllib.parse
import urllib.request
from src.editorial import annotate_quote, comparable_headlines, score_event, editorial_angle

BJ = ZoneInfo("Asia/Shanghai")
MARKETS = {"US": ("m:105,m:106,m:107", 5_000_000, "USD"),
           "HK": ("m:116+t:3,m:116+t:4", 5_000_000, "HKD")}
RANKS = {"涨幅": ("f3", 1), "跌幅": ("f3", 0), "成交额": ("f6", 1)}
EASTMONEY = "https://push2.eastmoney.com/api/qt/clist/get"
EASTMONEY_ENDPOINTS = (EASTMONEY, "https://push2delay.eastmoney.com/api/qt/clist/get", "https://82.push2.eastmoney.com/api/qt/clist/get")
NASDAQ = "https://api.nasdaq.com/api/calendar/earnings"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36", "Accept": "application/json", "Referer": "https://www.nasdaq.com/"}

def request_json(url, params, timeout=9):
    headers = dict(HEADERS)
    if "eastmoney.com" in url:
        headers["Referer"] = "https://quote.eastmoney.com/"
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)

def number(v):
    if isinstance(v, bool):
        raise ValueError("invalid number")
    f = float(v)
    if not math.isfinite(f):
        raise ValueError("invalid number")
    return f

def parse_movers(payload, market, rank):
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("diff"), list):
        raise ValueError("missing ranking data")
    _, threshold, currency = MARKETS[market]
    rows = []
    for r in data["diff"]:
        try:
            code = str(r["f12"])
            if not re.fullmatch(r"[A-Za-z0-9.\-]{1,15}", code):
                continue
            turnover, change, price, ts = (number(r[k]) for k in ("f6","f3","f2","f124"))
            if turnover < threshold or price <= 0 or ts <= 0:
                continue
            if rank == "涨幅" and change <= 0 or rank == "跌幅" and change >= 0:
                continue
            local = datetime.fromtimestamp(ts, ZoneInfo("America/New_York" if market == "US" else "Asia/Hong_Kong"))
            symbol = code.zfill(4).lstrip("0").zfill(4) + ".HK" if market == "HK" else code
            rows.append(dict(symbol=symbol, name=str(r["f14"]), change=change, price=price,
                             turnover=turnover, currency=currency, time=local.strftime("%Y-%m-%d %H:%M %Z"),
                             date=local.date().isoformat(), market=market, observed_ts=int(ts)))
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            continue
    return {"market":market,"rank":rank,"ok":True,"total":data.get("total"),"sample":len(data["diff"]),"rows":rows[:10]}

def fetch_movers(market, rank):
    fs, _, _ = MARKETS[market]
    fid, po = RANKS[rank]
    errors = []
    for endpoint in EASTMONEY_ENDPOINTS:
        try:
            result = parse_movers(request_json(endpoint, dict(pn=1,pz=50,po=po,np=1,fltt=2,fid=fid,fs=fs,fields="f12,f14,f3,f2,f6,f13,f124"),timeout=5), market, rank)
            result["fetched_at"] = datetime.now(BJ).strftime("%Y-%m-%d %H:%M:%S")
            result["endpoint"] = urllib.parse.urlsplit(endpoint).hostname
            return result
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            errors.append(f"{urllib.parse.urlsplit(endpoint).hostname}: {type(exc).__name__}")
    return {"market":market,"rank":rank,"ok":False,"rows":[],"sample":0,"errors":errors}

def merge_rank_cache(ranks, previous):
    """Keep last successful snapshots, never score them as fresh evidence."""
    cache = dict(previous)
    rendered = []
    for result in ranks:
        key = result["market"] + "/" + result["rank"]
        if result["ok"]:
            cache[key] = dict(result)
            rendered.append(result)
        elif key in cache and cache[key].get("ok"):
            rendered.append(dict(cache[key], ok=False, cached=True, errors=result.get("errors", [])))
        else:
            rendered.append(result)
    return rendered, cache

def parse_calendar(payload, day):
    data=payload.get("data")
    if not isinstance(data,dict) or "rows" not in data:
        raise ValueError("missing calendar response")
    rows=data["rows"] or []
    if not isinstance(rows,list):
        raise ValueError("invalid calendar rows")
    results=[]
    for row in rows:
        if not row.get("symbol"):
            continue
        results.append(dict(symbol=str(row["symbol"]),name=str(row.get("name","")), time={"time-pre-market":"盘前","time-after-hours":"盘后","time-not-supplied":"未公布"}.get(row.get("time"),"未公布"),
                            eps=str(row.get("epsForecast") or "—")))
    return {"date":day,"ok":True,"rows":results}

def fetch_calendar(day):
    try:
        return parse_calendar(request_json(NASDAQ,{"date":day}),day)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"date":day,"ok":False,"rows":[]}

def fetch_research():
    start=datetime.now(ZoneInfo("America/New_York")).date()
    dates=[(start+timedelta(days=i)).isoformat() for i in range(8) if (start+timedelta(days=i)).weekday()<5][:5]
    with ThreadPoolExecutor(max_workers=6) as pool:
        ranks=list(pool.map(lambda t:fetch_movers(*t),[(m,r) for m in MARKETS for r in RANKS]))
        calendar=list(pool.map(fetch_calendar,dates))
    return {"ranks":ranks,"calendar":calendar}

def rank_index(research):
    """Index returned rank entries without pretending to have all-market data."""
    index = {}
    for rank in research.get("ranks", []):
        if not rank["ok"]:
            continue
        for r in rank["rows"]:
            row = index.setdefault(r["symbol"], dict(r, ranks=[]))
            if rank["rank"] not in row["ranks"]:
                row["ranks"].append(rank["rank"])
    return index

def attach_discovery_symbols(feeds, research):
    """Match ranked names or explicit ticker mentions conservatively."""
    index = rank_index(research)
    for item in feeds:
        text = item.title + " " + item.summary
        matched = set(item.matched_symbols)
        for symbol, row in index.items():
            name = row["name"].strip()
            ticker = symbol if row["market"] == "HK" else symbol.upper()
            explicit = bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(ticker) + r"(?![A-Za-z0-9])", text)) if len(ticker) >= 3 else False
            if row["market"] == "US":
                explicit = explicit or bool(re.search(r"(?<![A-Za-z0-9])\$" + re.escape(ticker) + r"(?![A-Za-z0-9])", text))
            has_cjk = bool(re.search(r"[\u4e00-\u9fff]", name))
            name_match = (len(name) >= 3 and name in text) if has_cjk else (len(name) >= 8 and bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", text, re.I)))
            if explicit or name_match:
                matched.add(symbol)
        item.matched_symbols = sorted(matched)
    return feeds

def event_groups(feeds, quotes, research=None):
    """Conservative lexical event grouping: preserve different numeric facts and source links."""
    def normalized(s):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]","",s.lower())
    groups=[]
    for f in sorted(feeds,key=lambda x:(x.importance,x.ts),reverse=True):
        title=normalized(f.title)
        if not title: continue
        match=None
        for group in groups:
            leader=group[0]
            if f.topic!=leader.topic or abs(f.ts-leader.ts)>36*3600 or not comparable_headlines(f.title,leader.title): continue
            a,b=title,normalized(leader.title)
            same_symbols=bool(set(f.matched_symbols)&set(leader.matched_symbols))
            threshold=.72 if same_symbols else .87
            if min(len(a),len(b))>=12 and SequenceMatcher(None,a,b).ratio()>=threshold:
                match=group;break
        if match is None: groups.append([f])
        else: match.append(f)
    quote_map={q.symbol:q for q in quotes if q.ok}
    discovery=rank_index(research or {})
    result=[]
    for group in groups:
        f=group[0]
        syms=sorted({s for item in group for s in item.matched_symbols})
        latest_ts=max(x.ts for x in group)
        related=[]
        for symbol in syms:
            q=quote_map.get(symbol)
            r=discovery.get(symbol)
            if q:
                row=dict(symbol=q.symbol,name=q.name,market=q.market,change=q.change_pct,date=q.trade_date,
                         observed_ts=q.observed_ts,source="Yahoo Finance 日线",ranks=r["ranks"] if r else [])
                if r and r["date"] == q.trade_date:
                    row["comparison"] = {"source":"东方财富", "change":r["change"], "difference_pp":round(abs(r["change"]-q.change_pct),2)}
                related.append(annotate_quote(row,latest_ts))
            elif r:
                related.append(annotate_quote(dict(symbol=symbol,name=r["name"],market=r.get("market"),change=r["change"],date=r["date"],observed_ts=r.get("observed_ts",0),source="东方财富榜单快照",ranks=r["ranks"]),latest_ts))
        score, breakdown = score_event(group,related)
        eid=hashlib.sha256(normalized(f.title).encode()).hexdigest()[:14]
        result.append(dict(id=eid,title=f.title,topic=f.topic,summary=f.summary[:300],score=score,score_breakdown=breakdown,angle=editorial_angle(group),ts=latest_ts,
                           symbols=syms,related=related,
                           evidence=[dict(title=x.title,source=x.source,time=x.time_str,ts=x.ts,url=x.link) for x in group]))
    return sorted(result,key=lambda x:(x["score"],x["ts"]),reverse=True)

def esc(v):
    return html.escape(str(v),quote=True)

def link(url,label="原文"):
    if isinstance(url,str) and url.startswith("https://"):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)}</a>'
    return "链接缺失"

def render_research(research, events, health):
    rank_cards=[]
    for rank in research.get("ranks",[]):
        market=rank["market"]; label="美股" if market=="US" else "港股"
        rows="".join(f'<tr><td>{esc(r["name"])}<div class="q-sub">{esc(r["symbol"])} · <button class="symbol-find" data-symbol="{esc(r["symbol"])}">相关选题</button></div></td><td class="num">{r["price"]:.3f}</td><td class="num">{r["change"]:+.2f}%</td><td class="num">{r["turnover"]/1e6:,.1f}</td><td>{esc(r["time"])}</td></tr>' for r in rank["rows"])
        body=(f'<div class="table-scroll"><table><thead><tr><th>标的</th><th>价格</th><th>涨跌</th><th>成交额(百万{MARKETS[market][2]})</th><th>数据时间</th></tr></thead><tbody>{rows}</tbody></table></div>' if rows else '<p>接口失败，暂无数据。</p>' if not rank["ok"] else '<p>本次样本内没有符合流动性门槛的标的。</p>')
        status = ("本次获取失败 · 上次成功快照（北京时间 "+str(rank.get("fetched_at","未知"))+"）" if rank.get("cached") else "本次获取成功" if rank["ok"] else "本次获取失败")
        rank_cards.append(f'<article class="topic-card"><h3>{label} · {esc(rank["rank"])}榜</h3><p><strong>{esc(status)}</strong></p><small>源站返回 {esc(rank.get("sample",0))} 条，源站覆盖约 {esc(rank.get("total") or "未知")} 项（含ETF等）</small>{body}</article>')
    calendar_cards=[]
    for day in research.get("calendar",[]):
        rows="".join(f'<tr><td>{esc(r["symbol"])} <button class="symbol-find" data-symbol="{esc(r["symbol"])}">相关选题</button></td><td>{esc(r["name"])}</td><td>{esc(r["time"])}</td><td>{esc(r["eps"])}</td></tr>' for r in day["rows"])
        body=f'<div class="table-scroll"><table><thead><tr><th>代码</th><th>公司</th><th>预计时段</th><th>EPS预期</th></tr></thead><tbody>{rows}</tbody></table></div>' if rows else '<p>该日源站未返回日程。</p>' if day["ok"] else '<p>日历获取失败；不能视作无财报。</p>'
        calendar_cards.append(f'<article class="topic-card"><h3>{esc(day["date"])}（美东） · {len(day["rows"])} 项</h3>{body}</article>')
    event_cards=[]
    for event in events:
        sources="".join(f'<li>{esc(x["source"])} · {esc(x["time"])} 北京时间 · {esc(x["title"])} · {link(x["url"])}</li>' for x in event["evidence"])
        related_html=[]
        for q in event["related"]:
            comparison=q.get("comparison")
            cross=f' · 同交易日东方财富 {comparison["change"]:+.2f}%（差 {comparison["difference_pp"]:.2f} 个百分点，口径需核验）' if comparison else ""
            related_html.append(f'<li>{esc(q["name"])} {q["change"]:+.2f}% · {esc(q["date"] or "日期未知")} · {esc(q["source"])} · <strong>{esc(q["timing_label"])}</strong>{esc(cross)}</li>')
        rel="<ul>"+"".join(related_html)+"</ul>" if related_html else "<p>暂无匹配关注池或榜单行情</p>"
        breakdown=" · ".join(f'{esc(x["label"])} {x["points"]}/{x["max"]}' for x in event["score_breakdown"])
        angle=event.get("angle",{})
        angle_html=f'<p class="editorial-angle"><strong>{esc(angle.get("format","资讯快讯"))}</strong> · {esc(angle.get("angle",""))}<br><small>核对：{esc(angle.get("checks",""))}</small></p>'
        timestamp=datetime.fromtimestamp(event["ts"],BJ).strftime("%m-%d %H:%M") if event["ts"] else "时间未知"
        event_cards.append(f'<article class="topic-card event-card" data-id="{esc(event["id"])}" data-symbols="{esc(" ".join(event["symbols"]))}" data-topic="{esc(event["topic"])}" data-score="{event["score"]}" data-ts="{event["ts"]}"><div class="topic-head"><h3>{esc(event["title"])}</h3><small>{event["score"]}/9 · {len(event["evidence"])} 条证据</small></div><p class="q-sub">{esc(event["topic"])} · {esc(timestamp)} 北京时间 · {esc(" / ".join(event["symbols"]) or "未匹配标的")}</p><p>{esc(event["summary"])}</p>{angle_html}<details><summary>选题评分依据</summary><p>{breakdown}</p></details><div class="market-evidence"><strong>行情参考（非因果）</strong>{rel}</div><details><summary>查看证据与来源</summary><ul class="source-evidence">{sources}</ul></details><button class="pill-btn event-pick" data-event-id="{esc(event["id"])}" data-event-title="{esc(event["title"])}" data-event-summary="{esc(event["summary"])}" data-event-checks="{esc(angle.get("checks",""))}">加入编辑台</button></article>')
    from src.market_views import render_market_views
    additional=render_market_views(research)
    status="".join(f'<li>{esc(k)}：{esc(v)}</li>' for k,v in health.items())
    return {**additional,"discovery": '<p><a href="https://quote.eastmoney.com/center/" target="_blank" rel="noopener noreferrer">东方财富行情中心</a> · 榜单快照 · 每榜请求前50项，再按成交额≥500万当地货币筛选，最多展示10项；不代表全市场精确排序。含股票、ETF等，时间以源站为准。缓存榜单不参与本次选题评分；如接口失败，请结合<a href="./">首页最新关注池行情</a>核对。</p><div class="research-grid">'+ "".join(rank_cards)+'</div>',
            "events":'<p>按标题近似度、标的、主题、时间及数字一致性保守归并；不是语义模型。评分：重点3、关联2、时间可比异动最多2、原文1、多采集来源1；晚于行情的新闻不给异动分，多采集来源不等于独立核实。</p><div class="filter-bar"><label>查找选题<input id="event-search" placeholder="标题 / 标的代码 / 主题"></label><label>最低分<select id="event-min"><option value="0">全部</option><option value="4">4 分及以上</option><option value="6">6 分及以上</option><option value="8">8 分及以上</option></select></label><label>排序<select id="event-sort"><option value="score">优先级</option><option value="time">最新发布</option></select></label><button id="event-clear">清除筛选</button></div><p id="event-count" role="status"></p><div class="topic-stack" id="event-list">'+("".join(event_cards) or "<p>暂无候选事件。</p>")+'</div>',
            "calendar":'<p>Nasdaq 提供的接下来5个工作日日程（含当日）（美东），展示源站返回的全部项目，预计日期可能变化。<a href="https://www.nasdaq.com/market-activity/earnings" target="_blank" rel="noopener noreferrer">核对源站</a>。港股董事会日期公告可在「港股公告」核对，但未解析出未来财报日期。</p><div class="topic-stack">'+"".join(calendar_cards)+'</div>',
            "health":'<ul>'+status+'</ul><p>数据可能延迟；接口成功不代表每条事实已核实。仅用于研究与内容运营。</p>'}


def render_console(research, events, health, updated):
    views=render_research(research,events,health)
    tabs=[("discovery","市场异动榜"),("sectors","行业观察"),("disclosures","港股公告"),("events","事件与选题"),("calendar","财报日历"),("editor","内容编辑台"),("health","数据健康")]
    nav="".join(f'<button data-tab="{k}">{label}</button>' for k,label in tabs)
    editor="""<article class="topic-card"><h3>内容编辑台</h3><p>支持多个选题草稿。草稿仅保存在本浏览器，不上传、不自动发布。核对清单记录人工操作。</p><div class="filter-bar"><label>已保存草稿<select id="draft-select"></select></label><button id="draft-new">新建空白草稿</button></div><p id="draft-count" role="status"></p><label>标题<input id="title" maxlength="200"></label><label>正文<textarea id="body" rows="10"></textarea></label><label>来源与核验记录<textarea id="source" rows="5"></textarea></label><p><label><input type="checkbox" id="facts"> 已核对原文及事实</label></p><p><label><input type="checkbox" id="quotes"> 已核对行情日期及数值</label></p><p><label><input type="checkbox" id="language"> 已核对措辞及风险提示</label></p><button id="save">保存草稿</button> <button id="export">导出 Markdown</button> <button id="reset">删除当前草稿</button><p id="status" role="status"></p></article>"""
    views["editor"]=editor
    sections="".join(f'<section id="panel-{k}" {"hidden" if k!="discovery" else ""}><h2>{label}</h2>{views[k]}</section>' for k,label in tabs)
    css="""*{box-sizing:border-box}body{margin:0;background:#edf0f2;color:#1a2329;font:14px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}header{background:#2b353c;color:white;padding:18px 24px}header a{color:#b5dce0}header h1{font-size:23px;margin:6px 0}main{max-width:1320px;margin:auto;padding:20px}nav{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:18px}button{font:inherit;padding:7px 12px;border:1px solid #ccd3d6;border-radius:6px;background:white;cursor:pointer}button.symbol-find{font-size:11px;padding:2px 5px}button.active,button:hover{background:#287f84;color:white}a{color:#287f84}h2{font-size:20px}h3{font-size:16px;margin:0;color:#287f84}small,.q-sub{color:#738089;font-size:12px}.research-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr));gap:12px}.topic-stack{display:grid;gap:12px}.topic-card{background:white;border:1px solid #dce2e5;border-radius:10px;padding:16px;min-width:0}.topic-head{display:flex;justify-content:space-between;gap:8px}.table-scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:12px}th,td{padding:9px 7px;text-align:left;border-bottom:1px solid #edf0f2}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}input:not([type=checkbox]),textarea{display:block;width:100%;padding:10px;margin:6px 0 16px;border:1px solid #cbd3d6;border-radius:6px;font:inherit}details{margin:8px 0}p{overflow-wrap:anywhere}.filter-bar{display:flex;align-items:flex-end;gap:12px;flex-wrap:wrap;margin:12px 0}.filter-bar label{min-width:150px;flex:1}.filter-bar input,.filter-bar select{display:block;width:100%;margin:4px 0 0;border:1px solid #cbd3d6;border-radius:6px;padding:8px;font:inherit;background:white}.filter-bar button{white-space:nowrap}.market-evidence{background:#f4f7f8;padding:10px 12px;border-radius:6px;margin:10px 0}.market-evidence ul{margin:5px 0;padding-left:20px}.event-card[hidden],.disclosure-card[hidden],section[hidden]{display:none!important}.topic-head small{white-space:nowrap}.editorial-angle{border-left:3px solid #287f84;padding-left:10px}.sector-positive{color:#287f84}.sector-negative{color:#b3544d}.disclosure-card{overflow-wrap:anywhere}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid #287f84;outline-offset:2px}nav button{font-weight:500}@media(max-width:520px){main{padding:12px}.topic-card{padding:12px}.topic-head{flex-wrap:wrap}.filter-bar label{min-width:100%}}"""
    js = Path(__file__).with_name("console.js").read_text(encoding="utf-8")
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MarketBrief · 市场研究</title><style>'+css+'</style><header><a href="./">返回热点总览</a> · <a href="./history/">历史简报</a><h1>市场研究与内容编辑</h1><small style="color:#b5dce0">更新（北京时间）：'+esc(updated)+'</small></header><main><nav>'+nav+'</nav>'+sections+'</main><script>'+js+'</script></html>'

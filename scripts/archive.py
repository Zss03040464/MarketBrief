"""Archive dated briefs and structured snapshots; identify recurring event IDs."""
from pathlib import Path
import html
import json
import shutil
from collections import defaultdict

history = Path("docs/history")
history.mkdir(parents=True, exist_ok=True)
for pattern in ("market_brief_*.md", "summary_*.json"):
    for f in Path("output").glob(pattern):
        shutil.copyfile(f, history / f.name)

def esc(value):
    return html.escape(str(value), quote=True)

def archive_day(day, data):
    def source_link(url):
        if isinstance(url,str) and url.startswith("https://"):
            return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">原文</a>'
        return "无原文地址"
    def quote_table(rows):
        if not rows:
            return "<p>该版本未归档明细行情。</p>"
        result=[]
        for q in rows:
            if not q.get("ok"):
                result.append(f'<tr><td>{esc(q.get("name",""))}</td><td>{esc(q.get("symbol",""))}</td><td colspan="4">采集失败</td></tr>')
                continue
            result.append(f'<tr><td>{esc(q.get("name",""))}</td><td>{esc(q.get("symbol",""))}</td><td>{esc(q.get("last_price",""))} {esc(q.get("currency",""))}</td><td>{q["change_pct"]:+.2f}%</td><td>{esc(q.get("trade_date","未知"))}</td><td>{esc(q.get("session_label",""))}</td></tr>')
        return '<div class="scroll"><table><thead><tr><th>名称</th><th>代码</th><th>价格</th><th>涨跌</th><th>交易日</th><th>口径</th></tr></thead><tbody>'+''.join(result)+'</tbody></table></div>'
    cards=[]
    for e in data.get("events",[]):
        evidence="".join(f'<li>{esc(x.get("source",""))} · {esc(x.get("time",""))} · {esc(x.get("title",""))} · {source_link(x.get("url"))}</li>' for x in e.get("evidence",[]))
        quotes="".join(f'<li>{esc(q.get("symbol",""))} {q["change"]:+.2f}% · {esc(q.get("date",""))} · {esc(q.get("timing_label","先后未核验"))}</li>' for q in e.get("related",[]))
        cards.append(f'<article id="event-{esc(e.get("id",""))}"><h3>{esc(e.get("title",""))}</h3><p>{esc(e.get("topic",""))} · {esc(e.get("score",""))}/9</p><p>{esc(e.get("summary",""))}</p><details><summary>行情与来源</summary><ul>{quotes}{evidence}</ul></details></article>')
    health="".join(f'<li>{esc(k)}：{esc(v)}</li>' for k,v in data.get("health",{}).items())
    css="body{font:15px/1.65 system-ui;max-width:1060px;margin:30px auto;padding:0 16px;background:#edf0f2;color:#354149}a{color:#287f84}article{background:white;padding:14px;border:1px solid #dce2e5;border-radius:8px;margin:12px 0}h3{font-size:16px;margin:0}table{width:100%;border-collapse:collapse;background:white;font-size:13px}td,th{padding:8px;border-bottom:1px solid #dce2e5;text-align:left}.scroll{overflow-x:auto}details{margin:6px 0}li{overflow-wrap:anywhere}"
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>'+esc(day)+' MarketBrief 历史快照</title><style>'+css+'</style><a href="./">返回归档</a> · <a href="../">最新工作台</a><h1>'+esc(day)+' 历史快照</h1><p>采集时间（北京时间）：'+esc(data.get("generated_at",""))+'；此页仅展示历史快照，不是实时数据。</p><p><a href="market_brief_'+esc(day)+'.md">Markdown 简报</a> · <a href="summary_'+esc(day)+'.json">JSON 数据</a></p><h2>基准与关注池</h2>'+quote_table(data.get("benchmarks",[])+data.get("quotes",[]))+'<h2>事件与证据</h2>'+("".join(cards) or "<p>暂无归档事件。</p>")+'<h2>采集状态</h2><ul>'+health+'</ul></html>'

links=[]
seen=defaultdict(list)
for f in sorted(history.glob("market_brief_*.md"), reverse=True):
    day=f.stem.removeprefix("market_brief_")
    snapshot=history / f"summary_{day}.json"
    extra=""
    if snapshot.is_file():
        try:
            data=json.loads(snapshot.read_text(encoding="utf-8"))
            events=data.get("events",[])
            (history / f"day_{day}.html").write_text(archive_day(day,data),encoding="utf-8")
            extra=f' · <a href="day_{esc(day)}.html">查看历史页面</a> · <a href="{esc(snapshot.name)}">结构化快照</a> · {len(events)} 条事件'
            for event in events:
                if event.get("id") and event.get("title"):
                    seen[event["id"]].append((day,event["title"]))
        except (OSError,ValueError,TypeError):
            extra=" · 快照读取失败"
    links.append(f'<li><a href="{esc(f.name)}">{esc(day)} 简报</a>{extra}</li>')
repeated=[]
for entries in sorted(seen.values(),key=lambda a:len({x[0] for x in a}),reverse=True):
    days=sorted({day for day,_ in entries},reverse=True)
    if len(days)<2:
        continue
    date_links="、".join(f'<a href="day_{esc(day)}.html">{esc(day)}</a>' for day in days[:10])
    repeated.append(f'<li>{esc(entries[0][1])} · {len(days)} 日 · {date_links}</li>')
    if len(repeated)>=30: break
page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>MarketBrief 历史简报</title><style>body{font:15px/1.7 system-ui;max-width:880px;margin:36px auto;padding:0 20px;color:#354149}li{margin:12px 0}a{color:#287f84}</style><h1>历史简报与事件追踪</h1><p>同日保留最近一次快照；重复事件按规范化标题 ID 识别，不代表完整事件时间线。</p><a href="../">返回工作台</a> · <a href="../research.html">市场研究</a><h2>简报归档</h2><ul>'+''.join(links)+'</ul><h2>跨日重复事件</h2><ul>'+(''.join(repeated) or '<li>暂无跨日重复记录；需要积累多个日期的快照。</li>')+'</ul></html>'
(history / "index.html").write_text(page, encoding="utf-8")

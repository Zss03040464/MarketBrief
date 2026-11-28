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
            extra=f' · <a href="{esc(snapshot.name)}">结构化快照</a> · {len(events)} 条事件'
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
    date_links="、".join(f'<a href="summary_{esc(day)}.json">{esc(day)}</a>' for day in days[:10])
    repeated.append(f'<li>{esc(entries[0][1])} · {len(days)} 日 · {date_links}</li>')
    if len(repeated)>=30: break
page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>MarketBrief 历史简报</title><style>body{font:15px/1.7 system-ui;max-width:880px;margin:36px auto;padding:0 20px;color:#354149}li{margin:12px 0}a{color:#287f84}</style><h1>历史简报与事件追踪</h1><p>同日保留最近一次快照；重复事件按规范化标题 ID 识别，不代表完整事件时间线。</p><a href="../">返回工作台</a> · <a href="../research.html">市场研究</a><h2>简报归档</h2><ul>'+''.join(links)+'</ul><h2>跨日重复事件</h2><ul>'+(''.join(repeated) or '<li>暂无跨日重复记录；需要积累多个日期的快照。</li>')+'</ul></html>'
(history / "index.html").write_text(page, encoding="utf-8")

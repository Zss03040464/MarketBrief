"""HTML views for sector context and official announcement metadata."""
import html
from collections import Counter

def esc(x): return html.escape(str(x),quote=True)

def pct(x,pp=False):
    if x is None:return "—"
    unit=" pp" if pp else "%"
    cls="sector-positive" if x>=0 else "sector-negative"
    return f'<span class="{cls}">{x:+.2f}{unit}</span>'

def render_market_views(research):
    sectors=research.get("sectors",{})
    us=[]
    for r in sectors.get("us",[]):
        us.append(f'<tr><td>{esc(r["name"])}<div class="q-sub">{esc(r["symbol"])}</div></td><td>{pct(r["change"])}</td><td>{pct(r["relative"],True)}</td><td>{esc(r["date"] or "缺失")}<div class="q-sub">{esc(r["session"])}</div></td><td>{esc(r["volume_ratio"] if r["volume_ratio"] is not None else "—")}</td></tr>')
    hk=[]
    for r in sectors.get("hk",[]):
        names="、".join(f'{x["name"]} {x["change"]:+.2f}%' for x in r["members"])
        hk.append(f'<tr><td>{esc(r["name"])}<div class="q-sub">{esc(names or "无有效样本")}</div></td><td>{r["valid"]}/{r["expected"]}</td><td>{pct(r["change"])}</td><td>{pct(r["relative"],True)}</td><td>{r["up"]} / {r["down"]}</td><td>{esc(r["date"] or "缺失")}<div class="q-sub">{esc(r["session"])}</div></td></tr>')
    sector_view='<p>美股以11只标普行业ETF作为观察代理，对照SPY；港股为固定关注池分组等权样本，对照盈富基金。相对表现仅在相同交易日及日线口径下计算，不是净资金流入或全行业指数表现。</p><article class="topic-card"><h3>美股 · 行业ETF</h3><div class="table-scroll"><table><thead><tr><th>行业</th><th>日涨跌</th><th>相对SPY</th><th>交易日</th><th>10日量比</th></tr></thead><tbody>'+''.join(us)+'</tbody></table></div></article><article class="topic-card"><h3>港股 · 关注池样本</h3><p>成员很少的分组只能反映个股样本，不能外推全行业。</p><div class="table-scroll"><table><thead><tr><th>分组与成员</th><th>有效/计划</th><th>等权涨跌</th><th>相对盈富</th><th>涨/跌家数</th><th>交易日</th></tr></thead><tbody>'+''.join(hk)+'</tbody></table></div></article>'
    d=research.get("disclosures",{})
    rows=d.get("rows",[])
    categories=Counter(r["kind"] for r in rows)
    opts=''.join(f'<option value="{esc(k)}">{esc(k)}（{v}）</option>' for k,v in sorted(categories.items()))
    status=(f'接口返回 {d.get("returned",0)} 条，日期范围内源站总计 {d.get("total","未知")} 条；近48小时有效样本 {len(rows)} 条。' if d.get("ok") else '官方接口获取失败，不代表没有公告。')
    if d.get("limited"):status+=" 单次返回上限导致样本不完整。"
    cards=[]
    for r in rows:
        url=r.get("url","")
        source=f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">打开官方公告（{esc(r["file_type"] or "文件")}）</a>' if url.startswith("https://") else "原文地址缺失"
        cards.append(f'<article class="topic-card disclosure-card" data-kind="{esc(r["kind"])}" data-watch="{1 if r["watch"] else 0}" data-search="{esc((r["company"]+" "+r["symbol"]+" "+r["title"]).lower())}"><div class="topic-head"><h3>{esc(r["company"])} · {esc(r["symbol"])}</h3><small>{esc(r["time"])} HKT</small></div><p>{esc(r["title"])}</p><p class="q-sub">{esc(r["kind"])} · {esc(r["category"])}{" · 关注池" if r["watch"] else ""}</p>{source} · <button class="symbol-find" data-symbol="{esc(r["symbol"])}">相关选题</button></article>')
    view='<p><a href="https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=zh" target="_blank" rel="noopener noreferrer">港交所披露易</a> · '+esc(status)+' 仅索引元数据，未解析公告正文；董事会日期类公告并非实际财报日程。</p><div class="filter-bar"><label>搜索公司 / 代码 / 标题<input id="disclosure-search"></label><label>类别<select id="disclosure-kind"><option value="">全部类别</option>'+opts+'</select></label><label><input type="checkbox" id="disclosure-watch"> 仅关注池</label></div><p id="disclosure-count" role="status"></p><div class="topic-stack">'+''.join(cards)+'</div><button id="disclosure-more">加载更多</button>'
    return {"sectors":sector_view,"disclosures":view}

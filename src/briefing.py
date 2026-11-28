"""Cluster market hotspots, build daily Markdown brief, and render LogiLens-styled workbench UI."""

from __future__ import annotations

import html
import json
import os
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from src.feeds import FeedItem
from src.quotes import QuoteSnapshot


def cluster_hot_topics(
    quotes: list[QuoteSnapshot],
    feeds: list[FeedItem],
    max_topics: int = 4,
) -> list[dict[str, Any]]:
    """Group feeds by topic and attach matching notable quotes."""
    quote_map = {q.symbol: q for q in quotes if q.ok}
    grouped: dict[str, list[FeedItem]] = defaultdict(list)
    for f in feeds:
        grouped[f.topic].append(f)

    clusters: list[dict[str, Any]] = []
    for topic, items in grouped.items():
        if topic == "市场快讯" and len(grouped) > 2:
            continue
        sym_set: list[str] = []
        for it in items:
            for s in it.matched_symbols:
                if s not in sym_set:
                    sym_set.append(s)
        related_quotes = [
            {
                "symbol": s,
                "name": quote_map[s].name,
                "change_pct": quote_map[s].change_pct,
                "is_notable": quote_map[s].is_notable,
            }
            for s in sym_set
            if s in quote_map
        ]
        related_quotes.sort(key=lambda x: abs(x["change_pct"]), reverse=True)
        imp_count = sum(1 for it in items if it.importance >= 2)
        clusters.append(
            {
                "topic": topic,
                "count": len(items),
                "important_count": imp_count,
                "related_quotes": related_quotes[:4],
                "items": items[:5],
            }
        )

    clusters.sort(key=lambda c: (c["important_count"], c["count"]), reverse=True)
    return clusters[:max_topics]


def _call_llm_drafts(
    benchmarks: list[QuoteSnapshot],
    quotes: list[QuoteSnapshot],
    clusters: list[dict[str, Any]],
) -> dict[str, str] | None:
    """Optionally call OpenAI-compatible API when LLM_API_KEY is configured."""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        return None
    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")

    bench_str = "；".join(f"{b.name} {b.change_pct:+.2f}%" for b in benchmarks if b.ok)
    notable_str = "；".join(
        f"{q.name}({q.symbol}) {q.change_pct:+.2f}%"
        for q in sorted([x for x in quotes if x.ok], key=lambda k: abs(k.change_pct), reverse=True)[:5]
    )
    topic_str = "\n".join(
        f"- {c['topic']}（{c['count']}条）：" + " / ".join(it.title for it in c["items"][:2])
        for c in clusters
    )
    prompt = (
        "你是港美股内容运营助手。请根据以下真实盘面与新闻主题，输出 JSON，包含两个字段："
        "morning_copy（120字以内客观盘前早报摘要，无夸大承诺词）、"
        "event_copy（120字以内焦点事件快讯稿，客观呈现异动标的与新闻事实）。\n"
        f"大盘：{bench_str}\n波动居前：{notable_str}\n热点主线：\n{topic_str}"
    )
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            parsed = json.loads(data["choices"][0]["message"]["content"])
            if "morning_copy" in parsed and "event_copy" in parsed:
                return {
                    "morning_copy": str(parsed["morning_copy"]),
                    "event_copy": str(parsed["event_copy"]),
                }
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError):
        return None
    return None


def _build_rule_drafts(
    benchmarks: list[QuoteSnapshot],
    quotes: list[QuoteSnapshot],
    clusters: list[dict[str, Any]],
    feeds: list[FeedItem],
) -> dict[str, str]:
    valid_b = [b for b in benchmarks if b.ok]
    qqq = next((b for b in valid_b if b.symbol == "QQQ"), None)
    hstech = next((b for b in valid_b if b.symbol == "3033.HK"), None)

    valid_q = [q for q in quotes if q.ok]
    top_us = max([q for q in valid_q if q.market == "US"], key=lambda x: abs(x.change_pct), default=None)
    top_hk = max([q for q in valid_q if q.market == "HK"], key=lambda x: abs(x.change_pct), default=None)

    lead_topic = clusters[0] if clusters else None
    lead_news = lead_topic["items"][0].title if (lead_topic and lead_topic["items"]) else (feeds[0].title if feeds else "暂无快讯")

    parts = ["【港美股日线与资讯速览】"]
    if qqq and hstech:
        parts.append(f"指数方面，纳指100 ETF({qqq.change_pct:+.2f}%)、恒生科技 ETF({hstech.change_pct:+.2f}%)；")
    if top_us and top_hk:
        parts.append(f"关注池中，{top_us.name}({top_us.change_pct:+.2f}%) 与 {top_hk.name}({top_hk.change_pct:+.2f}%) 波动相对居前。")
    parts.append(f"本次采集资讯主要涉及「{lead_topic['topic'] if lead_topic else '市场动态'}」，代表性快讯：{lead_news}。")
    morning_copy = "".join(parts)

    cn_matched = next((f for f in feeds if f.source == "华尔街见闻" and f.matched_symbols), None)
    if cn_matched:
        sym = cn_matched.matched_symbols[0]
        q_obj = next((q for q in valid_q if q.symbol == sym), None)
        q_desc = f"{q_obj.name}({q_obj.symbol}) 最新变动 {q_obj.change_pct:+.2f}%，" if q_obj else ""
        event_copy = (
            f"【焦点事件整理】{q_desc}相关快讯（不代表涨跌原因）：{cn_matched.title}。"
            f"该事件归类为「{cn_matched.topic}」，建议结合盘面成交变化与后续公告持续跟踪（客观信息整理，不构成投资建议）。"
        )
    else:
        event_copy = f"【焦点事件整理】今日重点关注：{lead_news}。建议结合相关板块盘面反应做好内容跟进（客观信息整理，不构成投资建议）。"

    return {"morning_copy": morning_copy, "event_copy": event_copy}


def _svg_sparkline(values: list[float], positive: bool) -> str:
    if len(values) < 2:
        return '<span class="muted">-</span>'
    w, h = 84, 24
    mn, mx = min(values), max(values)
    span = (mx - mn) or 1.0
    pts = [
        f"{round(i / (len(values) - 1) * (w - 4) + 2, 1)},{round(h - 3 - ((v - mn) / span) * (h - 6), 1)}"
        for i, v in enumerate(values)
    ]
    stroke = "#3d806e" if positive else "#b3544d"
    return (
        f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="display:block;">'
        f'<polyline fill="none" stroke="{stroke}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" points="{" ".join(pts)}"/>'
        f"</svg>"
    )


def build_briefing_outputs(
    benchmarks: list[QuoteSnapshot],
    quotes: list[QuoteSnapshot],
    feeds: list[FeedItem],
    offline: bool = False,
    run_date: str | None = None,
    events: list[dict] | None = None,
) -> dict[str, Any]:
    date_str = run_date or datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    now_str = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
    clusters = cluster_hot_topics(quotes, feeds, max_topics=4)

    drafts = None if offline else _call_llm_drafts(benchmarks, quotes, clusters)
    mode = "llm" if drafts else "rule"
    if not drafts:
        drafts = _build_rule_drafts(benchmarks, quotes, clusters, feeds)

    md_lines = [
        f"# 港美股每日市场热点简报（{date_str}）",
        "",
        f"- 生成时间（北京时间）：{now_str} | 模式：{mode}",
        "",
        "## 一、大盘基准概览",
        "| 市场 | 代码 | 名称 | 最新价 | 日涨跌 | 近5日 | 数据日期 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for b in benchmarks:
        if b.ok:
            md_lines.append(f"| {b.market} | {b.symbol} | {b.name} | {b.last_price} {b.currency} | {b.change_pct:+.2f}% | {format(b.return_5d, '+.2f')+'%' if b.return_5d_valid else '—'} | {b.trade_date or '未核验'} |")

    md_lines.extend(["", "## 二、近48小时资讯主题"])
    for c in clusters:
        rel_str = "、".join(f"{r['name']}({r['change_pct']:+.2f}%)" for r in c["related_quotes"]) or "大盘/行业联动"
        md_lines.append(f"### {c['topic']}（{c['count']} 条快讯 · 关联：{rel_str}）")
        for it in c["items"][:4]:
            md_lines.append(f"- `{it.time_str}` [{it.source}/{it.channel_label}] {it.title}" + (f"（{it.link}）" if it.link else ""))

    md_lines.extend(
        [
            "",
            "## 三、重点关注标的盘面",
            "| 市场 | 标的 | 板块 | 最新价 | 日涨跌 | 近5日 | 量比(10D) | 数据日期 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for q in sorted([x for x in quotes if x.ok], key=lambda x: abs(x.change_pct), reverse=True):
        md_lines.append(
            f"| {q.market} | {q.name}({q.symbol}) | {q.sector} | {q.last_price} {q.currency} | "
            f"{q.change_pct:+.2f}% | {format(q.return_5d, '+.2f')+'%' if q.return_5d_valid else '—'} | " + (f"{q.vol_ratio:.2f}x" if q.volume_valid else "—") + f" | {q.trade_date or '未核验'} {q.session_label} |"
        )

    md_lines.extend(
        [
            "",
            "## 四、运营素材初稿（发布前请人工核对口径）",
            f"- **盘前参考摘要稿**：{drafts['morning_copy']}",
            f"- **焦点事件快讯稿**：{drafts['event_copy']}",
        ]
    )
    if events is not None:
        md_lines += ["", "## 五、运营选题（规则评分，非投资评级）"]
        for e in events[:10]:
            md_lines.append(f"- {e['score']}/9 · {e['title']}")
            for q in e["related"]:
                md_lines.append(f"  - 行情参考：{q['symbol']} {q['change']:+.2f}% · {q['date']} · {q.get('timing_label','时间待核验')}（不代表因果）")
            for evidence in e["evidence"]:
                md_lines.append(f"  - {evidence['source']} · {evidence['time']} · {evidence['url'] or '原文缺失'}")
    markdown_text = "\n".join(md_lines) + "\n"
    html_text = _render_logilens_workbench(date_str, now_str, benchmarks, quotes, feeds, clusters, drafts, markdown_text, events)
    return {
        "date": date_str,
        "mode": mode,
        "markdown": markdown_text,
        "summary_json": {
            "date": date_str,
            "generated_at": now_str,
            "mode": mode,
            "topics": [{"topic": c["topic"], "count": c["count"]} for c in clusters],
            "drafts": drafts,
        },
        "html": html_text,
    }


def _render_logilens_workbench(
    date_str: str,
    now_str: str,
    benchmarks: list[QuoteSnapshot],
    quotes: list[QuoteSnapshot],
    feeds: list[FeedItem],
    clusters: list[dict[str, Any]],
    drafts: dict[str, str],
    markdown_text: str,
    events: list[dict] | None = None,
) -> str:
    qqq = next((b for b in benchmarks if b.ok and b.symbol == "QQQ"), None)
    hstech = next((b for b in benchmarks if b.ok and b.symbol == "3033.HK"), None)
    notable_count = sum(1 for q in quotes if q.ok and q.is_notable)

    def _fmt_bench(b: QuoteSnapshot | None, label: str) -> str:
        if not b:
            return f'<div><span>{label}</span><strong>--</strong></div>'
        cls = "up" if b.change_pct >= 0 else "down"
        return (
            f'<div>'
            f'<span>{html.escape(b.name)} · {html.escape(b.symbol)}<br>{html.escape(b.trade_date or "日期未知")}</span>'
            f'<strong class="{cls}">{b.change_pct:+.2f}%</strong>'
            f'</div>'
        )

    def source_link(f):
        if f.link.startswith("https://"):
            return f'<a href="{html.escape(f.link, quote=True)}" target="_blank" rel="noopener noreferrer">查看原文</a>'
        return '<small>原文地址缺失</small>'

    valid_count = sum(q.ok for q in benchmarks + quotes)
    total_count = len(benchmarks) + len(quotes)
    source_status = f"行情 {valid_count}/{total_count} · 资讯 {len(feeds)} 条"
    source_note = "采集结果（非实时）" if valid_count == total_count and feeds else "部分数据缺失，请核验"
    candidates = []
    for f in feeds:
        related = [q for q in quotes if q.ok and q.symbol in f.matched_symbols]
        movement = max((abs(q.change_pct) for q in related), default=0)
        score = (3 if f.importance >= 2 else 0) + (2 if related else 0) + (2 if movement >= 3 else 0) + (1 if f.link else 0)
        if score >= 3:
            candidates.append((score, f, related))
    candidates.sort(key=lambda x: (x[0], x[1].ts), reverse=True)
    event_cards = []
    for score, f, related in candidates[:5]:
        market = "；".join(f"{q.name} {q.change_pct:+.2f}%（{q.trade_date or '日期未知'}）" for q in related) or "关注池内暂无关联行情"
        event_cards.append(
            f'<article class="topic-card"><div class="topic-head"><h3>{html.escape(f.title)}</h3><small>选题优先级 {score}/8</small></div>'
            f'<p>事件信息：{html.escape(f.summary[:300])}</p><p>行情参考：{html.escape(market)}；仅按提及关联，不推断因果。</p>'
            f'<p>核验：{html.escape(f.source)} · {html.escape(f.time_str)} 北京时间 · {source_link(f)}</p>'
            '<small>建议：先核实原文与交易日期，再决定是否制作快讯或解读。</small></article>'
        )
    if events is not None:
        event_cards = []
        for e in events[:5]:
            rel = "；".join(f"{q['name']} {q['change']:+.2f}%（{q['date']} · {q['source']} · {q.get('timing_label','时间待核验')}）" for q in e["related"]) or "暂无匹配行情"
            ev = e["evidence"][0]
            event_cards.append(f'<article class="topic-card"><div class="topic-head"><h3>{html.escape(e["title"])}</h3><small>{e["score"]}/9 · {len(e["evidence"])} 条证据</small></div><p>{html.escape(e["summary"])}</p><p>关联行情（非因果）：{html.escape(rel)}</p><p>{html.escape(ev["source"])} · {html.escape(ev["time"])} 北京时间 · <a href="./research.html?event={html.escape(e["id"])}#events">查看选题与来源</a></p></article>')
    cluster_cards = []
    for c in clusters:
        chips = "".join(
            f'<button class="sym-pill" onclick="selectSymbol(\'{html.escape(r["symbol"])}\')">'
            f'{html.escape(r["name"])} <span class="{"up" if r["change_pct"] >= 0 else "down"}">{r["change_pct"]:+.2f}%</span></button>'
            for r in c["related_quotes"]
        )
        news_items = "".join(
            f'<li class="topic-news-li">'
            f'<span class="li-time">{html.escape(it.time_str)}</span>'
            f'<span class="li-ch">{html.escape(it.channel_label)}</span>'
            f'<span class="li-title">{html.escape(it.title)} · {source_link(it)}</span>'
            f'</li>'
            for it in c["items"][:4]
        )
        cluster_cards.append(
            f'<article class="topic-card">'
            f'<div class="topic-head">'
            f'<div><h3>{html.escape(c["topic"])}</h3><small>{c["count"]} 条聚合快讯 · {c["important_count"]} 条重点</small></div>'
            f'<div class="chip-row">{chips}</div>'
            f'</div>'
            f'<ul class="topic-news-ul">{news_items}</ul>'
            f'</article>'
        )

    quote_rows = []
    for q in sorted([x for x in quotes if x.ok], key=lambda x: abs(x.change_pct), reverse=True):
        cls = "up" if q.change_pct >= 0 else "down"
        flag = '<span class="notable-dot" title="波动超过3%"></span>' if q.is_notable else ""
        spark = _svg_sparkline(q.sparkline_15d, q.change_pct >= 0)
        quote_rows.append(
            f'<tr class="quote-row" data-market="{html.escape(q.market)}" data-symbol="{html.escape(q.symbol)}" onclick="selectSymbol(\'{html.escape(q.symbol)}\')">'
            f'<td><div class="q-name">{flag}{html.escape(q.name)}</div><div class="q-sub">{html.escape(q.symbol)} · {html.escape(q.sector)}</div></td>'
            f'<td class="num">{q.last_price}<div class="q-sub">{html.escape(q.currency)} · {html.escape(q.trade_date or "日期未知")}<br>{html.escape(q.session_label)}</div></td>'
            f'<td class="num {cls}"><strong>{q.change_pct:+.2f}%</strong><div class="q-sub">5日 {format(q.return_5d, "+.1f")+"%" if q.return_5d_valid else "—"}</div></td>'
            f'<td>{spark}<small>量比 {format(q.vol_ratio, ".2f") if q.volume_valid else "—"}</small></td>'
            f'</tr>'
        )

    feed_rows = []
    for f in feeds:
        syms_attr = ",".join(f.matched_symbols)
        imp_tag = '<span class="imp-tag">重点</span>' if f.importance >= 2 else ""
        sym_tags = "".join(f'<span class="feed-sym">{html.escape(s)}</span>' for s in f.matched_symbols)
        feed_rows.append(
            f'<div class="feed-row" data-ch="{html.escape(f.channel_label)}" data-imp="{"1" if f.importance >= 2 else "0"}" data-syms="{html.escape(syms_attr)}" data-text="{html.escape((f.title + " " + f.summary).lower())}">'
            f'<div class="feed-meta"><span class="li-time">{html.escape(f.time_str)}</span>'
            f'<span class="li-ch">{html.escape(f.source)} · {html.escape(f.channel_label)}</span>'
            f'<span class="topic-pill">{html.escape(f.topic)}</span>{imp_tag}{sym_tags}</div>'
            f'<div class="feed-title">{html.escape(f.title)}</div>'
            f'<div class="feed-body">{html.escape(f.summary)} · {source_link(f)}</div>'
            f'</div>'
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MarketBrief · 港美股市场热点工作台</title>
  <style>
    :root {{
      font-family: "Inter Variable", -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
      --ink: #1a2329;
      --graphite: #354149;
      --muted: #738089;
      --faint: #9ca6ac;
      --line: rgba(55, 68, 77, 0.12);
      --cyan: #287f84;
      --cyan-soft: #dcebec;
      --green: #3d806e;
      --red: #b3544d;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; min-height: 100vh; background: #edf0f2; color: var(--ink); -webkit-font-smoothing: antialiased; }}
    button, input {{ font: inherit; color: inherit; }}
    .app-shell {{ min-height: 100vh; display: grid; grid-template-columns: 192px minmax(0, 1fr); }}

    /* LogiLens-style dark slate sidebar */
    .sidebar {{
      position: sticky; top: 0; height: 100vh; padding: 20px 10px 16px;
      display: flex; flex-direction: column; color: rgba(255,255,255,.92);
      background: #2b353c; border-radius: 0 14px 14px 0;
      box-shadow: inset -1px 0 rgba(255,255,255,.16), 10px 0 32px rgba(37,48,56,.12);
    }}
    .brand {{ height: 54px; padding: 0 12px 16px; display: flex; align-items: center; gap: 10px; font-size: 17px; font-weight: 650; color: #fff; }}
    .brand-mark {{
      width: 30px; height: 30px; display: grid; place-items: center; border-radius: 8px;
      border: 1px solid rgba(255,255,255,.2); background: rgba(255,255,255,.09); font-size: 13px; color: #91ced0;
    }}
    .nav-list {{ display: grid; gap: 4px; padding-top: 16px; border-top: 1px solid rgba(255,255,255,.1); }}
    .nav-item {{
      position: relative; width: 100%; height: 42px; padding: 0 14px; display: flex; align-items: center; gap: 10px;
      color: rgba(255,255,255,.7); background: transparent; border: 0; border-radius: 8px; cursor: pointer; font-size: 13.5px; text-align: left;
    }}
    .nav-item:hover {{ color: #fff; background: rgba(255,255,255,.06); }}
    .nav-item.is-active {{ color: #fff; background: rgba(255,255,255,.11); box-shadow: inset 0 1px rgba(255,255,255,.12); }}
    .nav-item.is-active::before {{ content: ""; position: absolute; left: -10px; width: 2.5px; height: 22px; border-radius: 2px; background: #91ced0; }}
    .sidebar-footer {{ margin-top: auto; }}
    .source-status {{
      padding: 11px 12px; display: flex; align-items: center; gap: 10px;
      border: 1px solid rgba(255,255,255,.1); border-radius: 8px; background: rgba(255,255,255,.05);
    }}
    .source-status i {{ width: 7px; height: 7px; border-radius: 50%; background: #5eb7aa; box-shadow: 0 0 0 4px rgba(94,183,170,.14); flex-shrink: 0; }}
    .source-status strong {{ display: block; font-size: 12px; font-weight: 600; }}
    .source-status small {{ display: block; font-size: 10.5px; color: rgba(255,255,255,.55); margin-top: 2px; }}

    /* Main shell & topbar */
    .main-shell {{ min-width: 0; padding: 0 20px 20px; display: grid; grid-template-rows: 78px minmax(0, 1fr); }}
    .topbar {{ display: flex; justify-content: space-between; align-items: center; gap: 14px; }}
    .eyebrow {{ margin: 0 0 3px; color: var(--faint); font-size: 11px; font-weight: 600; }}
    .topbar h1 {{ margin: 0; font-size: 22px; font-weight: 670; letter-spacing: -0.2px; }}
    .topbar-actions {{
      height: 40px; padding: 0 12px; display: flex; align-items: center; gap: 12px; border-radius: 10px;
      border: 1px solid rgba(255,255,255,.8); background: rgba(249,250,251,.78);
      box-shadow: inset 0 1px rgba(255,255,255,.7), 0 8px 20px rgba(37,48,55,.06); font-size: 12px; color: var(--muted);
    }}
    .divider {{ width: 1px; height: 16px; background: var(--line); }}

    /* Frosted page stage */
    .page-stage {{
      border: 1px solid rgba(54,67,76,.12); border-radius: 12px; background: rgba(249,250,251,.88);
      box-shadow: 0 17px 42px rgba(49,61,69,.08); overflow: hidden; display: flex; flex-direction: column;
    }}
    .metric-strip {{
      display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
      border-bottom: 1px solid var(--line); background: rgba(255,255,255,.55);
    }}
    .metric-strip > div {{
      padding: 14px 18px; display: flex; align-items: flex-end; justify-content: space-between; gap: 10px;
      border-right: 1px solid var(--line);
    }}
    .metric-strip > div:last-child {{ border-right: 0; }}
    .metric-strip span {{ color: var(--muted); font-size: 11.5px; }}
    .metric-strip strong {{ font-size: 22px; font-weight: 650; font-variant-numeric: tabular-nums; }}
    .up {{ color: var(--green); }} .down {{ color: var(--red); }}

    .view-pane {{ display: none; padding: 18px; flex: 1; }}
    .view-pane.is-active {{ display: block; }}

    /* Overview 2-col layout */
    .overview-grid {{ display: grid; grid-template-columns: 1.35fr 1fr; gap: 18px; align-items: start; }}
    .section-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; gap: 8px; flex-wrap: wrap; }}
    .section-head h2 {{ margin: 0; font-size: 15px; font-weight: 650; color: var(--ink); }}
    .filter-group {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .pill-btn {{
      padding: 5px 11px; border-radius: 7px; border: 1px solid var(--line); background: #fff;
      font-size: 12px; color: var(--graphite); cursor: pointer;
    }}
    .pill-btn.active {{ background: #34454d; color: #fff; border-color: #34454d; }}

    .topic-stack {{ display: flex; flex-direction: column; gap: 12px; }}
    .topic-card {{
      background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px;
      box-shadow: 0 4px 14px rgba(37,48,55,.04);
    }}
    .topic-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }}
    .topic-head h3 {{ margin: 0; font-size: 14.5px; font-weight: 650; color: var(--cyan); }}
    .topic-head small {{ color: var(--muted); font-size: 11.5px; }}
    .chip-row {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .sym-pill {{
      padding: 3px 8px; border-radius: 6px; border: 1px solid var(--line); background: #f7f9fa;
      font-size: 11.5px; cursor: pointer;
    }}
    .sym-pill:hover {{ border-color: var(--cyan); }}
    .topic-news-ul {{ margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 7px; }}
    .topic-news-li {{ display: flex; align-items: baseline; gap: 7px; font-size: 12.8px; line-height: 1.5; color: var(--graphite); }}
    .li-time {{ color: var(--faint); font-size: 11px; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
    .li-ch {{ background: var(--cyan-soft); color: var(--cyan); font-size: 11px; padding: 1px 6px; border-radius: 4px; flex-shrink: 0; }}
    .li-title {{ flex: 1; }}

    .quote-card {{ background: #fff; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    th {{ text-align: left; padding: 9px 10px; color: var(--muted); font-weight: 600; font-size: 11.5px; border-bottom: 1px solid var(--line); background: #f7f9fa; }}
    th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    td {{ padding: 8px 10px; border-bottom: 1px solid var(--line); vertical-align: middle; }}
    tr.quote-row {{ cursor: pointer; }}
    tr.quote-row:hover, tr.quote-row.selected {{ background: #eef5f6; }}
    .q-name {{ font-weight: 600; display: flex; align-items: center; gap: 5px; }}
    .q-sub {{ font-size: 11px; color: var(--muted); margin-top: 1px; }}
    .notable-dot {{ width: 6px; height: 6px; border-radius: 50%; background: var(--cyan); display: inline-block; }}

    /* Brief & copy view */
    .brief-grid {{ display: grid; grid-template-columns: 1.25fr 1fr; gap: 18px; align-items: start; }}
    .doc-box {{ background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 16px 18px; }}
    .doc-pre {{ white-space: pre-wrap; font-family: inherit; font-size: 13px; line-height: 1.65; color: var(--graphite); margin: 0; }}
    .copy-card {{ background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }}
    .copy-card p {{ margin: 8px 0 0; font-size: 13px; line-height: 1.65; color: var(--graphite); }}

    /* Feed search view */
    .search-input {{
      width: 240px; padding: 6px 10px; border-radius: 7px; border: 1px solid var(--line); background: #fff; font-size: 12.5px;
    }}
    .feed-list {{ display: flex; flex-direction: column; gap: 10px; max-height: 640px; overflow-y: auto; }}
    .feed-row {{ background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 11px 14px; }}
    .feed-row.selected {{ border-color: var(--cyan); background: #f3f9f9; }}
    .feed-meta {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 5px; }}
    .topic-pill {{ background: #f1f5f9; color: var(--graphite); font-size: 11px; padding: 1px 6px; border-radius: 4px; }}
    .imp-tag {{ background: rgba(179,84,77,.12); color: var(--red); font-size: 11px; padding: 1px 6px; border-radius: 4px; font-weight: 600; }}
    .feed-sym {{ background: #e8f1f8; color: #2b5c8f; font-size: 11px; padding: 1px 6px; border-radius: 4px; font-weight: 600; }}
    .feed-title {{ font-size: 13.5px; font-weight: 600; margin-bottom: 3px; }}
    .feed-body {{ font-size: 12.2px; color: var(--muted); line-height: 1.55; }}

    @media (max-width: 1024px) {{
      .app-shell {{ grid-template-columns: 1fr; }}
      .sidebar {{ position: static; height: auto; border-radius: 0; }}
      .metric-strip, .overview-grid, .brief-grid {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark">MB</div>
        <span>MarketBrief</span>
      </div>
      <nav class="nav-list">
        <button class="nav-item is-active" onclick="switchView('overview', this)">热点总览</button>
        <button class="nav-item" onclick="switchView('brief', this)">简报与素材</button>
        <button class="nav-item" onclick="switchView('feeds', this)">快讯检索库</button>
        <a class="nav-item" style="text-decoration:none" href="./research.html">市场研究与内容编辑</a>
      </nav>
      <div style="padding:12px"><a href="./history/" style="color:#c5e4e6;font-size:13px">历史简报</a></div><div class="sidebar-footer">
        <div class="source-status">
          <i style="background:{("#5eb7aa" if valid_count == total_count and feeds else "#d9a451")}"></i>
          <span>
            <strong>{source_note}</strong>
            <small>{source_status}</small>
          </span>
        </div>
      </div>
    </aside>

    <main class="main-shell">
      <header class="topbar">
        <div>
          <div class="eyebrow">运营工作台 / 港美股热点</div>
          <h1 id="page-title">热点总览</h1>
        </div>
        <div class="topbar-actions">
          <span>日期：{html.escape(date_str)}</span>
          <span class="divider"></span>
          <span>更新（北京时间）：{html.escape(now_str)}</span>
        </div>
      </header>

      <section class="page-stage">
        <div class="metric-strip">
          {_fmt_bench(qqq, "纳指100 ETF")}
          {_fmt_bench(hstech, "恒生科技 ETF")}
          <div><span>近48小时聚合快讯</span><strong>{len(feeds)}</strong></div>
          <div><span>显著波动标的 (≥3%)</span><strong>{notable_count}</strong></div>
        </div>

        <div id="view-overview" class="view-pane is-active">
          <div class="section-head"><h2>运营选题候选</h2><small>规则评分：重点、关联、异动、原文及多来源；非投资评级</small></div>
          <div class="topic-stack" style="margin-bottom:18px;">{"".join(event_cards) or "暂未发现符合规则的选题"}</div>
          <p class="q-sub">行情来自 Yahoo Finance 日线，非实时或盘前盘后报价；港美股交易日可能不同。量比仅在日线确认收盘且有成交量时展示。资讯取最近48小时接口返回样本，非全量。</p>
          <div class="overview-grid">
            <div>
              <div class="section-head">
                <h2>近48小时资讯主题</h2>
                <button class="pill-btn" id="clear-sym-btn" style="display:none;" onclick="selectSymbol(null)">清除标的筛选</button>
              </div>
              <div class="topic-stack">{"".join(cluster_cards)}</div>
            </div>

            <div>
              <div class="section-head">
                <h2>关注池异动（非全市场 · 15日走势）</h2>
                <div class="filter-group" id="market-filters">
                  <button class="pill-btn active" onclick="filterMarket('ALL', this)">全部</button>
                  <button class="pill-btn" onclick="filterMarket('US', this)">美股</button>
                  <button class="pill-btn" onclick="filterMarket('HK', this)">港股</button>
                </div>
              </div>
              <div class="quote-card">
                <table>
                  <thead>
                    <tr>
                      <th>标的</th>
                      <th class="num">最新价</th>
                      <th class="num">日涨跌</th>
                      <th>15日走势</th>
                    </tr>
                  </thead>
                  <tbody>{"".join(quote_rows)}</tbody>
                </table>
              </div>
            </div>
          </div>
        </div>

        <div id="view-brief" class="view-pane">
          <div class="brief-grid">
            <div class="doc-box">
              <div class="section-head">
                <h2>港美股每日市场热点简报</h2>
                <button class="pill-btn" onclick="copyById('md-preview', this)">复制 Markdown</button>
              </div>
              <pre class="doc-pre" id="md-preview">{html.escape(markdown_text)}</pre>
            </div>
            <div>
              <div class="copy-card">
                <div class="section-head" style="margin-bottom:4px;">
                  <h2>盘前参考摘要稿</h2>
                  <button class="pill-btn" onclick="copyById('copy-morning', this)">复制</button>
                </div>
                <p id="copy-morning" contenteditable="true" role="textbox" aria-label="编辑早报">{html.escape(drafts["morning_copy"])}</p>
              </div>
              <div class="copy-card">
                <div class="section-head" style="margin-bottom:4px;">
                  <h2>焦点事件快讯稿</h2>
                  <button class="pill-btn" onclick="copyById('copy-event', this)">复制</button>
                </div>
                <p id="copy-event" contenteditable="true" role="textbox" aria-label="编辑快讯">{html.escape(drafts["event_copy"])}</p>
              </div>
              <div class="copy-card" style="background:#f7f9fa;">
                <small style="color:var(--muted); line-height:1.6; display:block;">
                  提示：可直接编辑两份初稿（刷新后不保留）。发布前需人工核对原文、交易日期和表达；不构成投资建议。<br><label><input type="checkbox"> 已核对行情日期</label><br><label><input type="checkbox"> 已核对原文及客观表述</label>
                </small>
              </div>
            </div>
          </div>
        </div>

        <div id="view-feeds" class="view-pane">
          <div class="section-head">
            <h2>近48小时快讯检索库</h2>
            <div class="filter-group" id="feed-filters">
              <input class="search-input" id="feed-search" type="text" placeholder="搜索标的、事件或关键词..." oninput="applyFeedFilter()" />
              <button class="pill-btn active" onclick="setFeedCh('ALL', this)">全部</button>
              <button class="pill-btn" onclick="setFeedCh('美股', this)">美股</button>
              <button class="pill-btn" onclick="setFeedCh('港股', this)">港股</button>
              <button class="pill-btn" onclick="setFeedCh('宏观', this)">宏观</button>
              <button class="pill-btn" onclick="setFeedCh('IMP', this)">重点</button><button class="pill-btn" onclick="selectSymbol(null)">清除标的</button><button class="pill-btn" onclick="setFeedCh('海外', this)">海外</button>
            </div>
          </div>
          <div class="feed-list" id="feed-list">{"".join(feed_rows)}</div>
        </div>
      </section>
    </main>
  </div>

  <script>
    let activeChannel = 'ALL';
    let activeSymbol = null;

    function switchView(id, btn) {{
      document.querySelectorAll('.nav-item').forEach(b => b.classList.remove('is-active'));
      btn.classList.add('is-active');
      document.querySelectorAll('.view-pane').forEach(v => v.classList.remove('is-active'));
      document.getElementById('view-' + id).classList.add('is-active');
      const titles = {{ overview: '热点总览', brief: '简报与素材', feeds: '快讯检索库' }};
      document.getElementById('page-title').innerText = titles[id] || '热点总览';
    }}

    function filterMarket(market, btn) {{
      document.querySelectorAll('#market-filters .pill-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      document.querySelectorAll('.quote-row').forEach(tr => {{
        tr.style.display = (market === 'ALL' || tr.dataset.market === market) ? '' : 'none';
      }});
    }}

    function selectSymbol(sym) {{
      activeSymbol = (sym && activeSymbol !== sym) ? sym : null;
      document.querySelectorAll('.quote-row').forEach(tr => {{
        tr.classList.toggle('selected', activeSymbol && tr.dataset.symbol === activeSymbol);
      }});
      document.getElementById('clear-sym-btn').style.display = activeSymbol ? 'inline-block' : 'none';
      if (activeSymbol) {{
        switchView('feeds', document.querySelectorAll('.nav-item')[2]);
      }}
      applyFeedFilter();
    }}

    function setFeedCh(ch, btn) {{
      activeChannel = ch;
      document.querySelectorAll('#feed-filters .pill-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      applyFeedFilter();
    }}

    function applyFeedFilter() {{
      const q = (document.getElementById('feed-search').value || '').trim().toLowerCase();
      document.querySelectorAll('.feed-row').forEach(row => {{
        const matchCh = activeChannel === 'ALL' || (activeChannel === 'IMP' ? row.dataset.imp === '1' : row.dataset.ch === activeChannel);
        const matchSym = !activeSymbol || (row.dataset.syms || '').split(',').includes(activeSymbol);
        const matchQ = !q || (row.dataset.text || '').includes(q);
        row.style.display = (matchCh && matchSym && matchQ) ? '' : 'none';
        row.classList.toggle('selected', Boolean(activeSymbol && matchSym));
      }});
    }}

    function copyById(id, btn) {{
      const txt = document.getElementById(id).innerText;
      navigator.clipboard.writeText(txt).then(() => {{
        const old = btn.innerText;
        btn.innerText = '已复制';
        setTimeout(() => btn.innerText = old, 1200);
      }});
    }}
  </script>
</body>
</html>
"""

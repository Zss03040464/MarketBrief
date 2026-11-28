"""CLI entrypoint for MarketBrief."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.disclosures import fetch_disclosures, disclosure_feeds
from src.sectors import sector_items, sector_context
from src.briefing import build_briefing_outputs
from src.feeds import fetch_all_feeds
from src.quotes import fetch_quotes
from src.research import fetch_research, event_groups, render_console, attach_discovery_symbols, merge_rank_cache


def main() -> int:
    parser = argparse.ArgumentParser(description="MarketBrief: HK/US hotspot aggregation & briefing workbench")
    parser.add_argument("--config", default="config.json", help="Path to config JSON")
    parser.add_argument("--out-dir", default="output", help="Output directory")
    parser.add_argument("--offline", action="store_true", help="Force rule-based briefing without LLM call")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    config_path = Path(args.config) if Path(args.config).is_absolute() else base_dir / args.config
    out_dir = Path(args.out_dir) if Path(args.out_dir).is_absolute() else base_dir / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    config = json.loads(config_path.read_text(encoding="utf-8"))
    alert_pct = float(config.get("alert_change_pct", 3.0))

    benchmarks = fetch_quotes(config["benchmarks"], alert_change_pct=alert_pct)
    quotes = fetch_quotes(config["watchlist"], alert_change_pct=alert_pct)
    health = {}
    feeds = fetch_all_feeds(config["watchlist"], config.get("topic_keywords", {}), health=health)
    research = fetch_research()
    sectors = fetch_quotes(sector_items(), alert_change_pct=alert_pct)
    research['sectors'] = sector_context(sectors, quotes, benchmarks)
    research['disclosures'] = fetch_disclosures(config['watchlist'])
    feeds.extend(disclosure_feeds(research['disclosures']))
    health['美股行业ETF'] = f'{sum(q.ok for q in sectors)}/{len(sectors)} 成功'
    d=research['disclosures']
    health['港交所披露易'] = f'成功 · {len(d["rows"])} 条有效样本' + (' · 样本不完整' if d['limited'] else '') if d['ok'] else '获取失败 · '+d.get('error','未知')
    cache_path = base_dir / "docs" / "data" / "rank_cache.json"
    try:
        previous = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    research["ranks"], cache = merge_rank_cache(research["ranks"], previous)
    (out_dir / "rank_cache.json").write_text(json.dumps(cache,ensure_ascii=False,indent=2),encoding="utf-8")
    attach_discovery_symbols(feeds, research)
    events = event_groups(feeds, quotes, research)

    outputs = build_briefing_outputs(benchmarks, quotes, feeds, offline=args.offline, events=events)
    date_str = outputs["date"]
    health["Yahoo Finance 行情"] = f"{sum(q.ok for q in benchmarks+quotes)}/{len(benchmarks+quotes)} 成功"
    if any(not q.ok for q in benchmarks+quotes):
        health["行情缺失标的"] = "、".join(q.symbol for q in benchmarks+quotes if not q.ok)
    for rank in research["ranks"]:
        health[f"东方财富/{rank['market']}/{rank['rank']}"] = ("成功 · " + rank.get("endpoint","源站") + " · " + str(rank.get("fetched_at","")) if rank["ok"] else "获取失败 · 使用上次成功快照" if rank.get("cached") else "获取失败")
    for day in research["calendar"]:
        health[f"Nasdaq 财报/{day['date']}"] = "成功" if day["ok"] else "获取失败"
    outputs["summary_json"].update(events=events, research=research, health=health, benchmarks=[asdict(q) for q in benchmarks], quotes=[asdict(q) for q in quotes])
    (out_dir / "research.html").write_text(render_console(research, events, health, outputs["summary_json"]["generated_at"]),encoding="utf-8")

    md_path = out_dir / f"market_brief_{date_str}.md"
    json_path = out_dir / f"summary_{date_str}.json"
    html_path = out_dir / "index.html"

    md_path.write_text(outputs["markdown"], encoding="utf-8")
    json_path.write_text(json.dumps(outputs["summary_json"], ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(outputs["html"], encoding="utf-8")

    ok_q = sum(1 for q in quotes if q.ok)
    print(f"[MarketBrief] Benchmarks: {sum(1 for b in benchmarks if b.ok)}/{len(benchmarks)} | Watchlist: {ok_q}/{len(quotes)} | Feeds: {len(feeds)} | Mode: {outputs['mode']}")
    print(f"[MarketBrief] Ranking sources: {sum(x['ok'] for x in research['ranks'])}/6 | Calendar: {sum(x['ok'] for x in research['calendar'])}/{len(research['calendar'])} | Events: {len(events)}")
    print(f"[MarketBrief] Sector ETFs: {sum(q.ok for q in sectors)}/{len(sectors)} | HKEX: {d['ok']} | Disclosure rows: {len(d['rows'])}")
    print(f"[MarketBrief] Saved:\n  - {md_path}\n  - {json_path}\n  - {html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

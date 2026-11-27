"""CLI entrypoint for MarketBrief."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.briefing import build_briefing_outputs
from src.feeds import fetch_all_feeds
from src.quotes import fetch_quotes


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
    feeds = fetch_all_feeds(config["watchlist"], config.get("topic_keywords", {}))

    outputs = build_briefing_outputs(benchmarks, quotes, feeds, offline=args.offline)
    date_str = outputs["date"]

    md_path = out_dir / f"market_brief_{date_str}.md"
    json_path = out_dir / f"summary_{date_str}.json"
    html_path = out_dir / "index.html"

    md_path.write_text(outputs["markdown"], encoding="utf-8")
    json_path.write_text(json.dumps(outputs["summary_json"], ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(outputs["html"], encoding="utf-8")

    ok_q = sum(1 for q in quotes if q.ok)
    print(f"[MarketBrief] Benchmarks: {sum(1 for b in benchmarks if b.ok)}/{len(benchmarks)} | Watchlist: {ok_q}/{len(quotes)} | Feeds: {len(feeds)} | Mode: {outputs['mode']}")
    print(f"[MarketBrief] Saved:\n  - {md_path}\n  - {json_path}\n  - {html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

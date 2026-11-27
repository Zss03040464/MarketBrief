"""Aggregate Chinese live financial news (WallstreetCN) and overseas RSS headlines."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
BJ_TZ = timezone(timedelta(hours=8))

WSCN_CHANNELS = [
    ("us-stock-channel", "美股"),
    ("hk-stock-channel", "港股"),
    ("global-channel", "宏观"),
]


@dataclass
class FeedItem:
    id: str
    source: str
    channel_label: str
    time_str: str
    ts: int
    importance: int
    title: str
    summary: str
    link: str
    matched_symbols: list[str]
    topic: str


def _clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", "", raw or "")
    return re.sub(r"\s+", " ", text).strip()


def extract_clean_title(title: str, content: str) -> str:
    clean_t = _clean_text(title)
    if clean_t:
        return clean_t
    clean_c = _clean_text(content)
    m = re.split(r"[。！？\n]", clean_c, maxsplit=1)
    first = m[0].strip() if m else clean_c
    if len(first) <= 70:
        return first
    sub = re.split(r"[，,；;]", first, maxsplit=1)
    if sub and 12 <= len(sub[0]) <= 70:
        return sub[0].strip()
    return first[:66].rstrip() + "…"


def classify_topic(text: str, topic_keywords: dict[str, list[str]]) -> str:
    lower = text.lower()
    for topic, words in topic_keywords.items():
        if any(w.lower() in lower for w in words):
            return topic
    return "市场快讯"


def match_tickers(text: str, watchlist: list[dict[str, Any]]) -> list[str]:
    lower = text.lower()
    matched: list[str] = []
    for item in watchlist:
        aliases = item.get("aliases") or [item["symbol"], item.get("name", "")]
        for alias in aliases:
            a = alias.strip()
            if not a:
                continue
            if a.isascii() and len(a) <= 5 and a.isalpha():
                if re.search(rf"\b{re.escape(a.lower())}\b", lower):
                    matched.append(item["symbol"])
                    break
            elif a.lower() in lower:
                matched.append(item["symbol"])
                break
    return matched


def deduplicate_feeds(items: list[FeedItem]) -> list[FeedItem]:
    seen: set[str] = set()
    out: list[FeedItem] = []
    for item in items:
        norm_title = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", item.title.lower())[:34]
        norm_body = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", item.summary.lower())[:34]
        key = norm_body or norm_title
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def fetch_all_feeds(
    watchlist: list[dict[str, Any]],
    topic_keywords: dict[str, list[str]],
    timeout: int = 10,
) -> list[FeedItem]:
    """Fetch Chinese live news from WallstreetCN + overseas headlines from Yahoo RSS."""
    collected: list[FeedItem] = []

    # 1. WallstreetCN 3 channels (primary Chinese financial feed)
    for ch_id, ch_label in WSCN_CHANNELS:
        limit = 20 if ch_id == "global-channel" else 25
        url = f"https://api-one-wscn.awtmt.com/apiv1/content/lives?channel={ch_id}&limit={limit}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for raw in ((data.get("data") or {}).get("items")) or []:
                body = _clean_text(raw.get("content_text") or raw.get("content") or "")
                if not body:
                    continue
                title = extract_clean_title(raw.get("title") or "", body)
                ts = int(raw.get("display_time") or 0)
                time_str = datetime.fromtimestamp(ts, tz=BJ_TZ).strftime("%m-%d %H:%M") if ts else "--:--"
                imp = int(raw.get("score") or 1)
                full_text = f"{title} {body}"
                collected.append(
                    FeedItem(
                        id=f"wscn-{raw.get('id', ts)}",
                        source="华尔街见闻",
                        channel_label=ch_label,
                        time_str=time_str,
                        ts=ts,
                        importance=imp,
                        title=title,
                        summary=body,
                        link="",
                        matched_symbols=match_tickers(full_text, watchlist),
                        topic=classify_topic(full_text, topic_keywords),
                    )
                )
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError):
            continue

    # 2. Yahoo Finance RSS (supplemental overseas headlines)
    top_symbols = [t["symbol"] for t in watchlist[:8]]
    rss_url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(','.join(top_symbols), safe=',')}&region=US&lang=en-US"
    try:
        req = urllib.request.Request(rss_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            root = ET.fromstring(resp.read())
        for idx, entry in enumerate(root.findall("./channel/item")[:10]):
            title = _clean_text(entry.findtext("title") or "")
            summary = _clean_text(entry.findtext("description") or "")
            link = (entry.findtext("link") or "").strip()
            if not title:
                continue
            full_text = f"{title} {summary}"
            collected.append(
                FeedItem(
                    id=f"yf-{idx}",
                    source="Yahoo Finance",
                    channel_label="海外",
                    time_str="海外",
                    ts=0,
                    importance=1,
                    title=title,
                    summary=summary[:240] if summary else title,
                    link=link,
                    matched_symbols=match_tickers(full_text, watchlist),
                    topic=classify_topic(full_text, topic_keywords),
                )
            )
    except (urllib.error.URLError, TimeoutError, ET.ParseError):
        pass

    deduped = deduplicate_feeds(collected)
    return sorted(
        deduped,
        key=lambda x: (x.source == "华尔街见闻", len(x.matched_symbols) > 0, x.importance >= 2, x.ts),
        reverse=True,
    )

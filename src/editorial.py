"""Explainable editorial scoring and market/news time comparisons.

A price move is context, never proof that a headline caused it.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo
import re

MARKET_TZ = {"US": "America/New_York", "HK": "Asia/Hong_Kong"}

def timing_relation(news_ts, market, trade_date, observed_ts=None):
    """Compare the latest headline with a quote snapshot in exchange local time."""
    if not news_ts or market not in MARKET_TZ or not trade_date:
        return "unknown", "交易日或资讯时间未知"
    try:
        published = datetime.fromtimestamp(news_ts, ZoneInfo(MARKET_TZ[market]))
        traded = date.fromisoformat(trade_date)
        if published.date() > traded:
            return "after", "资讯发布在行情交易日之后"
        if published.date() < traded:
            return "before_day", "资讯早于行情交易日，待核对反应"
        if observed_ts:
            if news_ts > observed_ts:
                return "after", "同日资讯晚于行情快照"
            return "same_day_before", "同日资讯不晚于行情快照"
        return "same_day_unknown", "同一当地交易日，先后未确认"
    except (ValueError, TypeError, OverflowError, OSError):
        return "unknown", "交易时间无法核对"

def annotate_quote(row, news_ts):
    state, label = timing_relation(news_ts, row.get("market"), row.get("date"), row.get("observed_ts"))
    row = dict(row, timing=state, timing_label=label)
    if state == "same_day_before" and abs(row["change"]) >= 3:
        row["movement_points"] = 2
    elif state == "same_day_unknown" and abs(row["change"]) >= 3:
        row["movement_points"] = 1
    else:
        row["movement_points"] = 0
    return row

def score_event(items, related):
    """Return a transparent score breakdown instead of an opaque total."""
    breakdown = [
        ("源站重点标记", 3 if any(x.importance >= 2 for x in items) else 0, 3),
        ("存在关联行情", 2 if related else 0, 2),
        ("异动且时间可比", max((q["movement_points"] for q in related), default=0), 2),
        ("可用原文地址", 1 if any(x.link.startswith("https://") for x in items) else 0, 1),
        ("多采集来源", 1 if len({x.source for x in items}) > 1 else 0, 1),
    ]
    return sum(points for _, points, _ in breakdown), [
        {"label": label, "points": points, "max": maximum} for label, points, maximum in breakdown
    ]

def numeric_facts(text):
    # Keep signs and percent markers, not just digits.
    return re.findall(r"[+−-]?\d+(?:[.,]\d+)*%?", text.replace("％", "%"))

def direction_facts(text):
    lower = text.lower()
    groups = (("up", r"上涨|上升|增长|增加|上调|走高|飙升|\b(?:rise|rises|rose|gain|gains|increase|increases)\b"),
              ("down", r"下跌|下降|减少|下调|走低|暴跌|\b(?:fall|falls|fell|drop|drops|decline|declines)\b"),
              ("beat", r"超预期|高于预期|\bbeat(?:s)?\b"),
              ("miss", r"不及预期|低于预期|\bmiss(?:es)?\b"))
    return {key for key, pattern in groups if re.search(pattern, lower)}

def comparable_headlines(a, b):
    if numeric_facts(a) != numeric_facts(b):
        return False
    x, y = direction_facts(a), direction_facts(b)
    # Refuse to merge contradictory or missing direction clues in nonidentical headlines.
    return x == y

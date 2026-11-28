"""Fetch clean 1-month daily quotes and 15-day price trends."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


@dataclass
class QuoteSnapshot:
    symbol: str
    name: str
    market: str
    sector: str
    currency: str
    last_price: float
    change_pct: float
    return_5d: float
    vol_ratio: float
    sparkline_15d: list[float]
    is_notable: bool
    ok: bool = True
    error: str = ""
    trade_date: str = ""
    session_label: str = "未核验"
    volume_valid: bool = False
    observed_ts: int = 0
    return_5d_valid: bool = True


def _http_get(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_quotes(items: list[dict[str, Any]], alert_change_pct: float = 3.0, timeout: int = 12) -> list[QuoteSnapshot]:
    """Fetch 1-month daily prices & volumes from Yahoo Finance without heavy technical indicators."""
    def fetch_one(item):
        results = []
        symbol = item["symbol"]
        name = item.get("name", symbol)
        market = item.get("market", "US")
        sector = item.get("sector", "指数")
        encoded = urllib.parse.quote(symbol, safe="")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1d&range=1mo"
        try:
            raw = _http_get(url, timeout=timeout)
            payload = json.loads(raw.decode("utf-8"))
            chart_res = (payload.get("chart") or {}).get("result") or []
            if not chart_res:
                raise ValueError("empty chart result")
            node = chart_res[0]
            meta = node.get("meta") or {}
            currency = str(meta.get("currency") or ("HKD" if market == "HK" else "USD"))
            quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
            raw_close = quote.get("close") or []
            raw_vol = quote.get("volume") or []

            dates = node.get("timestamp") or []
            last_ts = 0
            closes: list[float] = []
            volumes: list[int] = []
            for i, c in enumerate(raw_close):
                if c is None or not math.isfinite(float(c)) or float(c) <= 0:
                    continue
                closes.append(float(c))
                last_ts = dates[i] if i < len(dates) else 0
                volumes.append(int(raw_vol[i]) if i < len(raw_vol) and raw_vol[i] is not None else 0)

            if len(closes) < 2:
                raise ValueError("insufficient trading days")

            last_price = closes[-1]
            prev_close = closes[-2]
            change_pct = (last_price - prev_close) / prev_close * 100.0 if prev_close else 0.0

            idx_5d = max(0, len(closes) - 6)
            base_5d = closes[idx_5d]
            return_5d = (last_price - base_5d) / base_5d * 100.0 if base_5d else 0.0

            prev_vols = [v for v in volumes[:-1][-10:] if v > 0]
            last_vol = volumes[-1]
            avg_vol = sum(prev_vols) / len(prev_vols) if prev_vols else 0.0
            tz = ZoneInfo("America/New_York" if market == "US" else "Asia/Hong_Kong")
            now = datetime.now(tz)
            trade_date = datetime.fromtimestamp(last_ts, tz).date() if last_ts else None
            end = ((meta.get("currentTradingPeriod") or {}).get("regular") or {}).get("end")
            regular = ((meta.get("currentTradingPeriod") or {}).get("regular") or {})
            regular_start = regular.get("start")
            same_session = bool(trade_date and regular_start and
                datetime.fromtimestamp(regular_start, tz).date() == trade_date)
            complete = bool(trade_date and (trade_date < now.date() or
                            (same_session and end and datetime.now(timezone.utc).timestamp() >= end)))
            observed_ts = int(meta.get("regularMarketTime") or 0)
            if not trade_date or not observed_ts or datetime.fromtimestamp(observed_ts, tz).date() != trade_date:
                observed_ts = 0
            volume_valid = bool(complete and len(prev_vols) == 10 and avg_vol > 0 and last_vol > 0)
            vol_ratio = last_vol / avg_vol if volume_valid else 0.0

            results.append(
                QuoteSnapshot(
                    symbol=symbol,
                    name=name,
                    market=market,
                    sector=sector,
                    currency=currency,
                    last_price=round(last_price, 2),
                    change_pct=round(change_pct, 2),
                    return_5d=round(return_5d, 2),
                    vol_ratio=round(vol_ratio, 2),
                    sparkline_15d=[round(x, 2) for x in closes[-15:]],
                    is_notable=abs(change_pct) >= alert_change_pct,
                    trade_date=str(trade_date) if trade_date else "",
                    session_label="日线收盘" if complete else "日线未确认收盘",
                    volume_valid=volume_valid,
                    observed_ts=observed_ts,
                    return_5d_valid=len(closes) >= 6,
                )
            )
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
            results.append(
                QuoteSnapshot(
                    symbol=symbol,
                    name=name,
                    market=market,
                    sector=sector,
                    currency="HKD" if market == "HK" else "USD",
                    last_price=0.0,
                    change_pct=0.0,
                    return_5d=0.0,
                    vol_ratio=1.0,
                    sparkline_15d=[],
                    is_notable=False,
                    ok=False,
                    error=str(exc),
                )
            )
        return results[0]
    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(fetch_one, items))

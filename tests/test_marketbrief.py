"""Unit tests for MarketBrief."""

import unittest

from src.briefing import build_briefing_outputs, cluster_hot_topics
from src.feeds import FeedItem, classify_topic, deduplicate_feeds, extract_clean_title, match_tickers
from src.quotes import QuoteSnapshot


class MarketBriefTests(unittest.TestCase):
    def test_clean_title_and_dedup(self) -> None:
        title = extract_clean_title("", "英伟达新一代芯片订单饱满。市场关注下周财报。")
        self.assertEqual(title, "英伟达新一代芯片订单饱满")

        items = [
            FeedItem("1", "华尔街见闻", "美股", "21:30", 100, 2, "英伟达发布新品", "英伟达发布新品，算力链活跃。", "", ["NVDA"], "AI算力与科技产品"),
            FeedItem("2", "华尔街见闻", "宏观", "21:31", 101, 1, "英伟达发布新品", "英伟达发布新品，算力链活跃。", "", ["NVDA"], "AI算力与科技产品"),
        ]
        self.assertEqual(len(deduplicate_feeds(items)), 1)

    def test_ticker_matching_and_topic(self) -> None:
        watchlist = [
            {"symbol": "NVDA", "name": "英伟达", "aliases": ["NVDA", "Nvidia", "英伟达"]},
            {"symbol": "3690.HK", "name": "美团-W", "aliases": ["3690.HK", "美团"]},
        ]
        self.assertEqual(match_tickers("英伟达盘前走高", watchlist), ["NVDA"])
        self.assertEqual(match_tickers("美团发布三季度业绩", watchlist), ["3690.HK"])
        self.assertEqual(classify_topic("美团发布三季度业绩超预期", {"财报与业绩": ["业绩", "超预期"]}), "财报与业绩")

    def test_cluster_and_output(self) -> None:
        benches = [
            QuoteSnapshot("QQQ", "纳指100 ETF", "US", "指数", "USD", 638.0, 0.69, -1.0, 1.0, [630.0, 638.0], False),
            QuoteSnapshot("3033.HK", "恒生科技 ETF", "HK", "指数", "HKD", 3.56, 6.26, 3.6, 1.4, [3.3, 3.56], True),
        ]
        quotes = [
            QuoteSnapshot("3690.HK", "美团-W", "HK", "本地生活", "HKD", 67.85, 8.21, -1.6, 1.3, [62.0, 67.85], True),
        ]
        feeds = [
            FeedItem("1", "华尔街见闻", "美股", "16:31", 100, 2, "美团三季度营收超预期", "美团第三季度营收1155.6亿元。", "", ["3690.HK"], "财报与业绩"),
        ]
        clusters = cluster_hot_topics(quotes, feeds)
        self.assertEqual(clusters[0]["topic"], "财报与业绩")

        out = build_briefing_outputs(benches, quotes, feeds, offline=True, run_date="2026-11-27")
        self.assertIn("美团三季度营收超预期", out["markdown"])
        self.assertIn("MarketBrief", out["html"])


if __name__ == "__main__":
    unittest.main()

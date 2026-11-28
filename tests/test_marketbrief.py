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

    def test_topic_word_boundary(self):
        self.assertEqual(classify_topic("A ship near Yemen reported an attack", {"AI": ["ai"]}), "市场快讯")
        self.assertEqual(classify_topic("AI芯片", {"AI": ["ai", "芯片"]}), "AI")
        self.assertEqual(classify_topic("发布财报营收", {"科技": ["发布"], "财报": ["财报", "营收"]}), "财报")

    def test_distinct_news_with_shared_prefix(self):
        items = [
            FeedItem("1","来源","美股","01:00",100,1,"第一条公告","相同背景" * 12 + "利润增长", "", [], "市场快讯"),
            FeedItem("2","来源","美股","01:01",101,1,"第二条公告","相同背景" * 12 + "利润下滑", "", [], "市场快讯"),
        ]
        self.assertEqual(len(deduplicate_feeds(items)), 2)

    def test_missing_data_status(self):
        q = QuoteSnapshot("X","X","US","测试","USD",0,0,0,0,[],False,ok=False)
        out = build_briefing_outputs([], [q], [], offline=True)
        self.assertIn("部分数据缺失", out["html"])
        self.assertIn("行情 0/1", out["html"])
        self.assertNotIn("资讯与行情已同步", out["html"])

    def test_evidence_and_date(self):
        q = QuoteSnapshot("NVDA","英伟达","US","芯片","USD",100,4,5,1.2,[98,100],True,trade_date="2026-11-27",session_label="日线收盘",volume_valid=True)
        f = FeedItem("1","来源","美股","11-28 01:00",100,2,"英伟达发布财报","财报摘要","https://example.com/news",["NVDA"],"财报")
        out = build_briefing_outputs([], [q], [f], offline=True)
        self.assertIn("https://example.com/news", out["html"])
        self.assertIn("2026-11-27", out["html"])
        self.assertIn("不推断因果", out["html"])
        self.assertIn("选题优先级 8/8", out["html"])


if __name__ == "__main__":
    unittest.main()

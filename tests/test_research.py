import unittest
from src.research import parse_movers, parse_calendar, event_groups, render_console, attach_discovery_symbols, merge_rank_cache, rank_index
from src.feeds import FeedItem
from src.editorial import timing_relation, annotate_quote, comparable_headlines
from datetime import datetime, timezone

class ResearchTests(unittest.TestCase):
    def test_movers_liquidity_and_timestamp(self):
        payload={"data":{"total":300,"diff":[{"f12":"00700","f14":"腾讯","f6":6000000,"f3":5,"f2":500,"f124":1795766936},{"f12":"00001","f14":"低成交","f6":10,"f3":50,"f2":1,"f124":1795766936}]}}
        result=parse_movers(payload,"HK","涨幅")
        self.assertEqual(len(result["rows"]),1)
        self.assertEqual(result["rows"][0]["symbol"],"0700.HK")
        self.assertIn("2026-",result["rows"][0]["date"])
    def test_malformed_rank(self):
        with self.assertRaises(ValueError): parse_movers({"data":None},"US","涨幅")
    def test_calendar_distinguishes_failure(self):
        with self.assertRaises(ValueError): parse_calendar({"data":None},"2026-11-30")
        result=parse_calendar({"data":{"rows":[]}},"2026-11-30")
        self.assertTrue(result["ok"])
        self.assertEqual(result["rows"],[])
    def test_event_groups_preserve_different_numbers(self):
        def item(id,source,title):
            return FeedItem(id,source,"美股","11-28 01:00",1795760000,2,title,title,"https://example.com/"+id,["NVDA"],"财报")
        a=item("a","来源甲","英伟达公布季度财报营收同比增长30%")
        b=item("b","来源乙","英伟达公布季度财报营收同比增长30%")
        c=item("c","来源乙","英伟达公布季度财报营收同比增长20%")
        result=event_groups([a,b,c],[])
        self.assertEqual(len(result),2)
        self.assertEqual(len(result[0]["evidence"]),2)
    def test_discovery_news_link(self):
        item=FeedItem("x","来源","美股","11-28 01:00",1795760000,2,"XYZ发布财报","测试","https://example.com/x",[],"财报")
        research={"ranks":[{"ok":True,"rank":"涨幅","rows":[{"symbol":"XYZ","name":"Example Corporation","market":"US","change":7.5,"date":"2026-11-27"}]}]}
        attach_discovery_symbols([item],research)
        self.assertEqual(item.matched_symbols,["XYZ"])
        event=event_groups([item],[],research)[0]
        self.assertEqual(event["related"][0]["source"],"东方财富榜单快照")
        self.assertEqual(event["score"],7)
        self.assertEqual(event["related"][0]["movement_points"],1)

    def test_market_timing_excludes_later_news(self):
        news=int(datetime(2026,11,28,10,tzinfo=timezone.utc).timestamp())
        row={"market":"US","date":"2026-11-27","change":8}
        out=annotate_quote(row,news)
        self.assertEqual(out["timing"],"after")
        self.assertEqual(out["movement_points"],0)
        close=int(datetime(2026,11,27,18,tzinfo=timezone.utc).timestamp())
        self.assertEqual(annotate_quote(dict(row,observed_ts=close),close-60)["movement_points"],2)
        self.assertEqual(annotate_quote(dict(row,observed_ts=close),close+60)["movement_points"],0)

    def test_headline_direction_conflicts(self):
        self.assertFalse(comparable_headlines("英伟达季度营收同比增长30%", "英伟达季度营收同比下降30%"))
        self.assertFalse(comparable_headlines("股价上涨+3%", "股价上涨-3%"))
        self.assertTrue(comparable_headlines("公司营收增长30%", "该公司营收增长30%"))

    def test_cache_is_not_fresh_evidence(self):
        old={"market":"US","rank":"涨幅","ok":True,"rows":[{"symbol":"XYZ"}],"fetched_at":"2026-11-27"}
        failed={"market":"US","rank":"涨幅","ok":False,"rows":[]}
        rows,cache=merge_rank_cache([failed],{"US/涨幅":old})
        self.assertTrue(rows[0]["cached"])
        self.assertFalse(rows[0]["ok"])
        self.assertEqual(rows[0]["rows"],old["rows"])
        self.assertEqual(rank_index({"ranks":rows}),{})
        self.assertTrue(cache["US/涨幅"]["ok"])

    def test_console_escape_and_controls(self):
        result=render_console({"ranks":[],"calendar":[]},[],{"source":"<unsafe>"},"2026-11-29")
        self.assertIn("&lt;unsafe&gt;",result)
        self.assertIn("localStorage",result)
        self.assertIn("导出 Markdown",result)
        self.assertIn('id="panel-discovery"',result)

if __name__=="__main__":
    unittest.main()

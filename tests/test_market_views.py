import json
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from src.disclosures import parse_disclosures, disclosure_feeds, category_of
from src.sectors import sector_context, relative
from src.quotes import QuoteSnapshot
from src.editorial import editorial_angle

class MarketViewsTests(unittest.TestCase):
    def test_disclosure_metadata_and_links(self):
        now=datetime(2026,11,29,0,0,tzinfo=ZoneInfo("Asia/Hong_Kong"))
        base={"STOCK_CODE":"00700","STOCK_NAME":"騰訊","TITLE":"中期業績","DATE_TIME":"28/11/2026 12:00","LONG_TEXT":"公告及通告 - [中期業績]","NEWS_ID":"100","FILE_LINK":"/listedco/listconews/sehk/test.pdf"}
        rows=[base,dict(base),dict(base,NEWS_ID="101",FILE_LINK="https://example.com/false.pdf"),dict(base,NEWS_ID="102",DATE_TIME="20/11/2026 12:00")]
        result=parse_disclosures({"result":json.dumps(rows),"recordCnt":10},now,[{"symbol":"0700.HK","market":"HK"}])
        self.assertTrue(result["limited"])
        self.assertEqual(len(result["rows"]),2)
        self.assertEqual(len(disclosure_feeds(result)),1)
        feed=disclosure_feeds(result)[0]
        self.assertEqual(feed.matched_symbols,["0700.HK"])
        self.assertIn("尚未解析正文",feed.summary)
        self.assertEqual(editorial_angle([feed])["format"],"公告解读")
    def test_malformed_disclosure(self):
        with self.assertRaises(ValueError):
            parse_disclosures({"result":None},datetime.now(ZoneInfo("Asia/Hong_Kong")),[])
    def test_board_notice_not_earnings(self):
        self.assertEqual(category_of("公告及通告 - [董事會召開日期]"),"董事会日期")
    def test_sector_comparability(self):
        def q(symbol,market,change,day,session="日线收盘"):
            return QuoteSnapshot(symbol,symbol,market,"行业","USD" if market=="US" else "HKD",100,change,0,1,[],False,trade_date=day,session_label=session)
        spy=q("SPY","US",1,"2026-11-27")
        etf=q("XLK","US",3,"2026-11-27")
        self.assertEqual(relative(etf,spy),2)
        self.assertIsNone(relative(q("XLK","US",3,"2026-11-26"),spy))
        self.assertIsNone(relative(q("XLK","US",3,"2026-11-27","日线未确认收盘"),spy))
        hsi=q("2800.HK","HK",2,"2026-11-27")
        rows=[q("0700.HK","HK",4,"2026-11-27"),q("9988.HK","HK",-1,"2026-11-27"),q("3690.HK","HK",90,"2026-11-26")]
        output=sector_context([etf],rows,[spy,hsi])
        hk=next(x for x in output["hk"] if x["name"]=="互联网与平台")
        self.assertEqual(hk["valid"],2)
        self.assertEqual(hk["change"],1.5)
        self.assertEqual(hk["relative"],-.5)
        self.assertEqual(hk["expected"],6)

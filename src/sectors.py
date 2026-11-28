"""Sector context: actual US sector ETFs and explicitly labeled HK watchlist samples."""
from collections import Counter
from statistics import mean

US_SECTORS = [
 ("XLK","科技"),("XLF","金融"),("XLE","能源"),("XLV","医疗保健"),("XLY","非必需消费"),
 ("XLP","必需消费"),("XLI","工业"),("XLB","原材料"),("XLU","公用事业"),("XLRE","房地产"),("XLC","通信服务")]
HK_GROUPS = {
 "互联网与平台":["0700.HK","9988.HK","3690.HK","9888.HK","1024.HK","9618.HK"],
 "硬件与制造":["1810.HK","1211.HK","0981.HK"],
 "金融":["1299.HK","1398.HK"],
 "能源":["0883.HK"],
 "医药":["1801.HK"]
}

def sector_items():
    return [dict(symbol=s,name=n+" ETF",market="US",sector=n) for s,n in US_SECTORS]

def relative(q, benchmark):
    if not benchmark or not benchmark.ok or not q.ok or not q.trade_date or q.trade_date != benchmark.trade_date:
        return None
    if q.session_label != benchmark.session_label or q.currency != benchmark.currency:
        return None
    return round(q.change_pct-benchmark.change_pct,2)

def sector_context(etfs, quotes, benchmarks):
    by_symbol={q.symbol:q for q in quotes+benchmarks}
    spy=by_symbol.get("SPY"); hsi=by_symbol.get("2800.HK")
    us=[]
    for q in etfs:
        us.append(dict(symbol=q.symbol,name=q.sector,ok=q.ok,date=q.trade_date,
                       change=q.change_pct if q.ok else None,relative=relative(q,spy),
                       session=q.session_label,volume_ratio=q.vol_ratio if q.ok and q.volume_valid else None))
    us.sort(key=lambda r:(r["ok"],r["change"] if r["change"] is not None else -1e9),reverse=True)
    hk=[]
    for label,symbols in HK_GROUPS.items():
        available=[by_symbol[s] for s in symbols if s in by_symbol and by_symbol[s].ok and by_symbol[s].trade_date]
        dates=Counter(q.trade_date for q in available)
        day=max(dates,key=lambda k:(dates[k],k)) if dates else ""
        same=[q for q in available if q.trade_date==day]
        # Do not average across different dates or session status.
        sessions=Counter(q.session_label for q in same)
        session=max(sessions,key=lambda k:sessions[k]) if sessions else ""
        sample=[q for q in same if q.session_label==session]
        comparable=[q for q in sample if relative(q,hsi) is not None]
        hk.append(dict(name=label,date=day,session=session,expected=len(symbols),valid=len(sample),
            change=round(mean(q.change_pct for q in sample),2) if sample else None,
            relative=round(mean(relative(q,hsi) for q in comparable),2) if comparable and len(comparable)==len(sample) else None,
            up=sum(q.change_pct>0 for q in sample),down=sum(q.change_pct<0 for q in sample),
            members=[dict(symbol=q.symbol,name=q.name,change=q.change_pct) for q in sample]))
    hk.sort(key=lambda r:(r["change"] is not None,r["change"] if r["change"] is not None else -1e9),reverse=True)
    return {"us":us,"hk":hk}

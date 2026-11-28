"""Keep daily Markdown briefs and build a static archive index."""
from pathlib import Path
import html
import shutil

history = Path("docs/history")
history.mkdir(parents=True, exist_ok=True)
for f in Path("output").glob("market_brief_*.md"):
    shutil.copyfile(f, history / f.name)
links = "".join(f'<li><a href="{html.escape(f.name)}">{html.escape(f.stem.removeprefix("market_brief_"))}</a></li>' for f in sorted(history.glob("market_brief_*.md"), reverse=True))
(history / "index.html").write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>MarketBrief 历史简报</title><style>body{font:16px system-ui;max-width:680px;margin:36px auto;padding:0 20px;color:#354149}li{margin:12px 0}a{color:#287f84}</style><h1>历史简报</h1><p>同日保留最近一次快照；简报为 Markdown。</p><a href="../">返回工作台</a><ul>'+links+'</ul></html>', encoding="utf-8")

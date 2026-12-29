import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import feedparser
import requests
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

try:
    from googlenewsdecoder import gnewsdecoder as _gnews_decode
except Exception:
    try:
        from googlenewsdecoder import new_decoderv1 as _gnews_decode
    except Exception:
        _gnews_decode = None

try:
    from googlenewsdecoder import gnews_decoder_async as _gnews_decode_async
except Exception:
    _gnews_decode_async = None

BLOCKED_DOMAINS = (
    "tomshardware.com",
    "jiweipreview.laoyaoba.com",
    "tech.tom.com",
    "mlq.ai",
    "fourweekmba.com",
    "shattered.io",
)

# 用户确认的重点公司与核心赛道关键词（用于候选取舍与优先级排序）
PRIORITY_KEYWORDS = (
    # 一、AI 芯片与大模型巨头
    "nvidia", "英伟达", "輝達", "amd", "broadcom", "博通", "intel", "英特尔", "英特爾",
    "qualcomm", "高通", "marvell", "迈威尔", "arm", "mediatek", "联发科", "聯發科",
    "google", "谷歌", "tpu", "microsoft", "微软", "微軟", "amazon", "亚马逊", "亞馬遜",
    "aws", "trainium", "meta", "openai", "anthropic", "claude", "xai", "grok", "tesla", "特斯拉",
    # 二、晶圆代工、封测与半导体设备
    "tsmc", "台积电", "台積電", "smic", "中芯国际", "中芯國際", "华虹", "華虹", "asml",
    # 三、存储芯片（HBM / DRAM / NAND）
    "sk hynix", "hynix", "海力士", "samsung", "三星", "micron", "美光",
    "kioxia", "铠侠", "鎧俠", "cxmt", "长鑫", "長鑫", "ymtc", "长江存储", "長江存儲",
    # 四、消费电子、端侧 AI 与港/A 股硬件龙头
    "apple", "苹果", "蘋果", "huawei", "华为", "華為", "lenovo", "联想", "聯想",
    "foxconn", "hon hai", "鸿海", "鴻海", "富士康",
    # 五、AI 服务器、光互联、PCB 与算力链
    "工业富联", "工業富聯", "supermicro", "超微电脑", "超微電腦", "dell", "戴尔", "戴爾",
    "中际旭创", "中際旭創", "coherent", "lumentum",
    # 六、核心赛道关键词
    "hbm", "dram", "nand", "存储", "記憶體", "cowos", "先进封装", "先進封裝",
    "cpo", "硅光", "矽光子", "光模块", "光模組", "光通讯", "光通訊", "800g", "1.6t",
    "asic", "定制芯片", "客製化晶片", "ai服务器", "ai伺服器", "液冷", "数据中心电力", "資料中心電力",
    "ai手机", "ai手機", "ai pc", "ai眼镜", "ai眼鏡", "人形机器人", "人形機器人", "具身智能",
    # 七、中美芯片政策、出口管制与经贸博弈（高优必追）
    "export control", "出口管制", "chip ban", "chip curb", "tariff", "tariffs", "关税", "關稅",
    "trade truce", "贸易休战", "貿易休戰", "entity list", "实体清单", "實體清單",
    "pentagon", "五角大楼", "1260h", "bessent", "贝森特", "貝森特", "bis ",
    "veto", "拒签", "否决", "sanction", "制裁", "smuggling", "走私", "us-china", "中美", "美中",
)


def is_blocked_url(url: str) -> bool:
    if not url:
        return False
    host = urlparse(url.strip()).netloc.lower().split(":")[0]
    if not host:
        low = url.lower()
        return any(d in low for d in BLOCKED_DOMAINS)
    return any(host == d or host.endswith("." + d) for d in BLOCKED_DOMAINS)


def clean_url(url: str) -> str:
    """Strip tracking query params (utm_*, fbclid, etc.) and fragments."""
    if not url:
        return url
    parsed = urlparse(url.strip())
    keep_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "guccounter", "oc"))
    ]
    return urlunparse(parsed._replace(query=urlencode(keep_qs), fragment=""))


def _accept_decoded(decoded: str | None) -> str | None:
    if not decoded:
        return None
    decoded = decoded.strip()
    if decoded.startswith("http") and "news.google.com" not in decoded:
        if is_blocked_url(decoded):
            return None
        return clean_url(decoded)
    return None


def resolve_real_url(url: str) -> str | None:
    """Resolve Google News redirect URLs to clean publisher URLs; return None if unresolved or blocked."""
    if not url:
        return None
    url = url.strip()
    if "news.google.com" not in url:
        return None if is_blocked_url(url) else clean_url(url)
    if _gnews_decode is None:
        return None
    try:
        res = _gnews_decode(url)
        if isinstance(res, dict) and (res.get("success") or res.get("status")) and res.get("decoded_url"):
            return _accept_decoded(res["decoded_url"])
    except Exception:
        pass
    return None


def resolve_urls_batch(urls: list[str], chunk_size: int = 25) -> list[str | None]:
    """Batch-resolve Google News URLs using gnews_decoder_async/gnewsdecoder list API."""
    results: list[str | None] = [None] * len(urls)
    gnews_indices: list[int] = []
    gnews_urls: list[str] = []

    for idx, raw_u in enumerate(urls):
        u = (raw_u or "").strip()
        if not u:
            continue
        if "news.google.com" not in u:
            results[idx] = None if is_blocked_url(u) else clean_url(u)
        else:
            gnews_indices.append(idx)
            gnews_urls.append(u)

    if not gnews_urls:
        return results

    for start in range(0, len(gnews_urls), chunk_size):
        chunk_idx = gnews_indices[start : start + chunk_size]
        chunk_urls = gnews_urls[start : start + chunk_size]
        decoded_list = None
        if _gnews_decode_async is not None:
            try:
                decoded_list = asyncio.run(_gnews_decode_async(chunk_urls, timeout=10.0))
            except Exception:
                decoded_list = None
        if decoded_list is None and _gnews_decode is not None:
            try:
                maybe_list = _gnews_decode(chunk_urls, timeout=10.0)
                if isinstance(maybe_list, list):
                    decoded_list = maybe_list
            except Exception:
                decoded_list = None

        if isinstance(decoded_list, list) and len(decoded_list) == len(chunk_urls):
            for idx, res in zip(chunk_idx, decoded_list):
                if isinstance(res, dict) and (res.get("success") or res.get("status")) and res.get("decoded_url"):
                    results[idx] = _accept_decoded(res["decoded_url"])
        else:
            for idx, u in zip(chunk_idx, chunk_urls):
                results[idx] = resolve_real_url(u)

    return results


def keyword_hit_count(item: dict) -> int:
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    return sum(1 for kw in PRIORITY_KEYWORDS if kw in text)


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
}

TIMEOUT = 15

# 13 家固定媒体配置（围绕重点公司与核心赛道增强覆盖，目标每家稳定输出 10 条）
OUTLETS = [
    {
        "id": "01",
        "name": "Reuters 路透社",
        "feeds": [
            "https://news.google.com/rss/search?q=site:reuters.com/technology+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:reuters.com+(Nvidia+OR+AMD+OR+Broadcom+OR+Intel+OR+Qualcomm+OR+TSMC+OR+ASML)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:reuters.com+(Apple+OR+Microsoft+OR+Google+OR+Amazon+OR+Meta+OR+OpenAI+OR+Anthropic+OR+Tesla)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:reuters.com+(China+OR+US-China)+(chip+OR+semiconductor+OR+%22export+control%22+OR+tariff+OR+%22trade+truce%22+OR+Bessent+OR+Trump+OR+BIS+OR+Pentagon)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "02",
        "name": "Bloomberg 彭博",
        "feeds": [
            "https://feeds.bloomberg.com/technology/news.rss",
            "https://news.google.com/rss/search?q=site:bloomberg.com/news/articles+(Nvidia+OR+TSMC+OR+Apple+OR+AMD+OR+Broadcom+OR+ASML+OR+HBM)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:bloomberg.com/news/articles+(OpenAI+OR+Anthropic+OR+Google+OR+Microsoft+OR+Amazon+OR+Meta+OR+xAI)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:bloomberg.com/news/articles+(China+OR+US-China)+(chip+OR+semiconductor+OR+%22export+control%22+OR+tariff+OR+%22trade+truce%22+OR+Bessent+OR+Trump+OR+BIS)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "03",
        "name": "Nikkei Asia 日经亚洲",
        "feeds": [
            "https://news.google.com/rss/search?q=site:asia.nikkei.com/business/technology+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:asia.nikkei.com+(TSMC+OR+Samsung+OR+Hynix+OR+Kioxia+OR+Huawei+OR+Foxconn+OR+SMIC+OR+Apple)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:asia.nikkei.com+(AI+OR+chip+OR+semiconductor+OR+Nvidia+OR+tech+OR+robot+OR+data+center)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:asia.nikkei.com+(China+OR+US-China)+(chip+OR+%22export+control%22+OR+tariff+OR+%22trade+truce%22+OR+Bessent+OR+Trump)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:asia.nikkei.com/business+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "04",
        "name": "Yahoo Finance 雅虎财经",
        "feeds": [
            "https://finance.yahoo.com/news/rssindex",
            "https://news.google.com/rss/search?q=site:finance.yahoo.com/news+(Nvidia+OR+AMD+OR+Broadcom+OR+TSMC+OR+Micron+OR+Supermicro+OR+Dell)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:finance.yahoo.com/news+(Apple+OR+Microsoft+OR+Google+OR+Meta+OR+Amazon+OR+Coherent+OR+Lumentum)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:finance.yahoo.com/news+(China+OR+US-China)+(chip+OR+semiconductor+OR+%22export+control%22+OR+tariff+OR+%22trade+truce%22+OR+Bessent+OR+Trump)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:finance.yahoo.com/news+(AI+OR+chip+OR+semiconductor+OR+cloud+OR+tech)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "05",
        "name": "Wccftech",
        "feeds": [
            "https://wccftech.com/feed/",
            "https://news.google.com/rss/search?q=site:wccftech.com+(Nvidia+OR+AMD+OR+Intel+OR+TSMC+OR+Apple+OR+Qualcomm+OR+Samsung+OR+HBM)+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:wccftech.com+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "06",
        "name": "Economic Times 印度经济时报",
        "feeds": [
            "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms",
            "https://news.google.com/rss/search?q=site:economictimes.indiatimes.com/tech+when:2d&hl=en-IN&gl=IN&ceid=IN:en",
            "https://news.google.com/rss/search?q=site:economictimes.indiatimes.com+(Nvidia+OR+Apple+OR+Foxconn+OR+Google+OR+Microsoft+OR+OpenAI+OR+semiconductor)+when:2d&hl=en-IN&gl=IN&ceid=IN:en",
            "https://news.google.com/rss/search?q=site:economictimes.indiatimes.com/tech/technology+when:2d&hl=en-IN&gl=IN&ceid=IN:en",
        ],
    },
    {
        "id": "07",
        "name": "爱集微",
        "feeds": [
            "https://news.google.com/rss/search?q=site:laoyaoba.com+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:laoyaoba.com+(台积电+OR+英伟达+OR+中芯国际+OR+华虹+OR+长鑫+OR+长江存储+OR+海力士+OR+美光)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:jw.ijiwei.com+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        ],
    },
    {
        "id": "08",
        "name": "IT之家",
        "feeds": [
            "https://www.ithome.com/rss/",
            "https://news.google.com/rss/search?q=site:ithome.com+(英伟达+OR+AMD+OR+苹果+OR+华为+OR+联想+OR+台积电+OR+高通+OR+联发科)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        ],
    },
    {
        "id": "09",
        "name": "新浪财经",
        "feeds": [
            "https://news.google.com/rss/search?q=site:finance.sina.com.cn+(英伟达+OR+台积电+OR+博通+OR+ASML+OR+海力士+OR+美光+OR+HBM+OR+存储)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:finance.sina.com.cn+(中芯国际+OR+华虹+OR+工业富联+OR+中际旭创+OR+华为+OR+苹果+OR+联想)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:finance.sina.com.cn+(光模块+OR+CPO+OR+液冷+OR+AI服务器+OR+人形机器人+OR+具身智能)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:finance.sina.com.cn+(中美+OR+美中+OR+美国)+(芯片+OR+出口管制+OR+关税+OR+贸易休战+OR+贝森特+OR+实体清单+OR+五角大楼)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        ],
    },
    {
        "id": "10",
        "name": "DIGITIMES",
        "feeds": [
            "https://www.digitimes.com/rss/daily.xml",
            "https://news.google.com/rss/search?q=site:digitimes.com.tw+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
            "https://news.google.com/rss/search?q=site:digitimes.com+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "11",
        "name": "TechNews 科技新报",
        "feeds": [
            "https://technews.tw/feed/",
            "https://news.google.com/rss/search?q=site:technews.tw+(台積電+OR+輝達+OR+鴻海+OR+聯發科+OR+三星+OR+海力士+OR+美光+OR+HBM)+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        ],
    },
    {
        "id": "12",
        "name": "经济日报（台湾）",
        "feeds": [
            "https://money.udn.com/rssfeed/news/1001/5591?ch=money",
            "https://news.google.com/rss/search?q=site:money.udn.com+(台積電+OR+鴻海+OR+聯發科+OR+輝達+OR+AI伺服器+OR+記憶體+OR+矽光子)+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        ],
    },
    {
        "id": "13",
        "name": "工商时报（台湾）",
        "feeds": [
            "https://www.ctee.com.tw/rss_web/livenews/tech",
            "https://www.ctee.com.tw/rss_web/livenews/industry",
            "https://news.google.com/rss/search?q=site:ctee.com.tw+(台積電+OR+鴻海+OR+聯發科+OR+輝達+OR+CoWoS+OR+光通訊+OR+記憶體)+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        ],
    },
]


def clean_html(text: str, max_len: int = 320) -> str:
    if not text:
        return ""
    soup = BeautifulSoup(text, "html.parser")
    cleaned = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return cleaned[:max_len]


def parse_dt(entry):
    for key in ("published", "updated", "created"):
        val = entry.get(key)
        if val:
            try:
                dt = date_parser.parse(val)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            try:
                return datetime(*st[:6], tzinfo=timezone.utc)
            except Exception:
                pass
    return None


def fetch_feed(url: str):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
        items = []
        for e in parsed.entries[:40]:
            link = e.get("link", "").strip()
            title = clean_html(e.get("title", ""), 180)
            if not link or not title:
                continue
            if is_blocked_url(link):
                continue
            dt = parse_dt(e)
            author = e.get("author", "") or (
                e.get("source", {}).get("title", "") if isinstance(e.get("source"), dict) else ""
            )
            summary = clean_html(e.get("summary", "") or e.get("description", ""), 320)
            items.append({
                "title": title,
                "url": link,
                "published_utc": dt.isoformat() if dt else "",
                "author": author.strip(),
                "summary": summary,
                "via_google_news": "news.google.com" in url,
            })
        return items, None
    except Exception as exc:
        return [], str(exc)


def main():
    now_utc = datetime.now(timezone.utc)
    la_tz = ZoneInfo("America/Los_Angeles")
    bj_tz = ZoneInfo("Asia/Shanghai")
    now_la = now_utc.astimezone(la_tz)
    now_bj = now_utc.astimezone(bj_tz)

    # 原排期：北京时间周一早上取 72 小时，其余工作日取 24 小时
    override_hours = os.getenv("LOOKBACK_HOURS", "").strip()
    if override_hours.isdigit():
        lookback_hours = int(override_hours)
    else:
        lookback_hours = 72 if now_bj.weekday() == 0 else 24

    when_days = 3 if lookback_hours >= 72 else 2
    cutoff_start_utc = now_utc - timedelta(hours=lookback_hours)
    cutoff_start_la = cutoff_start_utc.astimezone(la_tz)

    output = {
        "meta": {
            "issue_date_bj": now_bj.strftime("%Y%m%d"),
            "issue_date_la": now_la.strftime("%Y-%m-%d"),
            "timezone": "America/Los_Angeles",
            "window_start_la": cutoff_start_la.strftime("%Y-%m-%d %H:%M %Z"),
            "window_end_la": now_la.strftime("%Y-%m-%d %H:%M %Z"),
            "lookback_hours": lookback_hours,
            "generated_utc": now_utc.isoformat(),
        },
        "outlets": [],
    }

    for outlet in OUTLETS:
        seen_urls = set()
        candidates = []
        backfill_candidates = []
        errors = []
        backfill_cutoff = cutoff_start_utc - timedelta(hours=24)
        for feed_url in outlet["feeds"]:
            eff_url = feed_url.replace("when:2d", f"when:{when_days}d")
            items, err = fetch_feed(eff_url)
            if err:
                errors.append({"feed": eff_url, "error": err})
            for item in items:
                if item["url"] in seen_urls:
                    continue
                item["kw_hits"] = keyword_hit_count(item)
                seen_urls.add(item["url"])
                if item["published_utc"]:
                    pub_dt = datetime.fromisoformat(item["published_utc"])
                    if pub_dt < (cutoff_start_utc - timedelta(hours=2)):
                        if pub_dt >= backfill_cutoff:
                            backfill_candidates.append(item)
                        continue
                candidates.append(item)
            time.sleep(0.25)

        # 优先排布命中重点公司/赛道关键词的候选，其次按发布时间倒序
        sort_key = lambda x: (1 if x.get("kw_hits", 0) > 0 else 0, x.get("kw_hits", 0), x.get("published_utc", ""))
        candidates.sort(key=sort_key, reverse=True)
        # 若严格窗口内候选不足 18 条，用前 24 小时内的次新候选补齐至 18 条，确保大模型稳稳选满 10 条
        if len(candidates) < 18 and backfill_candidates:
            backfill_candidates.sort(key=sort_key, reverse=True)
            need = 18 - len(candidates)
            candidates.extend(backfill_candidates[:need])
        top_cands = candidates[:25]
        output["outlets"].append({
            "id": outlet["id"],
            "name": outlet["name"],
            "candidate_count": len(top_cands),
            "candidates": top_cands,
            "errors": errors,
        })

    # 统一将 Google News 跳转链解码为原媒体直链，丢弃无法解码或命中黑名单的条目
    all_items = []
    for o in output["outlets"]:
        all_items.extend(o["candidates"])

    if all_items:
        gnews_count = sum(1 for it in all_items if "news.google.com" in it.get("url", ""))
        print(f"[fetch_news] Resolving/cleaning {len(all_items)} URLs ({gnews_count} Google News links)...")
        resolved_urls = resolve_urls_batch([it["url"] for it in all_items], chunk_size=25)
        resolved_ok = 0
        for it, new_u in zip(all_items, resolved_urls):
            if new_u and "news.google.com" not in it.get("url", ""):
                it["url"] = new_u
            elif new_u:
                it["url"] = new_u
                resolved_ok += 1
            else:
                it["url"] = ""
        print(f"[fetch_news] Resolved {resolved_ok}/{gnews_count} Google News URLs.")

    # 清洗无效链接、按真实 URL 去重、并分配短编号 cid
    cid_idx = 1
    for o in output["outlets"]:
        filtered = []
        seen_real_urls = set()
        for it in o["candidates"]:
            u = it.get("url", "")
            if not u or "news.google.com" in u or is_blocked_url(u):
                continue
            if u in seen_real_urls:
                continue
            seen_real_urls.add(u)
            it["cid"] = f"C{cid_idx:03d}"
            cid_idx += 1
            filtered.append(it)
        o["candidates"] = filtered
        o["candidate_count"] = len(filtered)

    os.makedirs("data", exist_ok=True)
    with open("data/candidates.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    total = sum(o["candidate_count"] for o in output["outlets"])
    print(f"[fetch_news] Done. Window={lookback_hours}h, Total outlet candidates={total}")


if __name__ == "__main__":
    main()

import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlunparse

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

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
}

TIMEOUT = 15

# 13 家固定媒体配置（主 RSS / 公开入口 + 域名限定补搜 RSS）
OUTLETS = [
    {
        "id": "01",
        "name": "Reuters 路透社",
        "feeds": [
            "https://news.google.com/rss/search?q=site:reuters.com/technology+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:reuters.com+(semiconductor+OR+AI+OR+Nvidia+OR+TSMC+OR+Apple)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "02",
        "name": "Bloomberg 彭博",
        "feeds": [
            "https://feeds.bloomberg.com/technology/news.rss",
            "https://news.google.com/rss/search?q=site:bloomberg.com/news/articles+(AI+OR+chip+OR+tech+OR+Nvidia+OR+Apple)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "03",
        "name": "Nikkei Asia 日经亚洲",
        "feeds": [
            "https://asia.nikkei.com/rss/feed/nar",
            "https://news.google.com/rss/search?q=site:asia.nikkei.com/Business/Tech+when:2d&hl=en-US&gl=US&ceid=US:en",
            "https://news.google.com/rss/search?q=site:asia.nikkei.com+(chip+OR+semiconductor+OR+AI+OR+TSMC+OR+Samsung)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "04",
        "name": "Yahoo Finance 雅虎财经",
        "feeds": [
            "https://finance.yahoo.com/news/rssindex",
            "https://news.google.com/rss/search?q=site:finance.yahoo.com/news+(Nvidia+OR+AMD+OR+TSMC+OR+AI+OR+Apple+OR+Broadcom)+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "05",
        "name": "Wccftech",
        "feeds": [
            "https://wccftech.com/feed/",
            "https://news.google.com/rss/search?q=site:wccftech.com+when:2d&hl=en-US&gl=US&ceid=US:en",
        ],
    },
    {
        "id": "06",
        "name": "Economic Times 印度经济时报",
        "feeds": [
            "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms",
            "https://news.google.com/rss/search?q=site:economictimes.indiatimes.com/tech+when:2d&hl=en-IN&gl=IN&ceid=IN:en",
        ],
    },
    {
        "id": "07",
        "name": "爱集微",
        "feeds": [
            "https://news.google.com/rss/search?q=site:laoyaoba.com+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:jw.ijiwei.com+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        ],
    },
    {
        "id": "08",
        "name": "IT之家",
        "feeds": [
            "https://www.ithome.com/rss/",
            "https://news.google.com/rss/search?q=site:ithome.com+(芯片+OR+AI+OR+半导体+OR+苹果+OR+英伟达+OR+华为)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        ],
    },
    {
        "id": "09",
        "name": "新浪财经",
        "feeds": [
            "https://news.google.com/rss/search?q=site:finance.sina.com.cn+(芯片+OR+半导体+OR+算力+OR+光模块+OR+存储+OR+英伟达+OR+台积电)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "https://news.google.com/rss/search?q=site:finance.sina.com.cn+(小米+OR+中芯国际+OR+寒武纪+OR+中际旭创+OR+北方华创+OR+立讯精密)+when:2d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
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
            "https://news.google.com/rss/search?q=site:technews.tw+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        ],
    },
    {
        "id": "12",
        "name": "经济日报（台湾）",
        "feeds": [
            "https://money.udn.com/rssfeed/news/1001/5591?ch=money",
            "https://news.google.com/rss/search?q=site:money.udn.com+(半導體+OR+台積電+OR+鴻海+OR+聯發科+OR+AI伺服器+OR+記憶體)+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        ],
    },
    {
        "id": "13",
        "name": "工商时报（台湾）",
        "feeds": [
            "https://www.ctee.com.tw/rss_web/livenews/tech",
            "https://www.ctee.com.tw/rss_web/livenews/industry",
            "https://news.google.com/rss/search?q=site:ctee.com.tw+(半導體+OR+台積電+OR+AI+OR+光通訊+OR+記憶體)+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
        ],
    },
]

# 6大核心赛道与重点公司主动补搜（均衡覆盖，防止存储刷屏）
THEME_QUERIES = [
    "Anthropic OR Claude OR OpenAI OR xAI OR Grok Nvidia GPU B300 GB300 Blackwell",
    "Apple OR TSMC A14 OR A16 OR 2nm foundry chip",
    "Huawei Ascend OR 华为 HBM OR 昇腾 OR DeepSeek 算子 OR FlashMLA OR DeepGEMM",
    "HBM OR DRAM OR NAND Samsung SK Hynix Micron memory",
    "optical transceiver OR co-packaged optics OR 中际旭创 OR 新易盛 OR 天孚通信",
    "SMIC OR CXMT OR NAURA OR Cambricon OR Broadcom OR MediaTek ASIC",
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


def fetch_kouzhaoge(
    when_days: int = 2,
    lookback_hours: int = 24,
    now_utc: datetime | None = None,
) -> dict:
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    rss_url = os.getenv("KOUZHAOGE_RSS_URL", "").strip()
    # 工作日取 36h（覆盖前晚公众号推送），周一取 72h
    kzg_window_hours = 72 if lookback_hours >= 72 else max(lookback_hours, 36)
    kzg_cutoff_utc = now_utc - timedelta(hours=kzg_window_hours)

    # 最高优先级：微信公众号真实 RSS 源（如 WeWe-RSS / RSSHub）
    if rss_url:
        rss_result = {
            "source_type": "wechat_rss",
            "source_url": "KOUZHAOGE_RSS_URL",
            "status": "ok",
            "items": [],
            "error": "",
        }
        try:
            resp = requests.get(rss_url, headers=HEADERS, timeout=TIMEOUT)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
            seen_titles = set()
            for e in parsed.entries[:20]:
                title = clean_html(e.get("title", ""), 180)
                if not title or title in seen_titles:
                    continue
                pub_dt = parse_dt(e)
                if pub_dt and pub_dt < kzg_cutoff_utc:
                    continue
                raw_body = ""
                content_list = e.get("content")
                if isinstance(content_list, list) and content_list:
                    first_c = content_list[0]
                    if isinstance(first_c, dict):
                        raw_body = first_c.get("value", "") or ""
                if not raw_body:
                    raw_body = e.get("summary", "") or e.get("description", "") or ""
                body_clean = clean_html(raw_body, 800)
                link = clean_url(e.get("link", "").strip()) if e.get("link") else ""
                seen_titles.add(title)
                rss_result["items"].append({
                    "title": title,
                    "url": link,
                    "published_utc": pub_dt.isoformat() if pub_dt else "",
                    "summary": body_clean,
                })
                if len(rss_result["items"]) >= 12:
                    break

            if rss_result["items"]:
                print(
                    f"[fetch_news] Kouzhaoge (WeChat RSS): fetched {len(rss_result['items'])} articles "
                    f"(window={kzg_window_hours}h)"
                )
                for it in rss_result["items"]:
                    print(f"  - [Kouzhaoge] {it['title']} (summary_len={len(it['summary'])})")
                return rss_result
            print(
                f"[fetch_news] Kouzhaoge (WeChat RSS): 0 articles in {kzg_window_hours}h window, "
                "falling back to public sources..."
            )
        except Exception as exc:
            print(f"[fetch_news] Kouzhaoge (WeChat RSS) failed: {exc}; falling back to public sources...")

    # 公网兜底源（仅当 KOUZHAOGE_RSS_URL 未配置或抓取失败/为空时触发）
    url = "https://www.jintiankansha.me/column/PZ2qKVVGyT"
    result = {"source_type": "public_fallback", "source_url": url, "status": "ok", "items": [], "error": ""}
    seen_titles = set()
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        seen = set()
        for a in soup.find_all("a", href=True):
            text = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            href = a["href"]
            if len(text) < 8 or href in seen:
                continue
            if "/t/" in href or "article" in href or "item" in href:
                seen.add(href)
                full_url = href if href.startswith("http") else f"https://www.jintiankansha.me{href}"
                title_clean = text[:160]
                seen_titles.add(title_clean)
                result["items"].append({"title": title_clean, "url": clean_url(full_url)})
            if len(result["items"]) >= 12:
                break
    except Exception as exc:
        result["error"] = str(exc)

    # 备用源：Google News RSS 检索“口罩哥研报60秒”及新浪财经转载
    q_kzg_1 = quote_plus('"口罩哥研报60秒"')
    q_kzg_2 = quote_plus('site:finance.sina.com.cn "口罩哥"')
    fallback_feeds = [
        f"https://news.google.com/rss/search?q={q_kzg_1}+when:{when_days}d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        f"https://news.google.com/rss/search?q={q_kzg_2}+when:{when_days}d&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
    ]
    for fb_url in fallback_feeds:
        fb_items, _ = fetch_feed(fb_url)
        batch_items = [it for it in fb_items[:8] if it["title"] not in seen_titles]
        resolved_urls = resolve_urls_batch([it["url"] for it in batch_items])
        for it, resolved in zip(batch_items, resolved_urls):
            if not resolved or it["title"] in seen_titles:
                continue
            seen_titles.add(it["title"])
            result["items"].append({
                "title": it["title"][:160],
                "url": resolved,
                "summary": it.get("summary", "")[:500],
            })
            if len(result["items"]) >= 15:
                break
        if len(result["items"]) >= 15:
            break

    if result["items"]:
        result["status"] = "ok"
    elif result["error"]:
        result["status"] = "error"
    else:
        result["status"] = "empty"

    print(
        f"[fetch_news] Kouzhaoge (public fallback): fetched {len(result['items'])} articles "
        f"(status={result['status']})"
    )
    for it in result["items"]:
        print(f"  - [Kouzhaoge] {it['title']}")
    return result


def main():
    now_utc = datetime.now(timezone.utc)
    la_tz = ZoneInfo("America/Los_Angeles")
    bj_tz = ZoneInfo("Asia/Shanghai")
    now_la = now_utc.astimezone(la_tz)
    now_bj = now_utc.astimezone(bj_tz)

    # 原排期：北京时间周一早上07:30（对应圣何塞周日下午）取72小时，其余取24小时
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
        "kouzhaoge": fetch_kouzhaoge(when_days=when_days, lookback_hours=lookback_hours, now_utc=now_utc),
        "outlets": [],
        "theme_supplement": [],
    }

    for outlet in OUTLETS:
        seen_urls = set()
        candidates = []
        errors = []
        for feed_url in outlet["feeds"]:
            actual_feed = feed_url.replace("when:2d", f"when:{when_days}d")
            items, err = fetch_feed(actual_feed)
            if err:
                errors.append({"feed": actual_feed, "error": err})
            for item in items:
                if item["url"] in seen_urls:
                    continue
                if item["published_utc"]:
                    pub_dt = datetime.fromisoformat(item["published_utc"])
                    if pub_dt < (cutoff_start_utc - timedelta(hours=2)):
                        continue
                seen_urls.add(item["url"])
                candidates.append(item)
            time.sleep(0.3)

        candidates.sort(key=lambda x: x.get("published_utc", ""), reverse=True)
        output["outlets"].append({
            "id": outlet["id"],
            "name": outlet["name"],
            "candidate_count": len(candidates[:24]),
            "candidates": candidates[:24],
            "errors": errors,
        })

    seen_theme_urls = set()
    for q in THEME_QUERIES:
        if re.search(r"[\u4e00-\u9fff]", q):
            hl, gl, ceid = "zh-CN", "CN", "CN:zh-Hans"
        else:
            hl, gl, ceid = "en-US", "US", "US:en"
        url = f"https://news.google.com/rss/search?q={quote_plus(q)}+when:{when_days}d&hl={hl}&gl={gl}&ceid={ceid}"
        items, _ = fetch_feed(url)
        added = 0
        for item in items:
            if item["url"] in seen_theme_urls:
                continue
            if item["published_utc"]:
                pub_dt = datetime.fromisoformat(item["published_utc"])
                if pub_dt < (cutoff_start_utc - timedelta(hours=2)):
                    continue
            seen_theme_urls.add(item["url"])
            output["theme_supplement"].append(item)
            added += 1
            if added >= 6:
                break
        time.sleep(0.3)

    # 统一将 Google News 跳转链解码并清洗为原媒体直链；解码失败或命中屏蔽域名直接丢弃，绝不放出 news.google.com 长链
    all_items = []
    for o in output["outlets"]:
        all_items.extend(o["candidates"])
    all_items.extend(output["theme_supplement"])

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

    # 剔除解码失败（空 URL）及被排除域名的条目，并分配短 ID
    cid_idx = 1
    for o in output["outlets"]:
        filtered = []
        seen_clean = set()
        for it in o["candidates"]:
            u = it.get("url", "")
            if not u or "news.google.com" in u or is_blocked_url(u) or u in seen_clean:
                continue
            seen_clean.add(u)
            it["cid"] = f"C{cid_idx:03d}"
            cid_idx += 1
            filtered.append(it)
            if len(filtered) >= 18:
                break
        o["candidates"] = filtered
        o["candidate_count"] = len(filtered)

    filtered_theme = []
    seen_theme_clean = set()
    for it in output["theme_supplement"]:
        u = it.get("url", "")
        if not u or "news.google.com" in u or is_blocked_url(u) or u in seen_theme_clean:
            continue
        seen_theme_clean.add(u)
        it["cid"] = f"C{cid_idx:03d}"
        cid_idx += 1
        filtered_theme.append(it)
    output["theme_supplement"] = filtered_theme

    os.makedirs("data", exist_ok=True)
    with open("data/candidates.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    total = sum(o["candidate_count"] for o in output["outlets"])
    print(f"[fetch_news] Done. Window={lookback_hours}h, Total outlet candidates={total}")


if __name__ == "__main__":
    main()

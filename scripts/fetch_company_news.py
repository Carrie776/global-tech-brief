import datetime as dt
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LA_TZ = ZoneInfo("America/Los_Angeles")
BJ_TZ = ZoneInfo("Asia/Shanghai")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, application/xml;q=0.9, */*;q=0.8",
}

# Full 87-company Tech Universe from the user's coverage sheet
# Fields: sector, en, cn, a (6-digit A-share), hk (5-digit HK), us (US ticker), asia (YF ticker), kw (press-release match keyword)
COMPANY_UNIVERSE = [
    # --- Compute ---
    {"sector": "Compute", "en": "Nvidia", "cn": "英伟达", "us": "NVDA", "kw": "Nvidia"},
    {"sector": "Compute", "en": "Intel", "cn": "英特尔", "us": "INTC", "kw": "Intel"},
    {"sector": "Compute", "en": "Broadcom", "cn": "博通", "us": "AVGO", "kw": "Broadcom"},
    {"sector": "Compute", "en": "AMD", "cn": "AMD", "us": "AMD", "kw": "AMD"},
    {"sector": "Compute", "en": "Qualcomm", "cn": "高通", "us": "QCOM", "kw": "Qualcomm"},
    {"sector": "Compute", "en": "MediaTek", "cn": "联发科", "asia": "2454.TW", "kw": "MediaTek"},
    {"sector": "Compute", "en": "Iluvatar CoreX", "cn": "天数智芯", "hk": "09903", "kw": "Iluvatar CoreX"},
    {"sector": "Compute", "en": "Biren Tech", "cn": "壁仞科技", "hk": "06082", "kw": "Biren"},
    {"sector": "Compute", "en": "Cambricon", "cn": "寒武纪", "a": "688256"},
    {"sector": "Compute", "en": "Hygon", "cn": "海光信息", "a": "688041"},
    {"sector": "Compute", "en": "MetaX", "cn": "沐曦", "a": "688802"},
    {"sector": "Compute", "en": "Moore Threads", "cn": "摩尔线程", "a": "688795"},
    # --- Memory/Storage ---
    {"sector": "Memory/Storage", "en": "SK Hynix", "cn": "SK海力士", "asia": "000660.KS", "kw": "SK hynix"},
    {"sector": "Memory/Storage", "en": "Samsung", "cn": "三星电子", "asia": "005930.KS", "kw": "Samsung Electronics"},
    {"sector": "Memory/Storage", "en": "Micron", "cn": "美光科技", "us": "MU", "kw": "Micron"},
    {"sector": "Memory/Storage", "en": "Sandisk", "cn": "闪迪", "us": "SNDK", "kw": "Sandisk"},
    {"sector": "Memory/Storage", "en": "Kioxia", "cn": "铠侠", "asia": "285A.T", "kw": "Kioxia"},
    {"sector": "Memory/Storage", "en": "Western Digital", "cn": "西部数据", "us": "WDC", "kw": "Western Digital"},
    {"sector": "Memory/Storage", "en": "Seagate", "cn": "希捷", "us": "STX", "kw": "Seagate"},
    {"sector": "Memory/Storage", "en": "Nanya", "cn": "南亚科", "asia": "2408.TW", "kw": "Nanya Technology"},
    {"sector": "Memory/Storage", "en": "Winbond", "cn": "华邦电", "asia": "2344.TW", "kw": "Winbond"},
    {"sector": "Memory/Storage", "en": "CXMT", "cn": "长鑫科技", "a": "688825"},
    {"sector": "Memory/Storage", "en": "Montage", "cn": "澜起科技", "a": "688008", "hk": "06809"},
    {"sector": "Memory/Storage", "en": "GigaDevice", "cn": "兆易创新", "a": "603986", "hk": "03986"},
    {"sector": "Memory/Storage", "en": "Longsys", "cn": "江波龙", "a": "301308"},
    # --- Foundry ---
    {"sector": "Foundry", "en": "TSMC", "cn": "台积电", "us": "TSM", "asia": "2330.TW", "kw": "TSMC"},
    {"sector": "Foundry", "en": "SMIC", "cn": "中芯国际", "a": "688981", "hk": "00981"},
    {"sector": "Foundry", "en": "Hua Hong", "cn": "华虹半导体", "a": "688347", "hk": "01347"},
    {"sector": "Foundry", "en": "UMC", "cn": "联电", "us": "UMC", "asia": "2303.TW", "kw": "UMC"},
    {"sector": "Foundry", "en": "Nexchip", "cn": "晶合集成", "a": "688249"},
    # --- SPE ---
    {"sector": "SPE", "en": "ASML", "cn": "ASML", "us": "ASML", "kw": "ASML"},
    {"sector": "SPE", "en": "AMAT", "cn": "应用材料", "us": "AMAT", "kw": "Applied Materials"},
    {"sector": "SPE", "en": "Lam Research", "cn": "泛林集团", "us": "LRCX", "kw": "Lam Research"},
    {"sector": "SPE", "en": "KLA", "cn": "科磊", "us": "KLAC", "kw": "KLA"},
    {"sector": "SPE", "en": "Tokyo Electron", "cn": "东京电子", "asia": "8035.T", "kw": "Tokyo Electron"},
    {"sector": "SPE", "en": "Advantest", "cn": "爱德万测试", "asia": "6857.T", "kw": "Advantest"},
    {"sector": "SPE", "en": "Disco", "cn": "迪思科", "asia": "6146.T", "kw": "DISCO"},
    {"sector": "SPE", "en": "Screen", "cn": "思可林", "asia": "7735.T", "kw": "SCREEN Holdings"},
    {"sector": "SPE", "en": "Naura", "cn": "北方华创", "a": "002371"},
    {"sector": "SPE", "en": "AMEC", "cn": "中微公司", "a": "688012"},
    {"sector": "SPE", "en": "ASMPT", "cn": "ASMPT", "hk": "00522"},
    {"sector": "SPE", "en": "Piotech", "cn": "拓荆科技", "a": "688072"},
    {"sector": "SPE", "en": "AccoTest", "cn": "华峰测控", "a": "688200"},
    # --- Fabless/Power ---
    {"sector": "Fabless/Power", "en": "Omnivision", "cn": "豪威集团", "a": "603501", "hk": "00501"},
    {"sector": "Fabless/Power", "en": "Maxscend", "cn": "卓胜微", "a": "300782"},
    {"sector": "Fabless/Power", "en": "SG Micro", "cn": "圣邦股份", "a": "300661"},
    {"sector": "Fabless/Power", "en": "Silan Micro", "cn": "士兰微", "a": "600460"},
    {"sector": "Fabless/Power", "en": "StarPower", "cn": "斯达半导", "a": "603290"},
    # --- Networking/Optical ---
    {"sector": "Networking/Optical", "en": "Lumentum", "cn": "Lumentum", "us": "LITE", "kw": "Lumentum"},
    {"sector": "Networking/Optical", "en": "Coherent", "cn": "Coherent", "us": "COHR", "kw": "Coherent"},
    {"sector": "Networking/Optical", "en": "Corning", "cn": "康宁", "us": "GLW", "kw": "Corning"},
    {"sector": "Networking/Optical", "en": "Innolight", "cn": "中际旭创", "a": "300308"},
    {"sector": "Networking/Optical", "en": "Eoptolink", "cn": "新易盛", "a": "300502"},
    {"sector": "Networking/Optical", "en": "TFC", "cn": "天孚通信", "a": "300394"},
    {"sector": "Networking/Optical", "en": "YOFC", "cn": "长飞光纤", "a": "601869", "hk": "06869"},
    {"sector": "Networking/Optical", "en": "FIT Hon Teng", "cn": "鸿腾精密", "hk": "06088"},
    {"sector": "Networking/Optical", "en": "Time Interconnect", "cn": "汇聚科技", "hk": "01729"},
    {"sector": "Networking/Optical", "en": "CIG", "cn": "剑桥科技", "a": "603083", "hk": "06166"},
    {"sector": "Networking/Optical", "en": "HGTech", "cn": "华工科技", "a": "000988"},
    # --- CCL/PCB/substrate ---
    {"sector": "CCL/PCB/substrate", "en": "Victory Giant", "cn": "胜宏科技", "a": "300476", "hk": "02476"},
    {"sector": "CCL/PCB/substrate", "en": "Ibiden", "cn": "揖斐电", "asia": "4062.T", "kw": "Ibiden"},
    {"sector": "CCL/PCB/substrate", "en": "DSBJ", "cn": "东山精密", "a": "002384"},
    {"sector": "CCL/PCB/substrate", "en": "Shennan Circuits", "cn": "深南电路", "a": "002916"},
    {"sector": "CCL/PCB/substrate", "en": "Delton", "cn": "广合科技", "hk": "01989"},
    {"sector": "CCL/PCB/substrate", "en": "WUS", "cn": "沪电股份", "a": "002463"},
    {"sector": "CCL/PCB/substrate", "en": "Shengyi Tech", "cn": "生益科技", "a": "600183"},
    {"sector": "CCL/PCB/substrate", "en": "Kingboard Laminates", "cn": "建滔积层板", "hk": "01888"},
    {"sector": "CCL/PCB/substrate", "en": "Kinwong", "cn": "景旺电子", "a": "603228", "hk": "03228"},
    {"sector": "CCL/PCB/substrate", "en": "TTM", "cn": "TTM", "us": "TTMI", "kw": "TTM Technologies"},
    # --- Brand/OEM ---
    {"sector": "Brand/OEM", "en": "Apple", "cn": "苹果", "us": "AAPL", "kw": "Apple"},
    {"sector": "Brand/OEM", "en": "Xiaomi", "cn": "小米集团", "hk": "01810"},
    {"sector": "Brand/OEM", "en": "Lenovo", "cn": "联想集团", "hk": "00992"},
    {"sector": "Brand/OEM", "en": "ZTE", "cn": "中兴通讯", "a": "000063", "hk": "00763"},
    {"sector": "Brand/OEM", "en": "Dell", "cn": "戴尔", "us": "DELL", "kw": "Dell Technologies"},
    # --- ODM/Components ---
    {"sector": "ODM/Components", "en": "Luxshare", "cn": "立讯精密", "a": "002475"},
    {"sector": "ODM/Components", "en": "GoerTek", "cn": "歌尔股份", "a": "002241"},
    {"sector": "ODM/Components", "en": "Lens Tech", "cn": "蓝思科技", "a": "300433", "hk": "06613"},
    {"sector": "ODM/Components", "en": "BYD Electronic", "cn": "比亚迪电子", "hk": "00285"},
    {"sector": "ODM/Components", "en": "AAC Tech", "cn": "瑞声科技", "hk": "02018"},
    {"sector": "ODM/Components", "en": "Foxconn Industrial", "cn": "工业富联", "a": "601138"},
    {"sector": "ODM/Components", "en": "Huaqing", "cn": "华勤技术", "a": "603296", "hk": "03296"},
    {"sector": "ODM/Components", "en": "FIH Mobile", "cn": "富智康集团", "hk": "02038"},
    {"sector": "ODM/Components", "en": "Lingyi iTech", "cn": "领益智造", "a": "002600"},
    # --- Optics ---
    {"sector": "Optics", "en": "Sunny Optical", "cn": "舜宇光学科技", "hk": "02382"},
    {"sector": "Optics", "en": "Q Technology", "cn": "丘钛科技", "hk": "01478"},
    {"sector": "Optics", "en": "Cowell", "cn": "高伟电子", "hk": "01415"},
    {"sector": "Optics", "en": "Largan", "cn": "大立光", "asia": "3008.TW", "kw": "Largan"},
]

# Boilerplate A/H filings to skip before LLM (pure administrative / non-material noise)
NOISE_PATTERNS = [
    "翌日披露报表",
    "月报表",
    "股份发行人的证券变动月报表",
    "海外监管公告",
    "法律意见书",
    "核查意见",
    "独立董事候选人声明",
    "独立董事提名人声明",
    "独立董事专门会议",
    "内幕信息知情人",
    "章程修正案对照表",
    "议事规则",
    "工作细则",
    "管理制度",
    "自律监管指引",
    "持续督导",
    "保荐机构",
    "股东会通知",
    "股东大会通知",
    "关于召开20",
    "提示性公告",
    "致登记股东之通知信函",
    "致非登记股东之通知信函",
    "非登记持有人",
    "登记持有人",
    "代表委任表格",
    "通函",
    "董事会召开日期",
    "暂停办理股份过户登记",
    "Next Day Disclosure Return",
    "Monthly Return",
]

NOISY_US_DOMAINS = (
    "fool.com",
    "seekingalpha.com",
    "zacks.com",
    "insidermonkey.com",
    "gurufocus.com",
    "tipranks.com",
    "247wallst.com",
    "investorplace.com",
    "marketbeat.com",
    "benzinga.com",
    "barchart.com",
    "stocknews.com",
    "simplywall.st",
)


def _is_noise_filing(title: str) -> bool:
    t = (title or "").strip()
    if not t:
        return True
    for pat in NOISE_PATTERNS:
        if pat in t:
            return True
    return False


def _http_get(url: str, timeout: int = 12, encoding: str = "utf-8") -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(encoding, errors="ignore")


def _resolve_gnews_url(url: str) -> str:
    if "news.google.com" not in (url or ""):
        return url
    try:
        from googlenewsdecoder import gnewsdecoder
        res = gnewsdecoder(url, interval=0.1)
        if isinstance(res, dict) and res.get("status") and res.get("decoded_url"):
            return res["decoded_url"]
    except Exception:
        pass
    return url


def fetch_eastmoney_batch(ann_type: str, code_to_comp: dict[str, dict], cutoff_bj: dt.datetime) -> list[dict]:
    """Batch-fetch A-share (ann_type='A') or HK (ann_type='H') official announcements from Eastmoney."""
    codes = list(code_to_comp.keys())
    results: list[dict] = []
    chunk_size = 15

    for i in range(0, len(codes), chunk_size):
        chunk = codes[i : i + chunk_size]
        stock_list = ",".join(chunk)
        url = (
            f"https://np-anotice-stock.eastmoney.com/api/security/ann"
            f"?page_size=50&page_index=1&ann_type={ann_type}&stock_list={stock_list}"
        )
        try:
            raw = _http_get(url, timeout=15)
            data = json.loads(raw).get("data", {}) or {}
            items = data.get("list", []) or []
        except Exception as e:
            print(f"[fetch_company_news] Eastmoney {ann_type} chunk {i} error: {e}")
            continue

        for it in items:
            title = (it.get("title") or "").strip()
            if _is_noise_filing(title):
                continue

            # Parse notice_date (e.g. '2026-12-18 00:00:00') or display_time
            date_str = (it.get("display_time") or it.get("notice_date") or "").strip()
            pub_dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    pub_dt = dt.datetime.strptime(date_str[:19], fmt).replace(tzinfo=BJ_TZ)
                    break
                except Exception:
                    continue
            if pub_dt is None or pub_dt < cutoff_bj:
                continue

            codes_arr = it.get("codes") or []
            matched_code = ""
            for cobj in codes_arr:
                sc = str(cobj.get("stock_code") or "").strip()
                if sc in code_to_comp:
                    matched_code = sc
                    break
            if not matched_code:
                continue

            comp = code_to_comp[matched_code]
            art_code = (it.get("art_code") or "").strip()
            if not art_code:
                continue

            detail_url = f"https://data.eastmoney.com/notices/detail/{matched_code}/{art_code}.html"
            mkt_lbl = "A股公告" if ann_type == "A" else "港股公告"
            results.append({
                "company_cn": comp["cn"],
                "company_en": comp["en"],
                "sector": comp["sector"],
                "ticker": f"{matched_code} {'CH' if ann_type == 'A' else 'HK'}",
                "title": title,
                "summary": "",
                "url": detail_url,
                "source_label": f"{comp['cn']}（{mkt_lbl}）",
                "published_at": pub_dt.strftime("%Y-%m-%d %H:%M CST"),
                "market": "A" if ann_type == "A" else "HK",
            })
        time.sleep(0.2)

    return results


def fetch_sina_a_fallback(code_to_comp: dict[str, dict], cutoff_bj: dt.datetime, max_stocks: int = 12) -> list[dict]:
    """Fallback to Sina Finance A-share announcement page if Eastmoney A-share fails completely."""
    results: list[dict] = []
    for code, comp in list(code_to_comp.items())[:max_stocks]:
        url = f"https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllBulletin/stockid/{code}.phtml"
        try:
            body = _http_get(url, timeout=10, encoding="gb18030")
            # Match <a target="_blank" href="/corp/view/vCB_AllBulletinDetail.php?stockid=...&id=...">Title</a> ... YYYY-MM-DD
            for m in re.finditer(
                r'href="(/corp/view/vCB_AllBulletinDetail\.php\?[^"]+)"[^>]*>([^<]+)</a>.*?(\d{4}-\d{2}-\d{2})',
                body,
                re.S,
            ):
                href, title, dstr = m.group(1), html.unescape(m.group(2)).strip(), m.group(3)
                if _is_noise_filing(title):
                    continue
                pub_dt = dt.datetime.strptime(dstr, "%Y-%m-%d").replace(tzinfo=BJ_TZ)
                if pub_dt < cutoff_bj:
                    continue
                results.append({
                    "company_cn": comp["cn"],
                    "company_en": comp["en"],
                    "sector": comp["sector"],
                    "ticker": f"{code} CH",
                    "title": title,
                    "summary": "",
                    "url": "https://vip.stock.finance.sina.com.cn" + href,
                    "source_label": f"{comp['cn']}（新浪财经公告）",
                    "published_at": f"{dstr} 00:00 CST",
                    "market": "A",
                })
        except Exception:
            continue
    return results


def fetch_overseas_press_releases(comps: list[dict], cutoff_utc: dt.datetime) -> list[dict]:
    """Fetch official press releases (Business Wire / PR Newswire / GlobeNewswire) for US/TW/JP/KR companies."""
    kw_comps = [c for c in comps if c.get("kw")]
    results: list[dict] = []
    seen_urls: set[str] = set()

    # Chunk into groups of 6 company names per Google News wire-service query (~5 fast requests)
    chunk_size = 6
    for i in range(0, len(kw_comps), chunk_size):
        chunk = kw_comps[i : i + chunk_size]
        or_clause = " OR ".join(f'"{c["kw"]}"' for c in chunk)
        q = f"({or_clause}) (site:businesswire.com OR site:prnewswire.com OR site:globenewswire.com) when:2d"
        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=en-US&gl=US&ceid=US:en"
        try:
            xml_text = _http_get(rss_url, timeout=15)
            root = ET.fromstring(xml_text)
            entries = root.findall(".//item")
        except Exception as e:
            print(f"[fetch_company_news] PR wire RSS chunk {i} error: {e}")
            continue

        for entry in entries[:25]:
            raw_title = (entry.findtext("title") or "").strip()
            if not raw_title:
                continue
            # Strip trailing " - Business Wire" / " - PR Newswire"
            wire_src = "Press Release"
            m_src = re.search(r"\s+-\s+(Business Wire|PR Newswire|GlobeNewswire|Accesswire)$", raw_title, re.I)
            if m_src:
                wire_src = m_src.group(1)
                clean_title = raw_title[: m_src.start()].strip()
            else:
                clean_title = raw_title

            # Check date
            pub_raw = (entry.findtext("pubDate") or "").strip()
            pub_dt = None
            if pub_raw:
                try:
                    pub_dt = parsedate_to_datetime(pub_raw)
                    if pub_dt.tzinfo is None:
                        pub_dt = pub_dt.replace(tzinfo=dt.timezone.utc)
                    pub_dt = pub_dt.astimezone(dt.timezone.utc)
                except Exception:
                    pub_dt = None
            if pub_dt and pub_dt < cutoff_utc:
                continue

            # Match which company in chunk is actually the subject (appears in title)
            matched = None
            t_low = clean_title.lower()
            for c in chunk:
                kw_low = c["kw"].lower()
                if re.search(rf"\b{re.escape(kw_low)}\b", t_low):
                    matched = c
                    break
            if not matched:
                continue

            # Skip generic market research reports that just list 10 company names in the body/title
            if any(
                bad in t_low
                for bad in (
                    "market size",
                    "market report",
                    "market forecast",
                    "researchandmarkets",
                    "market to reach",
                    "global market",
                    "class action",
                    "shareholder alert",
                    "investor alert",
                    "law firm",
                    "reminds investors",
                )
            ):
                continue

            link = _resolve_gnews_url((entry.findtext("link") or "").strip())
            if not link or link in seen_urls or "news.google.com" in link:
                continue
            if any(bad_dom in link.lower() for bad_dom in NOISY_US_DOMAINS):
                continue
            seen_urls.add(link)

            tkr = matched.get("us") or matched.get("asia") or ""
            results.append({
                "company_cn": matched["cn"],
                "company_en": matched["en"],
                "sector": matched["sector"],
                "ticker": tkr,
                "title": clean_title,
                "summary": html.unescape(re.sub(r"<[^>]+>", "", entry.findtext("description") or "")).strip()[:240],
                "url": link,
                "source_label": f"{matched['cn']}（{wire_src}）",
                "published_at": (pub_dt.astimezone(BJ_TZ).strftime("%Y-%m-%d %H:%M CST") if pub_dt else ""),
                "market": "OVERSEAS",
            })
        time.sleep(0.2)

    return results


def main() -> None:
    now_utc = dt.datetime.now(dt.timezone.utc)
    now_bj = now_utc.astimezone(BJ_TZ)

    # Same lookback convention: Monday 72h, Tue-Fri 36h (covers previous full trading day + evening announcements)
    env_lb = (os.getenv("LOOKBACK_HOURS") or "").strip()
    if env_lb.isdigit():
        lookback_hours = max(int(env_lb), 36)
    else:
        lookback_hours = 72 if now_bj.weekday() == 0 else 36

    cutoff_utc = now_utc - dt.timedelta(hours=lookback_hours)
    cutoff_bj = now_bj - dt.timedelta(hours=lookback_hours)
    # For date-only A/H notices (00:00:00 CST), include yesterday's date cleanly
    cutoff_date_bj = (now_bj - dt.timedelta(days=3 if now_bj.weekday() == 0 else 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    a_map = {c["a"]: c for c in COMPANY_UNIVERSE if c.get("a")}
    hk_map = {c["hk"]: c for c in COMPANY_UNIVERSE if c.get("hk")}

    print(f"[fetch_company_news] Fetching announcements for {len(COMPANY_UNIVERSE)} companies (A={len(a_map)}, HK={len(hk_map)}, lookback={lookback_hours}h)...")

    a_items = fetch_eastmoney_batch("A", a_map, cutoff_date_bj)
    if not a_items:
        print("[fetch_company_news] Eastmoney A-share empty, trying Sina Finance fallback...")
        a_items = fetch_sina_a_fallback(a_map, cutoff_date_bj)

    hk_items = fetch_eastmoney_batch("H", hk_map, cutoff_date_bj)
    overseas_items = fetch_overseas_press_releases(COMPANY_UNIVERSE, cutoff_utc)

    # Deduplicate by (company_cn, normalized title) and cap per company to avoid one company flooding
    combined = a_items + hk_items + overseas_items
    deduped: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()
    per_comp_count: dict[str, int] = {}

    for it in combined:
        norm_t = re.sub(r"[\s:：\-—_（）()《》【】\[\]]+", "", it["title"]).lower()
        key = (it["company_cn"], norm_t[:40])
        if key in seen_keys:
            continue
        if per_comp_count.get(it["company_cn"], 0) >= 4:
            continue
        seen_keys.add(key)
        per_comp_count[it["company_cn"]] = per_comp_count.get(it["company_cn"], 0) + 1
        deduped.append(it)

    # Assign unique cid (CN001, CN002, ...)
    for idx, it in enumerate(deduped, 1):
        it["cid"] = f"CN{idx:03d}"

    payload = {
        "meta": {
            "generated_at_bj": now_bj.strftime("%Y-%m-%d %H:%M CST"),
            "lookback_hours": lookback_hours,
            "universe_size": len(COMPANY_UNIVERSE),
            "counts": {
                "A": len(a_items),
                "HK": len(hk_items),
                "OVERSEAS": len(overseas_items),
                "deduped": len(deduped),
            },
        },
        "candidates": deduped,
    }

    out_path = Path("data/company_candidates.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[fetch_company_news] Done: A={len(a_items)}, HK={len(hk_items)}, "
        f"OVERSEAS={len(overseas_items)} -> deduped={len(deduped)} saved to {out_path}"
    )


if __name__ == "__main__":
    main()

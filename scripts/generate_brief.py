import html
import json
import os
import re
import time
from pathlib import Path
from bs4 import BeautifulSoup
from docx import Document
from docx.shared import Pt, RGBColor
from google import genai
from google.genai import types

COMPANY_SECTION = ("14", "公司新闻（上市公司公告与新闻稿）")

OUTLET_ORDER = [
    ("01", "Reuters 路透社"),
    ("02", "Bloomberg 彭博"),
    ("03", "Nikkei Asia 日经亚洲"),
    ("04", "Yahoo Finance 雅虎财经"),
    ("05", "Wccftech"),
    ("06", "Economic Times 印度经济时报"),
    ("07", "爱集微"),
    ("08", "IT之家"),
    ("09", "新浪财经"),
    ("10", "DIGITIMES"),
    ("11", "TechNews 科技新报"),
    ("12", "经济日报（台湾）"),
    ("13", "工商时报（台湾）"),
]

COMPANY_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "cid": {"type": "STRING"},
                    "title": {"type": "STRING"},
                    "bullets": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "source_label": {"type": "STRING"},
                    "url": {"type": "STRING"},
                },
                "required": ["cid", "title", "bullets", "source_label", "url"],
            },
        },
    },
    "required": ["items"],
}

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "sections": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "id": {"type": "STRING"},
                    "name": {"type": "STRING"},
                    "items": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "cid": {"type": "STRING"},
                                "title": {"type": "STRING"},
                                "bullets": {"type": "ARRAY", "items": {"type": "STRING"}},
                                "source_label": {"type": "STRING"},
                                "url": {"type": "STRING"},
                            },
                            "required": ["cid", "title", "bullets", "source_label", "url"],
                        },
                    },
                },
                "required": ["id", "name", "items"],
            },
        },
    },
    "required": ["sections"],
}


def render_card(item: dict, card_idx: int, section_id: str = "") -> str:
    raw_title = item["title"].strip()
    clean_bullets = [b.lstrip("• ").strip() for b in item.get("bullets", [])[:2] if b.strip()]
    raw_url = item["url"].strip()
    raw_src = item["source_label"].strip()

    title_esc = html.escape(raw_title)
    bullets_html = "".join(f'<p class="bullet">• {html.escape(b)}</p>' for b in clean_bullets)
    src_esc = html.escape(raw_src)
    url_esc = html.escape(raw_url, quote=True)
    bullets_json = html.escape(json.dumps(clean_bullets, ensure_ascii=False), quote=True)

    return (
        f'<article class="card" data-id="{card_idx}" data-section="{html.escape(section_id)}" data-title="{title_esc}" '
        f'data-bullets="{bullets_json}" data-url="{url_esc}" onclick="toggleCard(this, event)">'
        f'<div class="card-head">'
        f'<h3 class="card-title">{"⭕" if section_id == COMPANY_SECTION[0] else "⭐"}{title_esc}</h3>'
        f'<button type="button" class="pick-btn" aria-label="勾选此新闻"></button>'
        f'</div>'
        f'{bullets_html}'
        f'<p class="source"><a href="{url_esc}" target="_blank" rel="noopener noreferrer">{src_esc}</a></p>'
        f'</article>'
    )


def build_html(meta: dict, data: dict, is_draft: bool, live_url: str) -> str:
    issue_code = meta["issue_date_bj"]
    window_str = f'{meta["window_start_la"]} 至 {meta["window_end_la"]} ({meta["timezone"]})'
    draft_banner = (
        '<div class="draft-banner">内部核验稿（本期有效新闻总量偏少，尚未正式覆盖首页）</div>'
        if is_draft
        else ""
    )

    nav_links = []
    sections_html = []
    card_idx = 0

    sec_map = {s["id"]: s for s in data.get("sections", [])}
    all_sections = list(OUTLET_ORDER) + [COMPANY_SECTION]
    for sid, sname in all_sections:
        sec = sec_map.get(sid, {"id": sid, "name": sname, "items": []})
        items = sec.get("items", [])
        is_comp = sid == COMPANY_SECTION[0]
        nav_label = "公司新闻" if is_comp else sname
        nav_style = ' style="background:#003366;color:#fff;border-color:#003366;"' if is_comp else ""
        nav_links.append(f'<a href="#sec-{sid}"{nav_style}>{html.escape(nav_label)} ({len(items)})</a>')
        cards_list = []
        for it in items:
            card_idx += 1
            cards_list.append(render_card(it, card_idx, section_id=sid))
        cards = "".join(cards_list)
        empty_msg = "本期窗口内暂无重要上市公司公告或新闻稿。" if is_comp else "本期窗口内无可核实新闻。"
        sections_html.append(
            f'<section id="sec-{sid}" class="group">'
            f'<h2 class="group-title">{sid} {html.escape(sname)}</h2>'
            f'{cards or f"<p class=empty>{empty_msg}</p>"}'
            f'</section>'
        )

    issue_code_js = json.dumps(issue_code, ensure_ascii=False)
    live_url_js = json.dumps(live_url, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>【科技】全球科技产业观察 {issue_code}</title>
<style>
  :root {{ --bg:#f6f7f9; --card:#ffffff; --text:#1f2329; --muted:#646a73; --accent:#0b57d0; --border:#e5e7eb; --pick-bg:#f0f6ff; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); line-height:1.6; }}
  .wrap {{ max-width:760px; margin:0 auto; padding:16px 14px 96px; }}
  header {{ background:linear-gradient(135deg,#0f2942,#1b4d7e); color:#fff; border-radius:12px; padding:18px 16px; margin-bottom:12px; }}
  header h1 {{ margin:0 0 6px; font-size:20px; letter-spacing:0.3px; }}
  .meta {{ font-size:12px; opacity:0.9; margin:0; }}
  .tip {{ font-size:12.5px; color:#1e40af; background:#eff6ff; border:1px solid #bfdbfe; border-radius:8px; padding:8px 12px; margin-bottom:12px; }}
  .draft-banner {{ background:#fff3cd; color:#856404; border:1px solid #ffeeba; border-radius:8px; padding:10px 12px; font-size:13px; margin-bottom:12px; font-weight:600; }}
  .nav {{ display:flex; flex-wrap:wrap; gap:6px; margin-bottom:16px; }}
  .nav a {{ font-size:12px; color:#334155; background:#fff; border:1px solid var(--border); border-radius:999px; padding:4px 10px; text-decoration:none; }}
  .group {{ margin-bottom:22px; }}
  .group-title {{ font-size:16px; color:#0f2942; border-left:4px solid var(--accent); padding-left:10px; margin:0 0 10px; }}
  .card {{ background:var(--card); border:1.5px solid var(--border); border-radius:10px; padding:12px 14px; margin-bottom:10px; cursor:pointer; transition:border-color .15s, background-color .15s; -webkit-tap-highlight-color:transparent; }}
  .card.selected {{ border-color:var(--accent); background:var(--pick-bg); }}
  .card-head {{ display:flex; align-items:flex-start; justify-content:space-between; gap:10px; }}
  .card-title {{ margin:0 0 6px; font-size:15px; line-height:1.45; flex:1; }}
  .pick-btn {{ flex-shrink:0; width:24px; height:24px; border-radius:50%; border:1.5px solid #cbd5e1; background:#fff; color:#fff; font-size:12px; font-weight:700; display:flex; align-items:center; justify-content:center; cursor:pointer; margin-top:1px; padding:0; }}
  .card.selected .pick-btn {{ border-color:var(--accent); background:var(--accent); }}
  .bullet {{ margin:3px 0; font-size:13.5px; color:#374151; }}
  .source {{ margin:8px 0 0; font-size:12.5px; }}
  .source a {{ color:var(--accent); text-decoration:none; font-weight:500; }}
  .empty {{ font-size:13px; color:var(--muted); padding:8px 4px; }}
  footer {{ text-align:center; color:var(--muted); font-size:13px; margin-top:28px; padding-top:14px; border-top:1px solid var(--border); }}
  .picker-bar {{ position:fixed; left:0; right:0; bottom:0; background:rgba(255,255,255,0.96); backdrop-filter:blur(8px); border-top:1px solid var(--border); padding:10px 14px calc(10px + env(safe-area-inset-bottom)); z-index:90; box-shadow:0 -4px 16px rgba(15,41,66,0.08); }}
  .picker-inner {{ max-width:760px; margin:0 auto; display:flex; align-items:center; justify-content:space-between; gap:10px; }}
  .picker-info {{ font-size:14px; font-weight:600; color:#0f2942; }}
  .picker-actions {{ display:flex; gap:8px; }}
  .btn {{ border:none; border-radius:8px; padding:9px 14px; font-size:14px; font-weight:600; cursor:pointer; }}
  .btn-ghost {{ background:#f1f5f9; color:#334155; }}
  .btn-primary {{ background:var(--accent); color:#fff; }}
  .btn-primary:disabled {{ background:#94a3b8; cursor:not-allowed; }}
  .modal-mask {{ position:fixed; inset:0; background:rgba(15,23,42,0.55); display:none; align-items:center; justify-content:center; padding:16px; z-index:100; }}
  .modal-mask.open {{ display:flex; }}
  .modal {{ width:100%; max-width:680px; background:#fff; border-radius:14px; padding:16px; display:flex; flex-direction:column; gap:12px; max-height:85vh; }}
  .modal-head {{ display:flex; align-items:center; justify-content:space-between; }}
  .modal-title {{ margin:0; font-size:16px; color:#0f2942; }}
  .modal-close {{ border:none; background:none; font-size:22px; color:#64748b; cursor:pointer; line-height:1; padding:4px 8px; }}
  .modal-text {{ width:100%; min-height:280px; flex:1; border:1px solid var(--border); border-radius:8px; padding:10px 12px; font-size:13.5px; line-height:1.55; font-family:inherit; resize:vertical; color:var(--text); background:#f8fafc; }}
  .modal-foot {{ display:flex; align-items:center; justify-content:space-between; gap:10px; }}
  .copy-tip {{ font-size:13px; color:#15803d; font-weight:600; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>【科技】全球科技产业观察 {issue_code}</h1>
    <p class="meta">覆盖区间：{html.escape(window_str)}</p>
  </header>
  {draft_banner}
  <div class="tip">💡 直接点击任意新闻卡片即可勾选（点蓝色来源名打开原文），选好后点底部「生成文字版」一键复制发微信。</div>
  <nav class="nav">{"".join(nav_links)}</nav>
  {"".join(sections_html)}
  <footer>科技团队</footer>
</div>

<div class="picker-bar">
  <div class="picker-inner">
    <span class="picker-info" id="pickCount">已选 0 条</span>
    <div class="picker-actions">
      <button type="button" class="btn btn-ghost" onclick="clearSelection()">清空</button>
      <button type="button" class="btn btn-primary" id="genBtn" disabled onclick="openModal()">生成文字版</button>
    </div>
  </div>
</div>

<div class="modal-mask" id="modalMask" onclick="if(event.target===this) closeModal()">
  <div class="modal">
    <div class="modal-head">
      <h3 class="modal-title">微信文字版（可编辑后复制）</h3>
      <button type="button" class="modal-close" onclick="closeModal()">×</button>
    </div>
    <textarea class="modal-text" id="outputText" spellcheck="false"></textarea>
    <div class="modal-foot">
      <span class="copy-tip" id="copyTip"></span>
      <div class="picker-actions">
        <button type="button" class="btn btn-ghost" onclick="closeModal()">关闭</button>
        <button type="button" class="btn btn-primary" onclick="copyText()">一键复制</button>
      </div>
    </div>
  </div>
</div>

<script>
const ISSUE_CODE = {issue_code_js};
const PAGE_URL = {live_url_js} || window.location.href.split('#')[0];
const selectedIds = [];

function toggleCard(card, ev) {{
  if (ev && ev.target && ev.target.closest('a')) return;
  const id = card.getAttribute('data-id');
  const idx = selectedIds.indexOf(id);
  if (idx >= 0) {{
    selectedIds.splice(idx, 1);
  }} else {{
    selectedIds.push(id);
  }}
  renderSelection();
}}

function clearSelection() {{
  selectedIds.length = 0;
  renderSelection();
}}

function renderSelection() {{
  document.querySelectorAll('.card').forEach(card => {{
    const id = card.getAttribute('data-id');
    const idx = selectedIds.indexOf(id);
    const btn = card.querySelector('.pick-btn');
    if (idx >= 0) {{
      card.classList.add('selected');
      btn.textContent = String(idx + 1);
    }} else {{
      card.classList.remove('selected');
      btn.textContent = '';
    }}
  }});
  document.getElementById('pickCount').textContent = '已选 ' + selectedIds.length + ' 条';
  document.getElementById('genBtn').disabled = selectedIds.length === 0;
}}

function buildWechatText() {{
  const lines = ['【建银国际科技】全球科技产业观察 ' + ISSUE_CODE, ''];
  const mediaCards = [];
  const companyCards = [];
  selectedIds.forEach(id => {{
    const card = document.querySelector('.card[data-id="' + id + '"]');
    if (!card) return;
    if (card.getAttribute('data-section') === '14') {{
      companyCards.push(card);
    }} else {{
      mediaCards.push(card);
    }}
  }});
  const appendCard = (card, mark) => {{
    const title = card.getAttribute('data-title') || '';
    let bullets = [];
    try {{ bullets = JSON.parse(card.getAttribute('data-bullets') || '[]'); }} catch (e) {{}}
    const url = card.getAttribute('data-url') || '';
    lines.push(mark + title);
    bullets.slice(0, 2).forEach(b => lines.push('• ' + b));
    lines.push(url);
    lines.push('');
  }};
  mediaCards.forEach(c => appendCard(c, '⭐'));
  lines.push('建银国际科技团队');
  if (companyCards.length) {{
    lines.push('');
    lines.push('');
    companyCards.forEach(c => appendCard(c, '⭕'));
  }}
  return lines.join('\\n').trim();
}}

function openModal() {{
  if (!selectedIds.length) return;
  document.getElementById('outputText').value = buildWechatText();
  document.getElementById('copyTip').textContent = '';
  document.getElementById('modalMask').classList.add('open');
}}

function closeModal() {{
  document.getElementById('modalMask').classList.remove('open');
}}

function copyText() {{
  const ta = document.getElementById('outputText');
  const tip = document.getElementById('copyTip');
  const text = ta.value;
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(text).then(() => {{
      tip.textContent = '✅ 已复制，可直接粘贴到微信';
    }}).catch(() => fallbackCopy(ta, tip));
  }} else {{
    fallbackCopy(ta, tip);
  }}
}}

function fallbackCopy(ta, tip) {{
  ta.focus();
  ta.select();
  ta.setSelectionRange(0, ta.value.length);
  try {{
    const ok = document.execCommand('copy');
    tip.textContent = ok ? '✅ 已复制，可直接粘贴到微信' : '请长按文本框全选复制';
  }} catch (e) {{
    tip.textContent = '请长按文本框全选复制';
  }}
}}
</script>
</body>
</html>
"""


def build_docx(
    meta: dict,
    data: dict,
    homepage_url: str,
    live_url: str,
    out_path: Path,
) -> None:
    """Generate a clean Word (.docx) report containing all 13 outlets x 10 items + online picker link at the end."""
    doc = Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Microsoft YaHei"
    normal_style.font.size = Pt(10.5)

    issue_code = meta["issue_date_bj"]
    window_str = f'{meta["window_start_la"]} 至 {meta["window_end_la"]} ({meta["timezone"]})'

    title_h = doc.add_heading(f"【科技】全球科技产业观察 {issue_code}", level=0)
    for run in title_h.runs:
        run.font.color.rgb = RGBColor(0x0F, 0x29, 0x42)

    sec_map = {s["id"]: s for s in data.get("sections", [])}
    all_sections = list(OUTLET_ORDER) + [COMPANY_SECTION]
    total_cnt = sum(len(sec_map.get(sid, {}).get("items", [])) for sid, _ in all_sections)

    meta_p = doc.add_paragraph()
    meta_run = meta_p.add_run(f"覆盖区间：{window_str}  |  共收录 {total_cnt} 条新闻与公告")
    meta_run.font.size = Pt(9.5)
    meta_run.font.color.rgb = RGBColor(0x64, 0x6A, 0x73)

    for sid, sname in all_sections:
        sec = sec_map.get(sid, {"id": sid, "name": sname, "items": []})
        items = sec.get("items", [])
        h = doc.add_heading(f"{sid} {sname}（{len(items)} 条）", level=1)
        for run in h.runs:
            run.font.color.rgb = RGBColor(0x0F, 0x29, 0x42)

        if not items:
            empty_msg = "本期窗口内暂无重要上市公司公告或新闻稿。" if sid == COMPANY_SECTION[0] else "本期窗口内无可核实新闻。"
            p = doc.add_paragraph(empty_msg)
            p.runs[0].font.color.rgb = RGBColor(0x64, 0x6A, 0x73)
            continue

        for idx, it in enumerate(items, 1):
            p_title = doc.add_paragraph()
            p_title.paragraph_format.space_before = Pt(4)
            p_title.paragraph_format.space_after = Pt(1)
            r_title = p_title.add_run(f"{idx}. {'⭕' if sid == COMPANY_SECTION[0] else '⭐'} {it.get('title', '').strip()}")
            r_title.bold = True
            r_title.font.size = Pt(10.5)

            for b in it.get("bullets", [])[:2]:
                clean_b = b.lstrip("• ").strip()
                if clean_b:
                    p_b = doc.add_paragraph()
                    p_b.paragraph_format.left_indent = Pt(14)
                    p_b.paragraph_format.space_before = Pt(0)
                    p_b.paragraph_format.space_after = Pt(1)
                    r_b = p_b.add_run(f"• {clean_b}")
                    r_b.font.size = Pt(9.5)
                    r_b.font.color.rgb = RGBColor(0x37, 0x41, 0x51)

            src_label = (it.get("source_label") or "").strip()
            url_str = (it.get("url") or "").strip()
            p_src = doc.add_paragraph()
            p_src.paragraph_format.left_indent = Pt(14)
            p_src.paragraph_format.space_before = Pt(0)
            p_src.paragraph_format.space_after = Pt(4)
            r_src = p_src.add_run(f"来源：{src_label}  |  {url_str}")
            r_src.font.size = Pt(8.5)
            r_src.font.color.rgb = RGBColor(0x0B, 0x57, 0xD0)

    # 末尾附上在线选稿网页链接
    end_h = doc.add_heading("在线选稿网页", level=1)
    for run in end_h.runs:
        run.font.color.rgb = RGBColor(0x0F, 0x29, 0x42)

    p_home = doc.add_paragraph()
    r_home_lbl = p_home.add_run("最新选稿首页（支持勾选新闻一键生成微信文字版）：")
    r_home_lbl.bold = True
    r_home_url = p_home.add_run(homepage_url or "https://carrie776.github.io/global-tech-brief/")
    r_home_url.font.color.rgb = RGBColor(0x0B, 0x57, 0xD0)

    if live_url and live_url.rstrip("/") != (homepage_url or "").rstrip("/"):
        p_live = doc.add_paragraph()
        p_live.add_run("本期归档链接：")
        r_live = p_live.add_run(live_url)
        r_live.font.color.rgb = RGBColor(0x0B, 0x57, 0xD0)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


def load_recent_titles(
    reports_dir: Path = Path("docs/reports"),
    exclude_iso: str = "",
    max_days: int = 3,
    max_titles: int = 80,
) -> list[tuple[str, str]]:
    """Read recent published headlines from the last N daily reports for cross-day dedup."""
    if not reports_dir.exists():
        return []
    report_files = sorted(
        (p for p in reports_dir.glob("*.html") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.stem)),
        key=lambda p: p.stem,
        reverse=True,
    )
    recent: list[tuple[str, str]] = []
    counted_days = 0
    for rp in report_files:
        if exclude_iso and rp.stem == exclude_iso:
            continue
        try:
            soup = BeautifulSoup(rp.read_text(encoding="utf-8"), "html.parser")
            titles = []
            for h3 in soup.find_all("h3", class_="card-title"):
                t = h3.get_text(" ", strip=True).lstrip("⭐ ").strip()
                if t:
                    titles.append(t)
            if titles:
                for t in titles:
                    recent.append((rp.stem, t))
                    if len(recent) >= max_titles:
                        return recent
                counted_days += 1
        except Exception:
            continue
        if counted_days >= max_days:
            break
    return recent


def generate_company_section(client, models_to_try: list[str], company_data: dict) -> dict:
    """Use Gemini to filter & rewrite raw corporate announcements / press releases into crisp news style."""
    cands = company_data.get("candidates", []) or []
    sec_id, sec_name = COMPANY_SECTION
    if not cands:
        return {"id": sec_id, "name": sec_name, "items": []}

    cid_to_cand = {c["cid"]: c for c in cands if c.get("cid")}
    prompt = (
        "你是建银国际科技研究团队的分析师助理。下面是我们覆盖的科技上市公司过去一天（或周末累计）的官方公告与海外新闻稿原文列表。\n"
        "请完成以下任务并输出 JSON：\n"
        "1. **过滤纯程序性噪音**：剔除无实质基本面影响的例行文件（如普通临时股东会材料/无重大决议的投票表决结果、纯章程上传、常规董事名单、常规担保进展、常规理财或外汇套保，除非金额/性质特别重大）。\n"
        "2. **保留所有有实质信息量的公告与新闻稿**：如业绩预告/快报/财报、并购/股权收购/重大投资扩产、增持/减持/回购/注销股份、股权激励/员工持股解锁、可转债兑付摘牌、监管问询函回复/延期、重大产品发布/战略合作、投资者调研纪要等。\n"
        "3. **同公司同事件合并**：同一家公司就同一事项发多份公告时合并为 1 条，保留最核心那条的 `cid`。\n"
        "4. **新闻化改写（严格采用简报新闻风格）**：\n"
        "   - `title`：简洁专业中文新闻标题，以公司简称开头（如 `立讯精密：拟收购非全资子公司股权构成关连交易`、`壁仞科技：根据H股激励计划授出奖励及购股权`、`士兰微：控股股东完成首次增持股份`），不要照抄冗长的“关于……的公告”官话。\n"
        "   - `bullets`：如标题已把核心信息说清楚可留空 `[]`；如必要，补充 1 条简短要点（不超过35字，客观准确，不编造原文未提及的数字）。\n"
        "   - `source_label`：直接沿用候选里的 `source_label`（如 `立讯精密（A股公告）` 或 `Nvidia（Business Wire）`）。\n"
        "   - `cid` 和 `url`：必须原样保留候选中的 `cid` 与 `url`，严禁编造。\n"
        "5. 按重要性排序，最多输出 20 条。\n\n"
        f"候选公告 JSON：\n{json.dumps(cands, ensure_ascii=False)}"
    )

    resp = None
    for model in models_to_try:
        for attempt in range(1, 3):
            try:
                print(f"[generate_brief] Generating company news via {model} (attempt {attempt}/2)...")
                resp = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=COMPANY_RESPONSE_SCHEMA,
                        temperature=0.1,
                        max_output_tokens=8192,
                    ),
                )
                break
            except Exception as exc:
                err_msg = str(exc)
                if "404" in err_msg or "NOT_FOUND" in err_msg:
                    break
                if "503" in err_msg or "429" in err_msg or "UNAVAILABLE" in err_msg:
                    time.sleep(10 * attempt)
                else:
                    print(f"[generate_brief] Company news Gemini error: {exc}")
                    break
        if resp is not None:
            break

    items: list[dict] = []
    if resp is not None:
        try:
            parsed = json.loads(resp.text)
            seen_urls: set[str] = set()
            for it in parsed.get("items", []):
                cid = it.get("cid", "")
                orig = cid_to_cand.get(cid)
                if not orig:
                    continue
                real_url = orig["url"]
                if real_url in seen_urls:
                    continue
                seen_urls.add(real_url)
                items.append({
                    "cid": cid,
                    "title": (it.get("title") or orig["title"]).strip(),
                    "bullets": [b.strip() for b in (it.get("bullets") or [])[:1] if b.strip()],
                    "source_label": (it.get("source_label") or orig.get("source_label") or orig["company_cn"]).strip(),
                    "url": real_url,
                })
        except Exception as exc:
            print(f"[generate_brief] Failed to parse company news JSON: {exc}")

    print(f"[generate_brief] Company news finalized: {len(items)} items (from {len(cands)} raw candidates).")
    return {"id": sec_id, "name": sec_name, "items": items}


def main():
    api_key = os.environ["GEMINI_API_KEY"]
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    site_base = os.getenv("SITE_BASE_URL", "https://example.github.io/global-tech-brief").rstrip("/")

    candidates = json.loads(Path("data/candidates.json").read_text(encoding="utf-8"))
    rules = Path("rules/prompt_rules.md").read_text(encoding="utf-8")

    meta = candidates["meta"]
    issue_date_iso = meta["issue_date_la"]
    recent_titles = load_recent_titles(Path("docs/reports"), exclude_iso=issue_date_iso, max_days=3, max_titles=80)
    print(f"[generate_brief] Loaded {len(recent_titles)} recent titles (last 3 days) for cross-day dedup.")

    recent_block = ""
    if recent_titles:
        lines = [f"- [{d}] {t}" for d, t in recent_titles]
        recent_block = (
            "【近 3 天已发过的部分新闻（跨天去重提示）】：\n"
            "以下选题在最近 3 天的简报中已经报道过，除非本期出现实质性重大新进展，否则请优先挑选新事件、避免旧闻重复占坑：\n"
            + "\n".join(lines)
            + "\n\n"
        )

    prompt = (
        f"{rules}\n\n"
        f"{recent_block}"
        f"重要补充要求：每条候选新闻都带有唯一编号 `cid`（如 `C001`）。你在输出 JSON 的每一条新闻中，必须原样填写对应的 `cid`，严禁修改或编造 `cid` 与链接。\n\n"
        f"以下是本期抓取到的候选新闻 JSON，请严格按规则筛选、核验、去重并输出 JSON：\n"
        f"{json.dumps(candidates, ensure_ascii=False)}"
    )

    client = genai.Client(api_key=api_key)
    fallback_models = [model_name, "gemini-3.5-flash-lite", "gemini-2.5-pro"]
    models_to_try = list(dict.fromkeys(fallback_models))

    response = None
    last_err = None
    for model in models_to_try:
        for attempt in range(1, 4):
            try:
                print(f"[generate_brief] Calling {model} (attempt {attempt}/3)...")
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=RESPONSE_SCHEMA,
                        temperature=0.1,
                        max_output_tokens=32768,
                    ),
                )
                break
            except Exception as exc:
                last_err = exc
                err_msg = str(exc)
                if "404" in err_msg or "NOT_FOUND" in err_msg:
                    print(f"[generate_brief] {model} unavailable (404), skipping to next model...")
                    break
                if "503" in err_msg or "429" in err_msg or "UNAVAILABLE" in err_msg:
                    wait_sec = 15 * attempt
                    print(f"[generate_brief] {model} busy, waiting {wait_sec}s...")
                    time.sleep(wait_sec)
                else:
                    raise
        if response is not None:
            break

    if response is None:
        raise RuntimeError("All models failed after retries") from last_err

    result = json.loads(response.text)

    # 用候选原始 cid 强还原真实 URL，彻底杜绝大模型复制长链接漏字/错字
    cid_to_url = {}
    outlet_candidates_map = {}
    for o in candidates.get("outlets", []):
        outlet_candidates_map[o["id"]] = o.get("candidates", [])
        for it in o.get("candidates", []):
            if it.get("cid") and it.get("url"):
                cid_to_url[it["cid"]] = it["url"]

    fixed_urls = 0
    for sec in result.get("sections", []):
        for it in sec.get("items", []):
            real_u = cid_to_url.get(it.get("cid", ""))
            if real_u:
                if it.get("url") != real_u:
                    fixed_urls += 1
                it["url"] = real_u
    if fixed_urls:
        print(f"[generate_brief] Restored {fixed_urls} exact URLs via cid mapping.")

    # 硬性兜底：若任意一家媒体输出不足 10 条，自动从该媒体未入选的高优候选中补足至 10 条
    default_labels = {
        "01": "Reuters",
        "02": "Bloomberg",
        "03": "Nikkei Asia",
        "04": "Yahoo Finance",
        "05": "Wccftech",
        "06": "Economic Times",
        "07": "爱集微",
        "08": "IT之家",
        "09": "新浪财经",
        "10": "DIGITIMES",
        "11": "TechNews",
        "12": "经济日报",
        "13": "工商时报",
    }
    sec_map = {s["id"]: s for s in result.get("sections", [])}
    normalized_sections = []
    padded_total = 0
    for sid, sname in OUTLET_ORDER:
        sec = sec_map.get(sid, {"id": sid, "name": sname, "items": []})
        items = sec.get("items", [])[:10]
        used_urls = {it.get("url", "") for it in items}
        used_cids = {it.get("cid", "") for it in items}
        if len(items) < 10:
            for cand in outlet_candidates_map.get(sid, []):
                if len(items) >= 10:
                    break
                cu = cand.get("url", "")
                ccid = cand.get("cid", "")
                if not cu or cu in used_urls or ccid in used_cids:
                    continue
                summary_raw = re.sub(r"\s+", " ", (cand.get("summary") or cand.get("title") or "").strip())
                bullet = summary_raw[:48].rstrip("，,、；;：:") + ("。" if len(summary_raw) > 48 else "")
                items.append({
                    "cid": ccid,
                    "title": (cand.get("title") or "").strip(),
                    "bullets": [bullet] if bullet else ["详见原文报道。"],
                    "source_label": default_labels.get(sid, sname),
                    "url": cu,
                })
                used_urls.add(cu)
                used_cids.add(ccid)
                padded_total += 1
        sec["id"] = sid
        sec["name"] = sname
        sec["items"] = items
        normalized_sections.append(sec)

    # 独立生成「14 公司新闻（上市公司公告与新闻稿）」板块，置于最底部
    comp_path = Path("data/company_candidates.json")
    if comp_path.exists():
        try:
            comp_data = json.loads(comp_path.read_text(encoding="utf-8"))
            company_sec = generate_company_section(client, models_to_try, comp_data)
        except Exception as exc:
            print(f"[generate_brief] Company news skipped due to error: {exc}")
            company_sec = {"id": COMPANY_SECTION[0], "name": COMPANY_SECTION[1], "items": []}
    else:
        company_sec = {"id": COMPANY_SECTION[0], "name": COMPANY_SECTION[1], "items": []}

    result["sections"] = normalized_sections + [company_sec]
    if padded_total:
        print(f"[generate_brief] Auto-backfilled {padded_total} items to guarantee 10 items per outlet.")

    sec_map = {s["id"]: s for s in result["sections"]}
    shortfalls = []
    counts = {f"{COMPANY_SECTION[0]} {COMPANY_SECTION[1]}": len(company_sec.get("items", []))}
    total_items = 0
    for sid, sname in OUTLET_ORDER:
        cnt = len(sec_map.get(sid, {}).get("items", []))
        counts[f"{sid} {sname}"] = cnt
        total_items += cnt
        if cnt < 10:
            shortfalls.append(f"{sid} {sname}: {cnt} 条")

    # 只要总条数 >= 50 即可发布正式网页，不因单个冷门媒体当天不足 10 条卡住发链
    is_published = total_items >= 50
    report_rel = f"reports/{issue_date_iso}.html"
    live_url = f"{site_base}/{report_rel}" if is_published else ""
    homepage_url = f"{site_base}/" if site_base else "https://carrie776.github.io/global-tech-brief/"
    html_content = build_html(meta, result, is_draft=not is_published, live_url=live_url)

    if is_published:
        Path("docs/reports").mkdir(parents=True, exist_ok=True)
        Path(f"docs/{report_rel}").write_text(html_content, encoding="utf-8")
        Path("docs/index.html").write_text(html_content, encoding="utf-8")
        html_path = f"docs/{report_rel}"
    else:
        html_path = f"data/{issue_date_iso}-internal.html"
        Path(html_path).write_text(html_content, encoding="utf-8")

    # 生成完整 Word (.docx) 报告：含全部 13 家媒体 × 10 条新闻 + 末尾在线选稿网页链接
    docx_filename = f"全球科技产业观察_{meta['issue_date_bj']}.docx"
    docx_path = Path("data") / docx_filename
    build_docx(meta, result, homepage_url=homepage_url, live_url=live_url, out_path=docx_path)

    status = {
        "issue_date_bj": meta["issue_date_bj"],
        "issue_date_la": issue_date_iso,
        "window": f"{meta['window_start_la']} ~ {meta['window_end_la']}",
        "published_to_homepage": is_published,
        "live_url": live_url,
        "homepage_url": homepage_url,
        "html_path": html_path,
        "docx_path": str(docx_path),
        "docx_filename": docx_filename,
        "total_items": total_items,
        "outlet_counts": counts,
        "shortfalls": shortfalls,
    }
    Path("data/latest_status.json").write_text(
        json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[generate_brief] Done. total_items={total_items}, published={is_published}, docx={docx_path}")


if __name__ == "__main__":
    main()

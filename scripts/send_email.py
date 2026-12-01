import json
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path


def main():
    gmail_user = os.environ["GMAIL_USER"]
    gmail_pass = os.environ["GMAIL_APP_PASSWORD"]
    gmail_to = os.getenv("GMAIL_TO", "").strip() or gmail_user

    status = json.loads(Path("data/latest_status.json").read_text(encoding="utf-8"))
    html_path = Path(status["html_path"])

    tag = "" if status["published_to_homepage"] else "[内部核验稿] "
    subject = f"{tag}【科技】全球科技产业观察 {status['issue_date_bj']}"

    body_parts = [f"【科技】全球科技产业观察 {status['issue_date_bj']}", ""]
    if status.get("live_url"):
        body_parts.append(f"今日选稿网页（点开勾选新闻，底部一键生成并复制微信文字版）：")
        body_parts.append(status["live_url"])
        body_parts.append("")
        if status.get("homepage_url"):
            body_parts.append(f"最新首页：{status['homepage_url']}")
            body_parts.append("")
    else:
        body_parts.append("本期有效新闻总量偏少，未覆盖正式首页，请查收附件 HTML。")
        body_parts.append("")

    body_parts.append(f"本期共收录 {status.get('total_items', 0)} 条新闻（覆盖区间：{status.get('window', '')}）。")
    counts = status.get("outlet_counts", {})
    if counts:
        summary_line = " | ".join(f"{k}: {v}" for k, v in counts.items())
        body_parts.append(summary_line)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = gmail_user
    msg["To"] = gmail_to
    msg.set_content("\n".join(body_parts), charset="utf-8")

    # 同步附上单文件 HTML，方便离线或微信内直接打开勾选
    msg.add_attachment(
        html_path.read_bytes(),
        maintype="text",
        subtype="html",
        filename=html_path.name if tag else f"全球科技产业观察_{status['issue_date_bj']}.html",
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(gmail_user, gmail_pass)
        smtp.send_message(msg)

    print(f"[send_email] Sent to {gmail_to}: {subject}")


if __name__ == "__main__":
    main()

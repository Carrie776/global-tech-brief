import base64
import json
import os
from pathlib import Path

import requests


def main():
    webhook_url = os.getenv("GDRIVE_WEBHOOK_URL", "").strip()
    webhook_secret = os.getenv("GDRIVE_WEBHOOK_SECRET", "").strip()
    if not webhook_url:
        raise RuntimeError(
            "Missing GDRIVE_WEBHOOK_URL secret. Please configure the Google Apps Script Web App URL in GitHub Secrets."
        )

    status = json.loads(Path("data/latest_status.json").read_text(encoding="utf-8"))
    docx_path = Path(status["docx_path"])
    filename = status.get("docx_filename") or docx_path.name
    raw_bytes = docx_path.read_bytes()

    payload = {
        "secret": webhook_secret,
        "filename": filename,
        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "contentBase64": base64.b64encode(raw_bytes).decode("ascii"),
    }

    resp = requests.post(webhook_url, json=payload, timeout=60, allow_redirects=True)
    resp.raise_for_status()

    try:
        data = resp.json()
    except Exception as exc:
        raise RuntimeError(f"Unexpected non-JSON response from GDrive webhook: {resp.text[:300]}") from exc

    if not data.get("ok"):
        raise RuntimeError(f"GDrive webhook returned error: {data}")

    print(
        f"[upload_gdrive] Uploaded {filename} ({len(raw_bytes)} bytes) -> "
        f"fileId={data.get('fileId')}, action={data.get('action')}, url={data.get('url')}"
    )


if __name__ == "__main__":
    main()

from __future__ import annotations

import json
import os
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import httpx

LIST_URL = "https://apss.ncue.edu.tw/sign_up/index.php"
STATE_FILE = "seen_events.json"
HEADERS = {"User-Agent": "NCUEPassportGitHubWatcher/1.0"}


def extract_badges_text(td) -> str:
    parts: list[str] = []
    for img in td.find_all("img"):
        for attr in ("alt", "title", "src"):
            v = (img.get(attr) or "").strip()
            if v:
                parts.append(v)
    txt = td.get_text(" ", strip=True)
    if txt:
        parts.append(txt)
    return " ".join(dict.fromkeys(parts))


def fetch_open_passport_events(max_pages: int = 10) -> list[dict]:
    found: list[dict] = []

    with httpx.Client(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
        for page in range(1, max_pages + 1):
            resp = client.get(LIST_URL, params={"keyword": "", "sort_item": 1, "page": page})
            resp.raise_for_status()
            resp.encoding = resp.apparent_encoding or "utf-8"

            soup = BeautifulSoup(resp.text, "html.parser")
            row_count = 0

            for tr in soup.select("table tr"):
                tds = tr.find_all("td")
                link = tr.find("a", href=True)
                if len(tds) < 7 or not link:
                    continue

                row_count += 1
                title = " ".join(tds[0].get_text(" ", strip=True).split())
                date_roc = " ".join(tds[1].get_text(" ", strip=True).split())
                target = tds[5].get_text(" ", strip=True) if len(tds) >= 8 else ""
                note_td = tds[6] if len(tds) >= 8 else tds[5]
                status = tds[-1].get_text(" ", strip=True)

                badge_text = extract_badges_text(note_td)
                has_passport = any(k in badge_text.lower() for k in ("通識護照", "passport"))
                is_open = "我要報名" in status

                if not (has_passport and is_open):
                    continue

                url = urljoin(LIST_URL, link["href"])
                key = f"{url}|{title}|{date_roc}"
                found.append(
                    {
                        "key": key,
                        "title": title,
                        "date": date_roc,
                        "target": target,
                        "status": status,
                        "url": url,
                    }
                )

            if row_count == 0 or not re.search(rf"[?&]page={page + 1}\b", resp.text):
                break

    return found


def send_ntfy(topic_url: str, title: str, message: str, click_url: str) -> None:
    if not topic_url:
        return
    headers = {
        "Title": title.encode("latin-1", "ignore") or "NCUE Passport",
        "Click": click_url,
    }
    with httpx.Client(timeout=15.0) as client:
        r = client.post(topic_url, content=message.encode("utf-8"), headers=headers)
        r.raise_for_status()


def main() -> None:
    topic_url = os.environ.get("NTFY_TOPIC_URL", "").strip()
    state_exists = os.path.exists(STATE_FILE)

    seen: set[str] = set()
    if state_exists:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            seen = set(json.load(f))

    events = fetch_open_passport_events()
    current_keys = {e["key"] for e in events}
    new_events = [e for e in events if e["key"] not in seen]

    if not state_exists:
        print(f"首次初始化：記錄 {len(current_keys)} 筆現有可報名通識護照活動，不補發舊通知。")
    else:
        for ev in new_events:
            body = f"{ev['date']}｜{ev['title']}\n{ev['url']}"
            print(f"NEW: {ev['title']} ({ev['date']})")
            send_ntfy(topic_url, "NCUE Passport Open", body, ev["url"])

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(current_keys), f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
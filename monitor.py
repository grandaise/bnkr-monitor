#!/usr/bin/env python3
"""반다이남코코리아몰 프리미엄 반다이 목록을 확인해서
품절 → 구매 가능으로 바뀐 상품, 새로 올라온 상품을 ntfy 로 알린다.

환경 변수
  NTFY_TOPIC   (필수) 알림 받을 ntfy 토픽 이름. 없으면 같은 폴더의 ntfy_topic.txt 를 읽는다
  NTFY_SERVER  (선택) 기본 https://ntfy.sh
  NTFY_TOKEN   (선택) 보호된 토픽을 쓸 때 액세스 토큰
  STATE_FILE   (선택) 기본 이 파일과 같은 폴더의 state.json
  TARGET_URL   (선택) 기본 https://www.bnkrmall.co.kr/premium/p_category.do
  DRY_RUN=1    (선택) 알림을 보내지 않고 내용만 출력

처음 실행할 때는 현재 목록을 저장만 하고 "모니터 시작" 알림 한 번만 보낸다.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs

import requests
from bs4 import BeautifulSoup

KST = timezone(timedelta(hours=9))
SITE = "https://www.bnkrmall.co.kr"
TARGET_URL = os.environ.get("TARGET_URL", f"{SITE}/premium/p_category.do")
HERE = Path(__file__).resolve().parent
STATE_FILE = Path(os.environ.get("STATE_FILE", HERE / "state.json"))
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip() or (
    (HERE / "ntfy_topic.txt").read_text(encoding="utf-8").strip() if (HERE / "ntfy_topic.txt").exists() else ""
)
NTFY_TOKEN = os.environ.get("NTFY_TOKEN", "").strip()
DRY_RUN = os.environ.get("DRY_RUN") == "1"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": f"{SITE}/",
}

# 목록의 상태 문구(예: "SOLD OUT", "일시품절", "판매종료")에 이 말이 있으면 품절로 본다.
SOLD_OUT_KEYWORDS = ("SOLD OUT", "SOLDOUT", "품절", "종료", "마감")
GNO_RE = re.compile(r"gno=(\d{4,})")
PAGE_LINK_RE = re.compile(r"pageLink\(\s*'?(\d+)'?\s*\)")
BG_URL_RE = re.compile(r"url\(['\"]?([^'\")]+)['\"]?\)")
PRICE_RE = re.compile(r"\d[\d,]*")
MAX_PAGES = 30
# 이만큼 연속으로 실패하면 한 번 경고 알림을 보낸다 (10분 간격이면 약 1시간).
FAIL_ALERT_THRESHOLD = 6


class Blocked(Exception):
    """사이트 방화벽(WAF)이 요청을 거절했다."""


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M")


def is_sold_out(status: str) -> bool:
    s = status.upper().replace(" ", "")
    return any(k.replace(" ", "") in s for k in SOLD_OUT_KEYWORDS)


def text_of(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


LAST_HTML = ""


def fetch(session: requests.Session, url: str) -> str:
    global LAST_HTML
    last: Exception | None = None
    for attempt in range(3):
        try:
            r = session.get(url, headers=HEADERS, timeout=25)
            body = r.text
            LAST_HTML = body
            if "Request Rejected" in body[:2000] or "requested URL was rejected" in body[:2000]:
                raise Blocked(f"방화벽 차단 (HTTP {r.status_code})")
            r.raise_for_status()
            return body
        except Blocked:
            raise
        except Exception as e:  # 네트워크 오류는 잠깐 쉬고 다시
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"페이지를 받지 못했습니다: {last}")


def page_url(base: str, page: int) -> str:
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}page={page}" if page > 1 else base


def parse_items(html: str, base_url: str) -> list[dict]:
    """목록 HTML 에서 상품을 꺼낸다.

    프리미엄 목록은 <div class="list"><a href="...gno=..."> 안에
    p.name(상품명), p.price(가격), div.info_area p.text(상태), div.area(이미지)가 있다.
    구조가 조금 바뀌어도 gno 링크만 있으면 잡히도록 넓게 찾는다.
    """
    soup = BeautifulSoup(html, "html.parser")
    items: dict[str, dict] = {}
    anchors = soup.select("div.list a[href]") or soup.select("a[href*='gno=']")
    for a in anchors:
        href = a.get("href", "")
        onclick = a.get("onclick", "")
        m = GNO_RE.search(href) or GNO_RE.search(onclick)
        if not m:
            continue
        gno = m.group(1)
        name = text_of(a.select_one("p.name")) or text_of(a.select_one(".name")) or a.get("title", "") or text_of(a)
        if not name:
            continue
        status = (
            text_of(a.select_one("div.info_area p.text"))
            or text_of(a.select_one(".info_area"))
            or text_of(a.select_one(".thumb-dim"))
            or text_of(a.select_one(".soldout, .sold_out, .soldOut"))
        )
        price_txt = text_of(a.select_one("p.price")) or text_of(a.select_one(".price"))
        pm = PRICE_RE.search(price_txt)
        img = ""
        area = a.select_one("div.area[style], .img_box[style], [style*='background']")
        if area and (bm := BG_URL_RE.search(area.get("style", ""))):
            img = bm.group(1)
        elif (im := a.select_one("img[src]")) is not None:
            img = im.get("src", "")
        if img.startswith("//"):
            img = "https:" + img
        link = urljoin(base_url, href) if href and not href.lower().startswith("javascript") else f"{SITE}/goods/detail.do?gno={gno}"
        if gno in items:  # 같은 상품이 두 번 나오면 정보가 더 많은 쪽을 남긴다
            continue
        items[gno] = {
            "gno": gno,
            "name": re.sub(r"\s+", " ", name).strip(),
            "status": status,
            "sold_out": is_sold_out(status),
            "price": int(pm.group(0).replace(",", "")) if pm else None,
            "url": link,
            "image": img,
        }
    return list(items.values())


def scrape() -> list[dict]:
    session = requests.Session()
    first = fetch(session, TARGET_URL)
    items = parse_items(first, TARGET_URL)
    pages = [int(p) for p in PAGE_LINK_RE.findall(first)]
    last_page = min(max(pages, default=1), MAX_PAGES)
    seen = {i["gno"] for i in items}
    for p in range(2, last_page + 1):
        time.sleep(1.5)
        more = [i for i in parse_items(fetch(session, page_url(TARGET_URL, p)), TARGET_URL) if i["gno"] not in seen]
        if not more:
            break
        seen.update(i["gno"] for i in more)
        items.extend(more)
    return items


def notify(title: str, message: str, *, click: str | None = None, image: str | None = None,
           tags: list[str] | None = None, priority: int = 3) -> None:
    payload = {"topic": NTFY_TOPIC, "title": title, "message": message, "priority": priority}
    if click:
        payload["click"] = click
    if image:
        payload["attach"] = image
    if tags:
        payload["tags"] = tags
    if DRY_RUN or not NTFY_TOPIC:
        print("[알림]", json.dumps(payload, ensure_ascii=False))
        return
    headers = {"Authorization": f"Bearer {NTFY_TOKEN}"} if NTFY_TOKEN else {}
    r = requests.post(NTFY_SERVER, json=payload, headers=headers, timeout=20)
    r.raise_for_status()
    time.sleep(0.5)


def fmt_price(p: int | None) -> str:
    return f"{p:,}원" if p else ""


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    if not NTFY_TOPIC and not DRY_RUN:
        print("NTFY_TOPIC 환경 변수가 없습니다.", file=sys.stderr)
        return 2

    state = load_state()
    old: dict[str, dict] = state.get("items", {})
    fails = int(state.get("consecutive_failures", 0))

    try:
        items = scrape()
        if not items:
            raise RuntimeError("목록에서 상품을 하나도 찾지 못했습니다 (페이지 구조가 바뀌었을 수 있음)"
                               f" | 페이지 앞부분: {re.sub(r'\s+', ' ', LAST_HTML[:300])}")
    except Exception as e:
        fails += 1
        print(f"실패 {fails}회 연속: {e}", file=sys.stderr)
        state["consecutive_failures"] = fails
        state["last_error"] = f"{now_kst()} {type(e).__name__}: {e}"[:500]
        if fails == FAIL_ALERT_THRESHOLD:
            notify("⚠️ 반다이몰 모니터 오류", f"{fails}회 연속으로 목록을 확인하지 못했습니다.\n{e}",
                   click=TARGET_URL, tags=["warning"], priority=4)
        save_state(state)
        return 1

    if fails >= FAIL_ALERT_THRESHOLD:
        notify("✅ 반다이몰 모니터 복구", "다시 목록을 확인하고 있습니다.", tags=["white_check_mark"], priority=2)

    first_run = not old
    new_items, restocked = [], []
    current: dict[str, dict] = {}
    for it in items:
        prev = old.get(it["gno"])
        rec = {k: it[k] for k in ("name", "status", "sold_out", "price", "url", "image")}
        rec["first_seen"] = prev.get("first_seen") if prev else now_kst()
        current[it["gno"]] = rec
        if first_run:
            continue
        if prev is None:
            new_items.append(it)
        elif prev.get("sold_out") and not it["sold_out"]:
            restocked.append(it)

    # 목록에서 잠깐 빠졌다 돌아온 상품을 신상품으로 다시 알리지 않도록, 사라진 상품도 30일은 기억한다.
    cutoff = (datetime.now(KST) - timedelta(days=30)).strftime("%Y-%m-%d %H:%M")
    for gno, rec in old.items():
        if gno not in current:
            rec.setdefault("gone_since", now_kst())
            if rec["gone_since"] >= cutoff:
                current[gno] = rec
        else:
            current[gno].pop("gone_since", None)

    if first_run:
        notify("🔔 반다이몰 모니터 시작",
               f"프리미엄 반다이 상품 {len(items)}개를 지켜보고 있습니다. "
               "재입고되거나 새 상품이 올라오면 알려드릴게요.", click=TARGET_URL, tags=["bell"], priority=2)

    for it in restocked:
        notify(f"🟢 재입고: {it['name']}",
               " · ".join(x for x in (it["status"] or "구매 가능", fmt_price(it["price"])) if x),
               click=it["url"], image=it["image"] or None, tags=["green_circle"], priority=5)
    for it in new_items:
        notify(f"🆕 신상품: {it['name']}",
               " · ".join(x for x in (it["status"], fmt_price(it["price"])) if x) or "새로 등록됨",
               click=it["url"], image=it["image"] or None, tags=["new"], priority=4)

    print(f"{now_kst()} 상품 {len(items)}개, 신상품 {len(new_items)}개, 재입고 {len(restocked)}개")

    # 상태가 그대로면 파일을 건드리지 않아서 불필요한 커밋을 만들지 않는다.
    # 다만 GitHub 가 60일 동안 커밋이 없는 저장소의 예약 실행을 끄기 때문에, 달이 바뀌면 한 번 기록한다.
    new_state = {"items": current, "consecutive_failures": 0, "heartbeat": datetime.now(KST).strftime("%Y-%m")}
    if new_state != {"items": old, "consecutive_failures": fails, "heartbeat": state.get("heartbeat")}:
        save_state(new_state)
    return 0


if __name__ == "__main__":
    sys.exit(main())

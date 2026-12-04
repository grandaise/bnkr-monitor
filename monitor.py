#!/usr/bin/env python3
"""반다이남코코리아몰 상품 목록 여러 개를 확인해서
품절 → 구매 가능으로 바뀐 상품(과 프리미엄 반다이의 새 상품)을 ntfy 로 알린다.

지켜보는 목록은 아래 TARGETS 에 있다.
  premium : 프리미엄 반다이에서 RG·HG 등급만. 재입고 + 신상품 알림
  rg      : 건프라 카테고리에서 RG 필터(chkbrand=181)만. 재입고(판매중으로 바뀜) 알림

환경 변수
  NTFY_TOPIC   (필수) 알림 받을 ntfy 토픽 이름. 없으면 같은 폴더의 ntfy_topic.txt 를 읽는다
  NTFY_SERVER  (선택) 기본 https://ntfy.sh
  NTFY_TOKEN   (선택) 보호된 토픽을 쓸 때 액세스 토큰
  STATE_FILE   (선택) 기본 이 파일과 같은 폴더의 state.json
  DRY_RUN=1    (선택) 알림을 보내지 않고 내용만 출력

목록마다 처음 확인할 때는 현재 상태를 저장만 하고 알림을 보내지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

KST = timezone(timedelta(hours=9))
SITE = "https://www.bnkrmall.co.kr"

# key: state.json 에 저장할 이름, label: 알림에 붙는 이름, new_items: 처음 보는 상품도 알릴지
# grades: 이 등급으로 시작하는 상품명만 알린다 (없으면 전부). 상태는 전부 저장한다.
TARGETS = [
    {
        "key": "premium",
        "label": "프리미엄 반다이",
        "url": f"{SITE}/premium/p_category.do",
        "new_items": True,
        "grades": ["RG", "HG"],
    },
    {
        "key": "rg",
        "label": "건프라 RG",
        "url": (
            f"{SITE}/goods/category.do?cate=1576&pview=&psort=&cateName=%EA%B1%B4%ED%94%84%EB%9D%BC&page=1"
            "&sale=&soldout=Y&reserved=&rowprice=&highprice=&chkbrand=181&chkseries=&brandIdx=&seriesIdx="
            "&drawCnt=0&drawIdx=&brandCnt=26&seriesCnt=63&realdrawCnt=0&age=&etc=&endGoods=Y&soon="
        ),
        "new_items": False,
        # 카테고리 필터가 다른 제품을 섞어 보여 줄 때를 대비해 상품명으로도 한 번 더 거른다.
        "grades": ["RG"],
    },
]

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
# 목록에서 빠진 상품을 이 기간 동안 기억한다.
FORGET_AFTER = timedelta(days=30)

LAST_HTML = ""


class Blocked(Exception):
    """사이트 방화벽(WAF)이 요청을 거절했다."""


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M")


def is_sold_out(status: str) -> bool:
    s = status.upper().replace(" ", "")
    return any(k.replace(" ", "") in s for k in SOLD_OUT_KEYWORDS)


def text_of(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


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
    u = urlparse(base)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "page"]
    if page > 1 or "page=" in u.query:
        q.append(("page", str(page)))
    return urlunparse(u._replace(query=urlencode(q)))


def _image(el) -> str:
    img = ""
    styled = el.select_one("div.area[style], .img_box[style], [style*='background']")
    if styled and (bm := BG_URL_RE.search(styled.get("style", ""))):
        img = bm.group(1)
    elif (im := el.select_one("img[src]")) is not None:
        img = im.get("src", "")
    return "https:" + img if img.startswith("//") else img


def parse_items(html: str, base_url: str) -> list[dict]:
    """목록 HTML 에서 상품을 꺼낸다.

    프리미엄 목록: <div class="list"><a href="...gno=..."> 안에 p.name, p.price, div.info_area p.text, div.area
    카테고리 목록: <div class="product-wrap"><li> 안에 a(gno 링크), h5(이름), div.price, div.thumb-dim(상태), div.img_box
    구조가 조금 바뀌어도 gno 링크만 있으면 잡히도록, 상품 하나를 감싸는 요소를 넓게 찾는다.
    """
    soup = BeautifulSoup(html, "html.parser")
    boxes = soup.select("div.product-wrap li") or soup.select("div.list a[href]")
    if not boxes:
        boxes = [a.find_parent("li") or a for a in soup.select("a[href*='gno=']")]

    items: dict[str, dict] = {}
    for box in boxes:
        links = [box] if box.name == "a" else box.select("a[href], a[onclick]")
        gno, href = None, ""
        for a in links:
            m = GNO_RE.search(a.get("href", "")) or GNO_RE.search(a.get("onclick", ""))
            if m:
                gno, href = m.group(1), a.get("href", "")
                break
        if not gno or gno in items:
            continue
        name = (
            text_of(box.select_one("p.name")) or text_of(box.select_one("h5"))
            or text_of(box.select_one(".name")) or box.get("title", "") or text_of(box)
        )
        if not name:
            continue
        status = (
            text_of(box.select_one("div.info_area p.text"))
            or text_of(box.select_one(".thumb-dim"))
            or text_of(box.select_one(".info_area"))
            or text_of(box.select_one(".soldout, .sold_out, .soldOut"))
        )
        pm = PRICE_RE.search(text_of(box.select_one("p.price")) or text_of(box.select_one(".price")))
        link = urljoin(base_url, href) if href and not href.lower().startswith("javascript") \
            else f"{SITE}/goods/detail.do?gno={gno}"
        items[gno] = {
            "gno": gno,
            "name": re.sub(r"\s+", " ", name).strip(),
            "status": status,
            "sold_out": is_sold_out(status),
            "price": int(pm.group(0).replace(",", "")) if pm else None,
            "url": link,
            "image": _image(box),
        }
    return list(items.values())


def scrape(session: requests.Session, url: str) -> list[dict]:
    first = fetch(session, url)
    items = parse_items(first, url)
    last_page = min(max((int(p) for p in PAGE_LINK_RE.findall(first)), default=1), MAX_PAGES)
    seen = {i["gno"] for i in items}
    for p in range(2, last_page + 1):
        time.sleep(1.5)
        more = [i for i in parse_items(fetch(session, page_url(url, p)), url) if i["gno"] not in seen]
        if not more:
            break
        seen.update(i["gno"] for i in more)
        items.extend(more)
    if not items:
        snippet = re.sub(r"\s+", " ", LAST_HTML[:300])
        raise RuntimeError(f"목록에서 상품을 하나도 찾지 못했습니다 (페이지 구조가 바뀌었을 수 있음) | 페이지 앞부분: {snippet}")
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
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    else:
        state = {}
    # 예전 형식(프리미엄 목록 하나만 items 에 저장)을 옮긴다.
    if "items" in state:
        state.setdefault("targets", {})["premium"] = {"items": state.pop("items")}
    state.setdefault("targets", {})
    return state


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def grade_ok(target: dict, name: str) -> bool:
    """상품명 맨 앞 등급 표기로 거른다. "HG 지라인 ...", "HGUC ...", "[프리미엄 반다이] RG ..." 모두 잡는다."""
    grades = target.get("grades")
    if not grades:
        return True
    n = re.sub(r"^(\[[^\]]*\]\s*)+", "", name.strip()).upper()
    return any(re.match(rf"{g.upper()}[A-Z]*(?![A-Z0-9/])", n) for g in grades)


def diff_target(target: dict, old: dict[str, dict], items: list[dict]):
    """새 상태와 알릴 상품(재입고, 신상품)을 돌려준다."""
    first_run = not old
    now = now_kst()
    new_items, restocked = [], []
    current: dict[str, dict] = {}
    for it in items:
        prev = old.get(it["gno"])
        rec = {k: it[k] for k in ("name", "status", "sold_out", "price", "url", "image")}
        rec["first_seen"] = prev.get("first_seen", now) if prev else now
        current[it["gno"]] = rec
        if first_run:
            continue
        if prev is None:
            if target["new_items"]:
                new_items.append(it)
            elif not it["sold_out"]:
                # 카테고리 목록은 품절 상품을 숨길 수 있어서, 처음 보는 판매중 상품도 '판매중으로 바뀜'으로 본다.
                restocked.append(it)
        elif prev.get("sold_out") and not it["sold_out"]:
            restocked.append(it)

    # 목록에서 빠진 상품은 품절로 보고 30일 동안 기억한다.
    # 그래야 품절이라 숨겨졌다가 다시 나타날 때 재입고로 알리고, 신상품으로 잘못 알리지 않는다.
    cutoff = (datetime.now(KST) - FORGET_AFTER).strftime("%Y-%m-%d %H:%M")
    for gno, rec in old.items():
        if gno in current:
            continue
        rec = dict(rec)
        rec.setdefault("gone_since", now)
        rec["sold_out"] = True
        if rec["gone_since"] >= cutoff:
            current[gno] = rec
    new_items = [i for i in new_items if grade_ok(target, i["name"])]
    restocked = [i for i in restocked if grade_ok(target, i["name"])]
    return current, new_items, restocked, first_run


def main() -> int:
    if not NTFY_TOPIC and not DRY_RUN:
        print("NTFY_TOPIC 환경 변수가 없습니다.", file=sys.stderr)
        return 2

    state = load_state()
    fails = int(state.get("consecutive_failures", 0))
    session = requests.Session()

    results = {}
    errors = []
    for t in TARGETS:
        try:
            results[t["key"]] = scrape(session, t["url"])
        except Exception as e:
            errors.append(f"[{t['label']}] {type(e).__name__}: {e}")
            if isinstance(e, Blocked):
                break  # 차단되면 다른 목록도 막히니 더 두드리지 않는다
        time.sleep(1.5)

    if errors:
        fails += 1
        msg = " / ".join(errors)
        print(f"실패 {fails}회 연속: {msg}", file=sys.stderr)
        state["consecutive_failures"] = fails
        state["last_error"] = f"{now_kst()} {msg}"[:500]
        if fails == FAIL_ALERT_THRESHOLD:
            notify("⚠️ 반다이몰 모니터 오류", f"{fails}회 연속으로 목록을 확인하지 못했습니다.\n{msg[:300]}",
                   click=TARGETS[0]["url"], tags=["warning"], priority=4)
    else:
        if fails >= FAIL_ALERT_THRESHOLD:
            notify("✅ 반다이몰 모니터 복구", "다시 목록을 확인하고 있습니다.", tags=["white_check_mark"], priority=2)
        state["consecutive_failures"] = 0
        state.pop("last_error", None)

    started = []
    summary = []
    for t in TARGETS:
        if t["key"] not in results:
            continue
        items = results[t["key"]]
        old = state["targets"].get(t["key"], {}).get("items", {})
        current, new_items, restocked, first_run = diff_target(t, old, items)
        state["targets"][t["key"]] = {"items": current}
        if first_run:
            started.append(f"{t['label']} {len(items)}개")
        for it in restocked:
            notify(f"🟢 재입고: {it['name']}",
                   " · ".join(x for x in (t["label"], it["status"] or "판매중", fmt_price(it["price"])) if x),
                   click=it["url"], image=it["image"] or None, tags=["green_circle"], priority=5)
        for it in new_items:
            notify(f"🆕 신상품: {it['name']}",
                   " · ".join(x for x in (t["label"], it["status"], fmt_price(it["price"])) if x),
                   click=it["url"], image=it["image"] or None, tags=["new"], priority=4)
        summary.append(f"{t['label']} {len(items)}개(신상품 {len(new_items)}, 재입고 {len(restocked)})")

    if started:
        notify("🔔 반다이몰 모니터 시작",
               "지켜보기 시작한 목록: " + ", ".join(started) + ". 재입고되거나 새 상품이 올라오면 알려드릴게요.",
               click=TARGETS[0]["url"], tags=["bell"], priority=2)

    print(now_kst(), " / ".join(summary) or "확인한 목록 없음")

    # 상태가 그대로면 파일을 건드리지 않는다. 달이 바뀌면 한 번 기록한다.
    state["heartbeat"] = datetime.now(KST).strftime("%Y-%m")
    before = STATE_FILE.read_text(encoding="utf-8") if STATE_FILE.exists() else ""
    after = json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if before != after:
        save_state(state)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

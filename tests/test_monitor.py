"""사이트 구조를 흉내 낸 HTML 로 비교 로직을 확인한다.  python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def prem(gno, name, status, price):
    return f"""
    <a href="/goods/detail.do?gno={gno}">
      <div class="area" style="background-image:url('//cdn.bnkrmall.co.kr/goods/{gno}.jpg')"></div>
      <div class="info_area"><p class="text">{status}</p></div>
      <div class="text_box"><p class="name">{name}</p><p class="price">{price:,}원</p></div>
    </a>"""


def cat(gno, name, status, price):
    dim = f'<div class="thumb-dim">{status}</div>' if status else ""
    return f"""
    <li><a href="/goods/detail.do?gno={gno}&cate=1576">
          <div class="img_box" style="background-image:url(//cdn.bnkrmall.co.kr/g/{gno}.jpg)">{dim}</div></a>
        <div class="info"><h5>{name}</h5><div class="price">{price:,}원</div></div></li>"""


def prem_page(*items):
    return f"<html><body><div class='list'>{''.join(items)}</div></body></html>"


def cat_page(*items, pages=1):
    links = "".join(f"<a href=\"javascript:pageLink('{i}');\">{i}</a>" for i in range(1, pages + 1))
    return f"<html><body><div class='product-wrap'><ul>{''.join(items)}</ul></div>{links}</body></html>"


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ.update(STATE_FILE=str(Path(self.tmp.name) / "state.json"), DRY_RUN="1", NTFY_TOPIC="t")
        import importlib, monitor
        self.m = importlib.reload(monitor)
        self.m.time.sleep = lambda s: None
        self.sent = []
        self.m.notify = lambda title, message, **kw: self.sent.append(title)
        self.prem = prem_page(prem(1000, "HG 기본", "구매진행중", 1000))
        self.cat = {1: cat_page(cat(5000, "RG 기본", "", 30000))}

    def run_once(self):
        def fake(session, url):
            if "p_category" in url:
                return self.prem
            page = int(dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&")).get("page", "1"))
            return self.cat.get(page, cat_page())
        with mock.patch.object(self.m, "fetch", side_effect=fake):
            return self.m.main()

    def test_parse_premium(self):
        items = self.m.parse_items(prem_page(prem(111111, "HG 테스트", "SOLD OUT", 31200)), self.m.SITE + "/x")
        self.assertEqual(items[0]["gno"], "111111")
        self.assertEqual(items[0]["price"], 31200)
        self.assertTrue(items[0]["sold_out"])
        self.assertEqual(items[0]["image"], "https://cdn.bnkrmall.co.kr/goods/111111.jpg")
        self.assertEqual(items[0]["url"], "https://www.bnkrmall.co.kr/goods/detail.do?gno=111111")

    def test_parse_category(self):
        items = self.m.parse_items(cat_page(cat(222222, "RG 뉴건담", "일시품절", 59000), cat(333333, "RG 자쿠", "", 30000)),
                                   self.m.SITE + "/goods/category.do")
        self.assertEqual([(i["gno"], i["name"], i["sold_out"], i["price"]) for i in items],
                         [("222222", "RG 뉴건담", True, 59000), ("333333", "RG 자쿠", False, 30000)])

    def test_page_url(self):
        u = self.m.TARGETS[1]["url"]
        self.assertIn("page=3", self.m.page_url(u, 3))
        self.assertEqual(self.m.page_url(u, 3).count("page="), 1)
        self.assertIn("chkbrand=181", self.m.page_url(u, 3))

    def test_premium_flow(self):
        a_out = prem(111111, "MG 에이", "SOLD OUT", 50000)
        b = prem(222222, "RG 비", "구매진행중", 40000)
        self.prem = prem_page(a_out, b)
        self.assertEqual(self.run_once(), 0)
        self.assertEqual(self.sent, ["🔔 반다이몰 모니터 시작"])
        self.sent.clear()
        self.run_once()
        self.assertEqual(self.sent, [])
        self.prem = prem_page(prem(111111, "MG 에이", "구매진행중", 50000), b, prem(333333, "PG 씨", "예약구매", 300000),
                              prem(444444, "HGUC 디", "예약구매", 20000))
        self.run_once()
        # 프리미엄은 RG·HG 만 알린다: MG 재입고, PG 신상품은 조용히 저장만
        self.assertEqual(self.sent, ["🆕 신상품: HGUC 디"])
        self.sent.clear()
        self.prem = prem_page(prem(111111, "MG 에이", "구매진행중", 50000), prem(222222, "RG 비", "SOLD OUT", 40000))
        self.run_once()
        self.prem = prem_page(prem(222222, "RG 비", "구매진행중", 40000))
        self.run_once()
        self.assertEqual(self.sent, ["🟢 재입고: RG 비"])

    def test_category_flow(self):
        self.cat = {1: cat_page(cat(7001, "RG 일", "품절", 1), cat(7002, "RG 이", "", 1), pages=2),
                    2: cat_page(cat(7003, "RG 삼", "SOLD OUT", 1), pages=2)}
        self.run_once()
        self.sent.clear()
        # 2페이지 상품이 판매중으로 바뀜
        self.cat[2] = cat_page(cat(7003, "RG 삼", "", 1), pages=2)
        self.run_once()
        self.assertEqual(self.sent, ["🟢 재입고: RG 삼"])
        # 판매중이던 상품이 목록에서 빠졌다가(품절로 숨김) 다시 나타나면 재입고
        self.sent.clear()
        self.cat[1] = cat_page(cat(7001, "RG 일", "품절", 1), pages=2)
        self.run_once()
        self.assertEqual(self.sent, [])
        self.cat[1] = cat_page(cat(7001, "RG 일", "품절", 1), cat(7002, "RG 이", "", 1), pages=2)
        self.run_once()
        self.assertEqual(self.sent, ["🟢 재입고: RG 이"])
        # 처음 보는 품절 상품은 알리지 않고, 처음 보는 판매중 상품은 알린다
        self.sent.clear()
        self.cat[2] = cat_page(cat(7003, "RG 삼", "", 1), cat(7004, "RG 사", "품절", 1), cat(7005, "RG 오", "", 1), pages=2)
        self.run_once()
        self.assertEqual(self.sent, ["🟢 재입고: RG 오"])

    def test_migrate_old_state(self):
        Path(os.environ["STATE_FILE"]).write_text(json.dumps({"items": {"1000": {
            "name": "HG 기본", "status": "SOLD OUT", "sold_out": True, "price": 1000, "url": "u", "image": ""}}}))
        self.run_once()
        # 프리미엄은 예전 상태를 이어받아 재입고 알림, RG 는 처음이라 시작 알림만
        self.assertEqual(self.sent, ["🟢 재입고: HG 기본", "🔔 반다이몰 모니터 시작"])

    def test_block_alert(self):
        self.run_once()
        self.sent.clear()
        with mock.patch.object(self.m, "fetch", side_effect=self.m.Blocked("차단")):
            for _ in range(self.m.FAIL_ALERT_THRESHOLD + 2):
                self.assertEqual(self.m.main(), 1)
        self.assertEqual(self.sent, ["⚠️ 반다이몰 모니터 오류"])
        self.run_once()
        self.assertEqual(self.sent[-1], "✅ 반다이몰 모니터 복구")
        state = json.loads(Path(os.environ["STATE_FILE"]).read_text())
        self.assertEqual(state["consecutive_failures"], 0)
        self.assertNotIn("last_error", state)


if __name__ == "__main__":
    unittest.main()

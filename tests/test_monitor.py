"""사이트 구조를 흉내 낸 HTML 로 비교 로직을 확인한다.  python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def item(gno, name, status, price):
    return f"""
    <a href="/goods/detail.do?gno={gno}">
      <div class="area" style="background-image:url('//cdn.bnkrmall.co.kr/goods/{gno}.jpg')"></div>
      <div class="info_area"><p class="text">{status}</p></div>
      <div class="text_box"><p class="name">{name}</p><p class="price">{price:,}원</p></div>
    </a>"""


def page(*items):
    return f"<html><body><div class='list'>{''.join(items)}</div></body></html>"


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ.update(STATE_FILE=str(Path(self.tmp.name) / "state.json"), DRY_RUN="1", NTFY_TOPIC="t")
        import importlib, monitor
        self.m = importlib.reload(monitor)
        self.sent = []
        self.m.notify = lambda title, message, **kw: self.sent.append(title)

    def run_with(self, html):
        with mock.patch.object(self.m, "fetch", return_value=html):
            return self.m.main()

    def test_parse(self):
        items = self.m.parse_items(page(item(111111, "HG 테스트", "SOLD OUT", 31200)), self.m.TARGET_URL)
        self.assertEqual(items[0]["gno"], "111111")
        self.assertEqual(items[0]["price"], 31200)
        self.assertTrue(items[0]["sold_out"])
        self.assertEqual(items[0]["image"], "https://cdn.bnkrmall.co.kr/goods/111111.jpg")
        self.assertEqual(items[0]["url"], "https://www.bnkrmall.co.kr/goods/detail.do?gno=111111")

    def test_flow(self):
        a_out = item(111111, "MG 에이", "SOLD OUT", 50000)
        b = item(222222, "RG 비", "구매진행중", 40000)
        self.assertEqual(self.run_with(page(a_out, b)), 0)
        self.assertEqual(self.sent, ["🔔 반다이몰 모니터 시작"])

        self.sent.clear()
        self.run_with(page(a_out, b))
        self.assertEqual(self.sent, [])

        a_in = item(111111, "MG 에이", "구매진행중", 50000)
        c = item(333333, "PG 씨", "예약구매", 300000)
        self.run_with(page(a_in, b, c))
        self.assertEqual(self.sent, ["🟢 재입고: MG 에이", "🆕 신상품: PG 씨"])

        # 품절로 돌아갔다가 목록에서 잠깐 빠져도 다시 신상품으로 알리지 않는다
        self.sent.clear()
        self.run_with(page(b, c))
        self.run_with(page(a_in, b, c))
        self.assertEqual(self.sent, [])

    def test_block_alert(self):
        self.run_with(page(item(1111, "HG x", "구매진행중", 1000)))
        self.sent.clear()
        with mock.patch.object(self.m, "fetch", side_effect=self.m.Blocked("차단")):
            for _ in range(self.m.FAIL_ALERT_THRESHOLD + 2):
                self.assertEqual(self.m.main(), 1)
        self.assertEqual(self.sent, ["⚠️ 반다이몰 모니터 오류"])
        self.run_with(page(item(1111, "HG x", "구매진행중", 1000)))
        self.assertEqual(self.sent[-1], "✅ 반다이몰 모니터 복구")
        state = json.loads(Path(os.environ["STATE_FILE"]).read_text())
        self.assertEqual(state["consecutive_failures"], 0)


if __name__ == "__main__":
    unittest.main()

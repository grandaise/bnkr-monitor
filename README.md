# 반다이몰 재입고·신상품 알림

반다이남코코리아몰 목록을 주기적으로 확인해서 휴대폰 [ntfy](https://ntfy.sh) 앱으로 푸시를 보냅니다.

| 목록 | 알림 |
|---|---|
| [프리미엄 반다이](https://www.bnkrmall.co.kr/premium/p_category.do), RG·HG 등급만 (HGUC·HGCE 등 포함) | 🟢 재입고, 🆕 신상품 |
| 건프라 카테고리, RG 필터 (`chkbrand=181`) | 🟢 재입고 (품절 → 판매중) |

- 🟢 **재입고**: 품절(SOLD OUT·품절·판매종료)이던 상품이 구매 가능 상태로 바뀜. 품절이라 목록에서 숨겨졌다가 다시 나타난 상품도 포함
- 🆕 **신상품**: 프리미엄 목록에 처음 보는 상품이 올라옴

목록을 더하거나 빼려면 `monitor.py` 맨 위의 `TARGETS` 를 고치면 됩니다.

알림을 누르면 해당 상품 페이지가 열리고, 상품 이미지도 함께 붙습니다.

## 1. 휴대폰 준비

1. App Store / Play 스토어에서 **ntfy** 설치
2. 앱에서 `+` → 토픽 이름 입력 → 구독
   - 토픽은 이름만 알면 누구나 구독할 수 있으니 `bnkr-` 뒤에 무작위 글자를 붙인 것처럼 추측하기 어려운 이름을 쓰세요.

## 2. 집 PC 에서 돌리기

> GitHub Actions 같은 해외 서버에서는 쇼핑몰 방화벽이 접속을 막습니다(2026-11 확인). 한국 집 인터넷에서 돌려야 합니다.

**안드로이드 폰 (Termux)**: 안 쓰는 폰을 충전기에 꽂아 와이파이에 연결해 두고 돌립니다.

1. [F-Droid](https://f-droid.org/packages/com.termux/) 에서 **Termux** 설치 (Play 스토어 판은 오래돼서 안 됩니다)
2. 폰을 다시 켰을 때 자동으로 시작하려면 F-Droid 에서 **Termux:Boot** 도 설치하고 한 번 열어 두기
3. Termux 를 열고 아래 한 줄 붙여 넣기 → 토픽 이름 입력

```bash
curl -fsSL https://raw.githubusercontent.com/grandaise/bnkr-monitor/main/android/install.sh | bash
```

4. 설정 → 앱 → Termux → 배터리 → **제한 없음(최적화 안 함)** 으로 바꾸기

업데이트: `curl -fsSL https://raw.githubusercontent.com/grandaise/bnkr-monitor/main/monitor.py -o ~/bnkr-monitor/monitor.py` (다음 확인부터 바로 적용)

확인 기록: `tail ~/bnkr-monitor/monitor.log` · 끄기: `pkill -f bnkr-monitor/loop; termux-wake-unlock`

**Windows**: PowerShell 을 열고 아래 한 줄을 붙여 넣으세요. Python 이 없으면 함께 설치하고,
토픽 이름을 물어본 뒤 작업 스케줄러에 10분 간격으로 등록하고 바로 한 번 확인합니다.

```powershell
irm https://raw.githubusercontent.com/grandaise/bnkr-monitor/main/windows/install.ps1 | iex
```

끄기: `Unregister-ScheduledTask -TaskName bnkr-monitor -Confirm:$false`

**macOS / Linux** (`crontab -e`):

```
*/10 * * * * cd ~/bnkr-monitor && NTFY_TOPIC=토픽이름 /usr/bin/python3 monitor.py >> monitor.log 2>&1
```

토픽은 환경 변수 `NTFY_TOPIC` 대신 같은 폴더의 `ntfy_topic.txt` 에 적어 둬도 됩니다.
PC 가 꺼져 있거나 잠자기 중일 때는 확인하지 않습니다.

## 직접 실행해 보기

```bash
DRY_RUN=1 python monitor.py     # 알림 대신 화면에 출력
python -m unittest discover tests
```

처음 실행 때는 현재 목록을 저장만 하고 "모니터 시작" 알림 한 번만 보냅니다.
목록에서 잠깐 빠졌다 돌아온 상품은 30일 동안 기억해서 신상품으로 다시 알리지 않습니다.

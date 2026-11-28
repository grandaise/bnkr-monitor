# 반다이몰 재입고·신상품 알림

[반다이남코코리아몰 프리미엄 반다이 목록](https://www.bnkrmall.co.kr/premium/p_category.do)을 주기적으로 확인해서
아래 두 가지가 생기면 휴대폰 [ntfy](https://ntfy.sh) 앱으로 푸시를 보냅니다.

- 🟢 **재입고**: 목록에서 품절(SOLD OUT·품절·판매종료)이던 상품이 구매 가능 상태로 바뀜
- 🆕 **신상품**: 목록에 처음 보는 상품이 올라옴

알림을 누르면 해당 상품 페이지가 열리고, 상품 이미지도 함께 붙습니다.

## 1. 휴대폰 준비

1. App Store / Play 스토어에서 **ntfy** 설치
2. 앱에서 `+` → 토픽 이름 입력 → 구독
   - 토픽은 이름만 알면 누구나 구독할 수 있으니 `bnkr-` 뒤에 무작위 글자를 붙인 것처럼 추측하기 어려운 이름을 쓰세요.

## 2-A. GitHub Actions 로 돌리기 (PC 필요 없음)

1. 이 폴더를 GitHub 저장소로 올립니다.
2. 저장소 **Settings → Secrets and variables → Actions → New repository secret**
   - `NTFY_TOPIC` = 위에서 정한 토픽 이름
3. **Actions** 탭 → "반다이몰 재고 확인" → **Run workflow** 로 한 번 실행
   - 휴대폰에 "🔔 반다이몰 모니터 시작" 알림이 오면 성공입니다.
4. 이후 10분마다 자동으로 확인하고, 바뀐 상태는 `state.json` 으로 커밋됩니다.

간격 바꾸기: `.github/workflows/monitor.yml` 의 `cron`.
비공개 저장소는 Actions 무료 시간이 한 달 2,000분이라 30분 간격이 안전하고, 공개 저장소는 제한이 없어 `*/10` 정도로 줄여도 됩니다.
(토픽은 Secret 이라 공개 저장소여도 드러나지 않습니다.)

> ⚠️ 이 쇼핑몰은 방화벽이 자동 접속을 막는 경우가 있습니다. 해외 서버(GitHub Actions)에서 막히면
> 6번 연속 실패 시 "⚠️ 반다이몰 모니터 오류" 알림이 한 번 옵니다. 그때는 2-B 방법을 쓰세요.

## 2-B. 내 PC 에서 돌리기

Python 3.10 이상이 필요합니다.

```bash
pip install -r requirements.txt
```

**Windows** (작업 스케줄러, 10분마다):

```bat
schtasks /Create /SC MINUTE /MO 10 /TN "bnkr-monitor" /TR "cmd /c cd /d C:\경로\bnkr-monitor && set NTFY_TOPIC=토픽이름&& python monitor.py"
```

**macOS / Linux** (`crontab -e`):

```
*/10 * * * * cd ~/bnkr-monitor && NTFY_TOPIC=토픽이름 /usr/bin/python3 monitor.py >> monitor.log 2>&1
```

## 직접 실행해 보기

```bash
DRY_RUN=1 python monitor.py     # 알림 대신 화면에 출력
python -m unittest discover tests
```

처음 실행 때는 현재 목록을 저장만 하고 "모니터 시작" 알림 한 번만 보냅니다.
목록에서 잠깐 빠졌다 돌아온 상품은 30일 동안 기억해서 신상품으로 다시 알리지 않습니다.

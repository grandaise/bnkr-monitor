#!/data/data/com.termux/files/usr/bin/bash
# 반다이몰 재입고·신상품 알림 — 안드로이드(Termux) 설치
# Termux 에서 아래 한 줄을 붙여 넣으면 됩니다.
#   curl -fsSL https://raw.githubusercontent.com/grandaise/bnkr-monitor/main/android/install.sh | bash
set -e
DIR="$HOME/bnkr-monitor"
RAW="https://raw.githubusercontent.com/grandaise/bnkr-monitor/main"

echo "1/5 패키지 설치 (몇 분 걸릴 수 있어요)"
yes | pkg update -y >/dev/null 2>&1 || true
pkg install -y python curl >/dev/null
pip install --quiet --disable-pip-version-check requests beautifulsoup4

echo "2/5 프로그램 받기 -> $DIR"
mkdir -p "$DIR"
curl -fsSL "$RAW/monitor.py" -o "$DIR/monitor.py"

echo "3/5 ntfy 토픽"
OLD="$(cat "$DIR/ntfy_topic.txt" 2>/dev/null || true)"
printf "    ntfy 토픽 이름%s: " "${OLD:+ (Enter = $OLD)}"
read -r TOPIC </dev/tty || true
TOPIC="${TOPIC:-$OLD}"
[ -n "$TOPIC" ] || { echo "토픽 이름이 필요합니다."; exit 1; }
printf "%s" "$TOPIC" > "$DIR/ntfy_topic.txt"

echo "4/5 10분마다 돌리는 실행기 만들기"
cat > "$DIR/run.sh" <<'RUN'
#!/data/data/com.termux/files/usr/bin/bash
# 화면이 꺼져도 멈추지 않게 잡아 두고 10분마다 확인한다.
cd "$HOME/bnkr-monitor"
termux-wake-lock 2>/dev/null || true
pkill -f "bnkr-monitor/loop" 2>/dev/null || true
exec -a bnkr-monitor/loop bash -c '
  while true; do
    python monitor.py >> monitor.log 2>&1
    tail -n 300 monitor.log > monitor.log.tmp && mv monitor.log.tmp monitor.log
    sleep 600
  done'
RUN
chmod +x "$DIR/run.sh"
# 폰을 다시 켰을 때 자동 시작 (Termux:Boot 앱이 있을 때)
mkdir -p "$HOME/.termux/boot"
printf '#!/data/data/com.termux/files/usr/bin/bash\nnohup "$HOME/bnkr-monitor/run.sh" >/dev/null 2>&1 &\n' > "$HOME/.termux/boot/bnkr-monitor"
chmod +x "$HOME/.termux/boot/bnkr-monitor"

echo "5/5 지금 한 번 확인해 봅니다..."
cd "$DIR"
if python monitor.py; then
  echo
  echo "완료! 휴대폰에 '반다이몰 모니터 시작' 알림이 왔는지 확인하세요."
  nohup "$DIR/run.sh" >/dev/null 2>&1 &
  echo "이제 10분마다 자동으로 확인합니다. Termux 알림창에 'wake lock' 이 보이면 정상이에요."
else
  echo
  echo "확인에 실패했습니다. 위 메시지를 Claude 에게 알려 주세요."
fi

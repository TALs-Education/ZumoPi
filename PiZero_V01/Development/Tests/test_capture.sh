#!/bin/bash
# Tests CameraCapture.py: stream running while pictures are captured, then bad input.
P=~/WS_PiZero/PiZero/bin/python; cd ~/WS_PiZero/Python/Examples || exit 1
O=/tmp/extest; mkdir -p $O; U=http://127.0.0.1:8500
curl -s -o /dev/null --max-time 2 http://127.0.0.1:8500/ && { echo "Another example is running (port 8500). Stop it first."; exit 1; }
C=~/WS_PiZero/Captures; BEFORE=$(mktemp); ls "$C" > "$BEFORE"
# remove only the pictures this test took
trap 'ls "$C" | grep -vxFf "$BEFORE" | while IFS= read -r f; do rm -- "$C/$f"; done; rm -f "$BEFORE"' EXIT
trap 'exit 1' INT TERM HUP
set -m
$P CameraCapture.py > $O/cap.log 2>&1 & pid=$!
for i in $(seq 1 30); do curl -s -o /dev/null --max-time 1 $U/ && break; sleep 1; done; echo "ready after ${i}s"
timeout 32 curl -sN $U/stream > $O/cap.mjpeg & s=$!
sleep 4; echo "frames before: $(grep -a -c '^--frame' $O/cap.mjpeg)"
c() { curl -s --max-time 25 -H 'Content-Type: application/json' -d "$1" $U/capture; echo; }
c '{"size":"2304 x 1296","name":"my photo/../x","format":"jpg"}'
c '{"size":"Full HD 1920 x 1080","name":"test","format":"png"}'
c '{"size":"640 x 360","name":"","format":"jpg"}'
c '{"size":"9999 x 1","name":"a","format":"jpg"}'
f=$(ls -t ~/WS_PiZero/Captures | grep my_photo | head -1); curl -s -o $O/dl.jpg -w 'download: %{http_code} %{size_download}\n' $U/captures/$f
curl -s -o /dev/null -w 'outside folder: %{http_code}\n' --path-as-is "$U/captures/..%2f..%2f.bashrc"
a=$(grep -a -c '^--frame' $O/cap.mjpeg); sleep 4; b=$(grep -a -c '^--frame' $O/cap.mjpeg); echo "stream after captures: $(( (b-a)/4 )) fps"
echo "memory: $(ps -o rss= -p $pid | awk '{printf "%d MB", $1/1024}')"; free -m | sed -n 2,3p
kill $s 2>/dev/null; kill -INT $pid; for i in 1 2 3 4 5 6 7 8; do kill -0 $pid 2>/dev/null || break; sleep 1; done
kill -0 $pid 2>/dev/null && { echo "did not stop"; kill -KILL $pid; } || echo "stopped cleanly"
grep -E 'Error|Traceback|ERROR' $O/cap.log | head -5
$P - <<'EOF'
import cv2, glob, os
for p in sorted(glob.glob(os.path.expanduser("~/WS_PiZero/Captures/*"))): print(os.path.basename(p), cv2.imread(p).shape)
EOF

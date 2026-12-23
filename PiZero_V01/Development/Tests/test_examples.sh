#!/bin/bash
# Runs each example and checks its real output. Only stops the processes it starts.
P=~/WS_PiZero/PiZero/bin/python; cd ~/WS_PiZero/Python/Examples || exit 1
O=/tmp/extest; rm -rf $O; mkdir -p $O
curl -s -o /dev/null --max-time 2 http://127.0.0.1:8500/ && { echo "Another example is running (port 8500). Stop it first."; exit 1; }
C=~/WS_PiZero/Captures; BEFORE=$(mktemp); ls "$C" > "$BEFORE"
# remove only the pictures this test took
trap 'ls "$C" | grep -vxFf "$BEFORE" | while IFS= read -r f; do rm -- "$C/$f"; done; rm -f "$BEFORE"' EXIT
trap 'exit 1' INT TERM HUP
echo "== TakePhoto"; timeout -s INT 40 $P TakePhoto.py > $O/photo.log 2>&1; echo "rc=$?"; tail -1 $O/photo.log
web() {   # name, stream path, command...
    local name=$1 path=$2; shift 2
    echo "== $name"
    $P "$@" > $O/$name.log 2>&1 & local pid=$!
    for i in $(seq 1 30); do curl -s -o /dev/null --max-time 1 http://127.0.0.1:8500/nothing && break; sleep 1; done
    echo "ready after ${i}s"
    timeout 6 curl -sN http://127.0.0.1:8500$path > $O/$name.mjpeg
    echo "frames in 6 s: $(grep -a -c '^--frame' $O/$name.mjpeg)"
    [ $path = /stream ] && curl -s --max-time 10 -X POST http://127.0.0.1:8500/save && echo
    echo "memory: $(ps -o rss= -p $pid | awk '{printf "%d MB", $1/1024}'), cpu $(ps -o %cpu= -p $pid)%"
    kill -INT $pid; for i in 1 2 3 4 5 6 7 8; do kill -0 $pid 2>/dev/null || break; sleep 1; done
    kill -0 $pid 2>/dev/null && { echo "did not stop on Ctrl+C"; kill -KILL $pid; }
    grep -E 'Error|Traceback|ERROR' $O/$name.log | head -5
}
set -m   # so background jobs react to Ctrl+C
web stream /stream CameraStream.py
web edges / ImageProcessing.py edges
$P - <<'EOF'
import cv2, numpy as np
for n in ("stream", "edges"):
    d = open(f"/tmp/extest/{n}.mjpeg", "rb").read(); e = d.rfind(b"\xff\xd9"); s = d.rfind(b"\xff\xd8", 0, e)
    im = cv2.imdecode(np.frombuffer(d[s:e+2], np.uint8), 1)
    print(n, "last frame", None if im is None else im.shape); im is not None and cv2.imwrite(f"/tmp/extest/{n}.jpg", im)
EOF
ls -l ~/WS_PiZero/Captures; vcgencmd get_throttled; vcgencmd measure_temp

#!/bin/bash
# Tests restore.sh --update with a temporary HOME and a local git repo as "GitHub".
T=/tmp/rstest; R=$T/repo; export HOME=$T/home PIZERO_REPO=$T/repo
mkdir -p $HOME $T/bin; cd $R || exit 1
save() { git add -A && git -c user.name=t -c user.email=t@t commit -qm "$1"; }
git init -q -b main . && save "version 1" || exit 1
printf '#!/bin/sh\necho "install ok installed"\n' > $T/bin/dpkg-query
printf '#!/bin/sh\necho "[stub sudo $*]"\n' > $T/bin/sudo
chmod +x $T/bin/*; export PATH=$T/bin:$PATH
W=$HOME/WS_PiZero; X=$W/Python/Examples; E=WS_PiZero/Python/Examples
up() { echo "== $1"; bash $HOME/.pizero_restore/WS_PiZero/restore.sh --update 2>&1 | grep -v ' OK$'; echo "rc=${PIPESTATUS[0]}"; }

# version 1 installed (without the slow parts of a full restore)
mkdir -p $HOME/.pizero_restore $W; git clone -q $R $HOME/.pizero_restore/WS_PiZero; cp -r WS_PiZero/. $W/
mkdir -p $W/Student; echo "mine" > $W/Student/my.py

up "already newest, environment missing"
stamp=$(stat -c %Y $W/PiZero/pyvenv.cfg)

# student changes two examples; version 2 changes one of them, adds one and removes one
echo "# student" >> $X/TakePhoto.py; echo "# student" >> $X/CameraStream.py
echo "# v2" >> $E/TakePhoto.py; echo "# v2" >> $E/ImageProcessing.py
echo "print(2)" > $E/New.py; git rm -q $E/CameraCapture.py
echo "alias pizeroNew=ls" >> system/bash_aliases.tmp; sed -i '/^alias pizeroShutdown/r system/bash_aliases.tmp' system/bash_aliases; rm system/bash_aliases.tmp
sed -i 's/^finish_update() {/&\n    echo "NEW SCRIPT RUNS"/' restore.sh
save "version 2"
up "version 2"
ls $X
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fi; }
check "student folder kept" '[ "$(cat $W/Student/my.py)" = mine ]'
check "example changed by both is new" 'cmp -s $E/TakePhoto.py $X/TakePhoto.py'
check "student version kept" 'grep -q "# student" $X/TakePhoto_mine_*.py'
check "example changed only by student untouched" 'grep -q "# student" $X/CameraStream.py'
check "unchanged example updated" 'cmp -s $E/ImageProcessing.py $X/ImageProcessing.py'
check "new example added" '[ -f $X/New.py ]'
check "removed example gone" '[ ! -e $X/CameraCapture.py ]'
check "new command added once" '[ "$(grep -c pizeroNew $HOME/.bash_aliases)" = 1 ]'
check "environment kept" '[ $stamp = "$(stat -c %Y $W/PiZero/pyvenv.cfg)" ]'
check "no leftovers" '[ "$(ls $HOME/.pizero_restore)" = WS_PiZero ]'

PIZERO_REPO=$T/none up "no internet"
check "nothing changed" 'cmp -s $E/TakePhoto.py $X/TakePhoto.py && [ -d $HOME/.pizero_restore/WS_PiZero ]'
cd /; rm -rf $T

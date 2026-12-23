#!/bin/bash
# Runs restore.sh with a temporary HOME and a local git repo; stubs dpkg-query and sudo.
T=/tmp/rstest; R=$T/repo; export HOME=$T/home
mkdir -p $HOME $T/bin
cd $R && git init -q -b main . && git add -A && git -c user.name=t -c user.email=t@t commit -qm "test" || exit 1
printf '#!/bin/sh\necho "install ok installed"\n' > $T/bin/dpkg-query
printf '#!/bin/sh\necho "[stub sudo $*]"\n' > $T/bin/sudo
chmod +x $T/bin/*; export PATH=$T/bin:$PATH
bash -n $R/restore.sh && echo "syntax ok; CR files: $(grep -rlI --exclude-dir=.git "$(printf '\r')" $R | wc -l)"
python3 - <<'EOF'
import ast, pathlib
for p in pathlib.Path("/tmp/rstest/repo").rglob("*.py"): ast.parse(p.read_text()); print("python ok:", p.name)
EOF
echo "alias mine=ls" > $HOME/.bashrc
echo "== first install"; PIZERO_REPO=$R timeout 100 bash $R/restore.sh; echo "rc=$?"
find $HOME/WS_PiZero -path '*/PiZero/*' -prune -o -print | sort
"$HOME/WS_PiZero/PiZero/bin/python" -c 'import sys, numpy; print("venv:", sys.prefix, "numpy", numpy.__version__)'
echo "print(1)" > $HOME/WS_PiZero/Student/my.py; echo broken > $HOME/WS_PiZero/Python/Examples/TakePhoto.py
echo "== no terminal, no -y"; PIZERO_REPO=$R bash $HOME/.pizero_restore/WS_PiZero/restore.sh </dev/null; echo "rc=$?"; ls $HOME/WS_PiZero/Student
echo "== reset without network"; PIZERO_REPO=$R timeout 100 bash $R/restore.sh -y --keep-network | tail -n 5; echo "print(1)" > $HOME/WS_PiZero/Student/my.py; PIZERO_REPO=$T/none timeout 100 bash $HOME/.pizero_restore/WS_PiZero/restore.sh -y 2>&1 | grep -v ' OK$'; echo "rc=${PIPESTATUS[0]}"
echo "== backups"; B=$HOME/WS_PiZero_backups; for y in 2001 2002 2003 2099; do : > $B/WS_PiZero_${y}0101_000000.tgz; done; : > $B/my_own.tgz
(BACKUPS=$B KEEP_BACKUPS=3; eval "$(sed -n '/^remove_old_backups() {/,/^}/p' $R/restore.sh)"; N=$B/WS_PiZero_20000101_000000.tgz; : > $N; remove_old_backups $N); ls $B; find $B -size 0 -delete
echo "student files now: [$(ls $HOME/WS_PiZero/Student)]"; for f in $HOME/WS_PiZero_backups/*.tgz; do tar tzf $f; done | grep -E 'my.py|/PiZero/' ; cmp $R/WS_PiZero/Python/Examples/TakePhoto.py $HOME/WS_PiZero/Python/Examples/TakePhoto.py && echo "example restored"
cat $HOME/.bashrc $HOME/.bash_aliases
rm -rf $HOME; mkdir -p $HOME
echo "== first install, repository unreachable"; PIZERO_REPO=$T/none bash $R/restore.sh; echo "rc=$?"; ls -A $HOME
cd /; rm -rf $T

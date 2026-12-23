#!/bin/sh
# Exercises setup_pizero.sh in a private namespace: copies of /etc, /usr/local and config.txt,
# stubs for everything that changes the system. nmcli arguments go through "nmcli --offline".
D=/tmp/pztest
S=$D/setup_pizero.sh
if [ "$1" != inner ]; then
    sh -n $S && echo "syntax ok; CR lines: $(grep -c "$(printf '\r')" $S)"
    echo "== status (real)"; sh $S status; echo "rc=$?"
    snap() { cat /boot/firmware/config.txt /etc/modules-load.d/usb-gadget.conf | sha256sum; nmcli -t con show; ls /usr/local/sbin /etc/systemd/system /etc/pizero-net.conf 2>&1; }
    before=$(snap)
    unshare -rm sh $D/test_network.sh inner
    [ "$before" = "$(snap)" ] && echo "real settings unchanged"
    exit
fi
mkdir -p $D/bin $D/etc $D/local $D/varlib
cp -r /etc/. $D/etc/ 2>/dev/null; mkdir -p $D/local/sbin
cp /boot/firmware/config.txt $D/config.txt
mount --bind $D/etc /etc && mount --bind $D/local /usr/local && mount --bind $D/varlib /var/lib &&
    mount --bind $D/config.txt /boot/firmware/config.txt || exit 1
for c in poweroff reboot; do printf '#!/bin/sh\necho "[stub %s]"\n' $c > $D/bin/$c; done
printf '#!/bin/sh\nexit 0\n' > $D/bin/sleep
cat > $D/bin/systemctl <<'EOF'
#!/bin/sh
W=/tmp/pztest/enabled
case "$*" in
    "--quiet is-enabled pizero-net.service") [ -f $W ] ;;
    "enable pizero-net.service") [ -f /etc/systemd/system/pizero-net.service ] && : > $W ;;
    "disable pizero-net.service") rm -f $W ;;
    daemon-reload) ;;
    "show -P Result pizero-net.service") echo success ;;
    *) echo "unexpected systemctl: $*" >&2; exit 99 ;;
esac
EOF
cat > $D/bin/rpi-usb-gadget <<'EOF'
#!/bin/sh
echo "[stub gadget $1]"
[ -f /tmp/pztest/gadget_broken ] && exit 0
L='dtoverlay=dwc2,dr_mode=peripheral'
grep -vx "$L" /boot/firmware/config.txt > /tmp/pztest/c; cat /tmp/pztest/c > /boot/firmware/config.txt
if [ "$1" = on ]; then echo g_ether > /etc/modules-load.d/usb-gadget.conf; echo "$L" >> /boot/firmware/config.txt; : > /tmp/pztest/usbprofile
else rm -f /etc/modules-load.d/usb-gadget.conf /tmp/pztest/usbprofile; fi
EOF
cat > $D/bin/nmcli <<'EOF'
#!/bin/sh
T=/tmp/pztest; P=$T/profile
v() { sed -n "s/^$1=//p" $P | head -1; }
case "$*" in
    *con-name\ PiZero-Internet*) /usr/bin/nmcli --offline "$@" > $T/inet || exit 2; sed -n '/^ssid=/p;/^key-mgmt=/p;/^psk=/p;/^autoconnect/p' $T/inet | tr '\n' ' ' >&2; echo >&2 ;;
    "con delete id PiZero-Internet") rm -f $T/inet ;;
    "-w 45 con up id PiZero-Internet") grep -q '^psk=wrong' $T/inet && exit 4; echo "[stub joined]" >&2 ;;
    "con add "*) /usr/bin/nmcli --offline "$@" > $P.new && mv $P.new $P ;;
    "con modify id PiZero-Hotspot "*) shift 4; /usr/bin/nmcli --offline con modify "$@" < $P > $P.new && mv $P.new $P ;;
    "con delete id PiZero-Hotspot") rm $P ;;
    *"USB Gadget (shared)") [ -f $T/usbprofile ] && printf 'yes\nshared\n' ;;
    *802-11-wireless-security.psk*) [ -f $P ] || exit 10
        v ssid; v psk; grep -q '^autoconnect=false' $P && echo no || echo yes
        v autoconnect-priority; v mode; v channel; sed -n '/^\[ipv4\]/,/^\[ipv6\]/s/^method=//p' $P; v address1 ;;
    *802-11-wireless.ssid*) v ssid ;;
    *connection.id*) [ -f $P ] || exit 10 ;;
    *--active*) [ -f $T/active ] && echo PiZero-Hotspot:activated || echo other:activated ;;
    "-t -f RUNNING general") echo running ;;
    "radio wifi on"|"device wifi rescan ifname wlan0") ;;
    "con down id PiZero-Hotspot") echo "[stub hotspot down]" >&2; rm -f $T/active ;;
    "-t -e no -f SIGNAL,SECURITY,SSID device wifi list"*) printf '100:WPA1 WPA2:\n90:WPA2:Free-TAU\n80:WPA2 802.1X:eduroam\n70::Cafe: open\n60:WPA2:Free-TAU\n0:WPA2:PiZeroNet-B352\n' ;;
    "-g IP4.ADDRESS device show wlan0") echo 10.1.2.3/16 ;;
    "-t -e no -f SSID device wifi list"*) printf 'eduroam\nFree-TAU\nCafe: open\n' ;;
    "-w 20 con up id USB Gadget (shared)") echo "[stub usb up]" >&2 ;;
    "-w 20 con up id PiZero-Hotspot") echo "[stub con up]"; [ -f $T/ap_broken ] && exit 4; : > $T/active ;;
    *) echo "unexpected nmcli: $*" >&2; exit 99 ;;
esac
EOF
chmod +x $D/bin/*
PATH=$D/bin:$PATH; export PATH
printf '#!/bin/sh\n[ ! -f /tmp/pztest/on_hotspot ] || echo busy\n' > $D/bin/ss; chmod +x $D/bin/ss
for c in ss poweroff reboot nmcli rpi-usb-gadget systemctl sleep; do [ "$(command -v $c)" = $D/bin/$c ] || exit 1; done
: > $D/usbprofile
I=/usr/local/sbin/setup_pizero.sh
r() { echo "== $*"; sh $S "$@"; echo "rc=$?"; }
b() { echo "== BOOT: $1"; sh $I boot; echo "rc=$?"; }
r on PiZeroNet zumo
r on "Pi Zero 07" "other pass 1"
stat -c '%a %n' /etc/pizero-net.conf $I; cat /etc/systemd/system/pizero-net.service
r on "Pi Zero 07" "other pass 1"
: > $D/active; b "all good"
sed -i 's/^ssid=.*/ssid=Hacked/' $D/profile; b "hotspot name changed"; grep '^ssid=' $D/profile
rm $D/profile $D/active; b "hotspot deleted"; grep -E '^(ssid|psk|mode)=' $D/profile
rm $D/active; b "hotspot not running"
rm $D/usbprofile; b "USB profile deleted"
rm /etc/modules-load.d/usb-gadget.conf; b "USB turned off"; ls /var/lib
b "after that restart"; ls /var/lib
rm /etc/modules-load.d/usb-gadget.conf; : > /var/lib/pizero-net-rebooted; b "USB off again right after restart"; rm -f /var/lib/pizero-net-rebooted
rm /etc/modules-load.d/usb-gadget.conf; : > $D/gadget_broken; b "USB tool broken"; rm $D/gadget_broken; rpi-usb-gadget on >/dev/null
rm $D/active; : > $D/ap_broken; b "hotspot cannot start"; rm $D/ap_broken
cp /etc/pizero-net.conf $D/keep; : > /etc/pizero-net.conf; b "saved file damaged"; cp $D/keep /etc/pizero-net.conf
r on; cat /etc/pizero-net.conf; rm $D/profile; b "automatic name"; grep '^ssid=' $D/profile
rm /etc/NetworkManager/dnsmasq-shared.d/91-pizero.conf; b "address settings deleted"; cat /etc/NetworkManager/dnsmasq-shared.d/91-pizero.conf
printf '#!/bin/sh\n[ ! -f /tmp/pztest/offline ]\n' > $D/bin/curl; chmod +x $D/bin/curl; cp $D/bin/curl $D/bin/c2
printf '#!/bin/sh\nshift; exec "$@"\n' > $D/bin/timeout; chmod +x $D/bin/timeout
echo 'good pass' | r internet Free-TAU; : | r internet Free-TAU; echo wrongpass | r internet Free-TAU; echo x | r internet Missing; : > $D/offline; echo 'good pass' | r internet Free-TAU; rm $D/offline
printf '1\ngood pass\n' | r internet; printf '9\nabc\n2\n' | r internet; printf 'r\nq\n' | r internet; : | r internet; : > $D/on_hotspot; printf 'q\n' | r internet; rm $D/on_hotspot; ls $D/active
r on MyPi MyPassword >/dev/null; r default; grep -E '^(ssid|psk)=' $D/profile; cat /etc/pizero-net.conf; ls $D/inet
r status
r off; ls /etc/NetworkManager/dnsmasq-shared.d
ls /usr/local/sbin /etc/systemd/system/pizero-net.service /etc/pizero-net.conf 2>&1
r off

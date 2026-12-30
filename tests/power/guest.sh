#!/bin/sh
set -e
export PATH=/bin
/bin/busybox --install -s /bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mount -t tmpfs tmpfs /tmp
echo "GUEST member=$member $(uname -r) $(date -u)"
ip link set lo up
ip link set eth0 up
ip addr add "192.0.2.$member/24" dev eth0
mount -t ext4 /dev/vda /mnt
cd /mnt
chmod 700 .
if ! test -e quorum;then bloodkv init-cluster /secret/members "$member";fi
bloodkv serve --cluster /secret/members --node "$member" --read-spin-us 400 --password-file /secret/password --peer-key-file /secret/peer --tls-cert /secret/localhost.crt --tls-key /secret/localhost.key --peer-ca /secret/localhost.crt &
pid=$!
echo "GUEST_READY"
while read -r op arg;do
    kill -0 "$pid"
    case "$op" in
        LEADER) set -- BKV.LEADER ;;
        SET) set -- MSET cart "$arg" receipt "$arg" ;;
        GET) set -- GET cart ;;
        BILL) set -- GET receipt ;;
        *) continue ;;
    esac
    if result=$(bloodkv-cli --cluster /secret/members --tls-ca /secret/localhost.crt --password-file /secret/password "$@");then
        echo "RESULT=$result"
    else
        echo "RESULT=error"
    fi
done

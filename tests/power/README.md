# Simulated power loss

Run on disposable Ubuntu 24.04 amd64 with two GiB of free RAM and temporary disk space. Install qemu-system-x86, busybox-static, python3-redis, openssl, cpio and e2fsprogs. Build both binaries with sh scripts/build.sh. Supply an extracted Linux kernel with built-in virtio PCI, virtio block, virtio networking and ext4. This run used Ubuntu 6.8.0-163-generic.

~~~sh
bash tests/power/run.sh out /absolute/path/to/vmlinuz
~~~

The harness creates three QEMU guests, fresh credentials and a separate temporary ext4 disk per voter. A private socket pair per guest carries Ethernet frames through a test switch. No physical drive or external network is attached. Power loss means terminating the VM process without a clean shutdown. The host, disk controller and physical storage remain powered.

After the first acknowledged MSET, the harness kills the elected guest, reads back both values through a surviving client and writes a second pair with one voter offline. It kills the two survivors after acknowledgement, reboots all three from the same disks and checks the second pair with a routed client in every guest. These commands discover the leader. They do not prove that every lagging disk has caught up. Extremely slow CPU emulation can exceed election timeouts.

Set `BKV_TEST_CLOCK_STEP=120` before the command to advance the three guest clocks by 0, 120 and 240 seconds. The harness checks the reported wall times at boot and uses the default read scheduler. Direction and magnitude are deliberately limited so the test certificate is valid throughout. Only the virtual guest clocks change.

This exercises election, client routing and acknowledged, non-expiring values. TTLs use absolute wall-clock deadlines. Unsynchronized voters may disagree about expiry, so synchronize clocks before using TTLs. This test makes no guarantee for expiration across clock jumps.

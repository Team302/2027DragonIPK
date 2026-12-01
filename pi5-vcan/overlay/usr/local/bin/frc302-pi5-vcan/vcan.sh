#!/bin/sh
# Creates virtual CAN interfaces so a Pi 5 running the Systemcore image sees the same
# can_s0..can_s4 buses a real Systemcore has. Frames sent on a vcan just loop back locally;
# no real CAN devices are reachable. Refuses to touch interfaces that already exist (real hardware).
# On a Pi 5 a systemd generator (frc302-pi5-vcan-generator) also points Systemcore's
# limelight_canbusprocess at 'canbus-setup' below, because its own setup needs real CAN hardware.
# Usage: vcan.sh start|stop|status|canbus-setup
CONF=${VCAN_CONF:-/etc/frc302-pi5-vcan.conf}
IFACES="can_s0 can_s1 can_s2 can_s3 can_s4"
CANFD=1
REQUIRE_MODEL="Raspberry Pi 5"
[ -r "$CONF" ] && . "$CONF"
MODEL_FILE=${MODEL_FILE:-/proc/device-tree/model}

log() { echo "frc302-pi5-vcan: $*"; }

model_ok() {
    [ -z "$REQUIRE_MODEL" ] && return 0
    model=$(tr -d '\0' < "$MODEL_FILE" 2>/dev/null)
    case "$model" in
        *"$REQUIRE_MODEL"*) return 0 ;;
    esac
    log "board is '$model', not '$REQUIRE_MODEL' - doing nothing (real Systemcore has real CAN)"
    return 1
}

is_vcan() { ip -details link show "$1" 2>/dev/null | grep -q "vcan"; }

start() {
    model_ok || exit 0
    modprobe vcan 2>/dev/null   # may be built in; the ip link add below is the real test
    for i in $IFACES; do
        if ip link show "$i" >/dev/null 2>&1; then
            if is_vcan "$i"; then
                ip link set "$i" up && log "$i already exists (vcan), set up"
            else
                log "$i exists and is not a vcan - leaving it alone"
            fi
            continue
        fi
        # mtu 72 = CAN FD frames allowed (classic frames still work). Set it at creation and bring
        # the link up immediately: canbuswatchdog treats a bus it sees down as "intentionally down".
        mtu=; [ "$CANFD" = 1 ] && mtu="mtu 72"
        if ! ip link add dev "$i" $mtu type vcan 2>/dev/null; then
            if ! ip link add dev "$i" type vcan; then
                log "cannot create $i: kernel has no vcan support (check: modinfo vcan)"
                exit 1
            fi
            [ -n "$mtu" ] && ip link set "$i" $mtu
        fi
        ip link set "$i" up
        log "created $i"
    done
    # final pass in case anything caught a bus between creation and up
    for i in $IFACES; do
        is_vcan "$i" && ip link set "$i" up
    done
}

# Replacement for limelight_canbusprocess's ExecStart on a Pi 5. The original sets a bitrate and
# ethtool ring/coalesce options, which a vcan can't take, so its chain stopped right after taking
# can_s0 down and never loaded robot_heartbeat. This keeps the parts that apply to vcans.
canbus_setup() {
    for i in $IFACES; do
        if ! is_vcan "$i"; then
            log "$i missing or not a vcan - is frc302-pi5-vcan.service running?"
            exit 1   # limelight_canbusprocess has Restart=on-failure, so this retries
        fi
        ip link set "$i" txqueuelen 1000
        ip link set "$i" up
    done
    log "CAN buses up: $IFACES"
    if modprobe robot_heartbeat; then log "loaded robot_heartbeat"; else log "warning: modprobe robot_heartbeat failed"; fi
    # Deliberately NOT loading i2c-dev (the original does): on a Pi 5, /dev/i2c-1 and /dev/i2c-10 are
    # different hardware than on a Systemcore, and once they exist hwmon / the WPILib HAL poke them and
    # the board freezes within ~1 min -> hardware watchdog reset loop (tested 2026-10-26).
    return 0
}

# Replacement for robot.service's ExecStartPre on a Pi 5: same 15 s wait, but checks the IFF_UP
# flag (a vcan's operstate never says UP). Like the original, never fails robot startup.
wait_up() {
    t=15
    while [ "$t" -gt 0 ]; do
        good=true
        for i in $IFACES; do
            f=$(cat "/sys/class/net/$i/flags" 2>/dev/null || echo 0)
            [ $(( f & 1 )) = 1 ] || { good=false; echo "$i down"; }
        done
        $good && return 0
        sleep 1; t=$((t - 1))
    done
    echo "could not find can bus interfaces"
    return 0
}

stop() {
    for i in $IFACES; do
        is_vcan "$i" && ip link delete "$i" && log "removed $i"
    done
    return 0
}

status() {
    for i in $IFACES; do
        if [ -d "/sys/class/net/$i" ]; then
            # bit 0 of flags = IFF_UP (a vcan's operstate is always "unknown")
            up=down; [ $(( $(cat "/sys/class/net/$i/flags") & 1 )) = 1 ] && up=up
            echo "$i: $(is_vcan "$i" && echo vcan || echo real) $up mtu=$(cat "/sys/class/net/$i/mtu")"
        else
            echo "$i: missing"
        fi
    done
    echo "limelight_canbusprocess: $(systemctl is-active limelight_canbusprocess 2>/dev/null)"
    if [ -d /sys/module/robot_heartbeat ]; then echo "robot_heartbeat: loaded"; else echo "robot_heartbeat: not loaded"; fi
    echo "/dev/mrccan: $(ls /dev/mrccan 2>/dev/null | tr '\n' ' ' || true)"
}

case "$1" in
    start) start ;;
    stop) stop ;;
    status) status ;;
    canbus-setup) canbus_setup ;;
    wait-up) wait_up ;;
    *) echo "usage: $0 start|stop|status|canbus-setup|wait-up"; exit 2 ;;
esac

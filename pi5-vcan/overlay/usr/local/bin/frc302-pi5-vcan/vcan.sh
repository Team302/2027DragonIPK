#!/bin/sh
# Creates virtual CAN interfaces so a Pi 5 running the Systemcore image sees the same
# can_s0..can_s4 buses a real Systemcore has. Frames sent on a vcan just loop back locally;
# no real CAN devices are reachable. Refuses to touch interfaces that already exist (real hardware).
# On a Pi 5 a systemd generator (frc302-pi5-vcan-generator) also points Systemcore's
# limelight_canbusprocess at 'canbus-setup' below, because its own setup needs real CAN hardware.
#
# Boot-loop guard: every boot is "pending" until it has run STABLE (5 min, frc302-pi5-vcan-stable.timer)
# or shut down cleanly. A boot that ended neither way AND that the bootloader reports as a watchdog
# reset counts as failed. After MAX_FAILED_BOOTS failed boots in a row, safe mode latches: only the
# vcans are created (no limelight_canbusprocess/robot.service overrides, no robot_heartbeat) until
# you run 'vcan.sh clear-safe-mode' and reboot.
CONF=${VCAN_CONF:-/etc/frc302-pi5-vcan.conf}
IFACES="can_s0 can_s1 can_s2 can_s3 can_s4"
CANFD=1
REQUIRE_MODEL="Raspberry Pi 5"
HEARTBEAT=1
# decoy bus for can_sender (see load_heartbeat); must match can_s* and not be in IFACES
HEARTBEAT_DUMMY=can_s9
MAX_FAILED_BOOTS=3
[ -r "$CONF" ] && . "$CONF"
MODEL_FILE=${MODEL_FILE:-/proc/device-tree/model}
STATE=${VCAN_STATE:-/var/lib/frc302-pi5-vcan}
# Pi bootloader's copy of the PM_RSTS register; bit 0x20 (HADWRF) = hardware watchdog full reset
RSTS_FILE=${RSTS_FILE:-/proc/device-tree/chosen/bootloader/rsts}
BOOT_ID_FILE=${BOOT_ID_FILE:-/proc/sys/kernel/random/boot_id}
DISABLE_FILE=${DISABLE_FILE:-/etc/frc302-pi5-vcan.disable}
MODULE_DIR=${MODULE_DIR:-/sys/module}
NET_DIR=${NET_DIR:-/sys/class/net}
OPERUP=${OPERUP:-/usr/local/bin/frc302-pi5-vcan/operup.py}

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

# A vcan's link state (operstate) stays "unknown" even while up; a real bus says "up", and the
# system page, robot.service's bus wait and canbuswatchdog look for that. Run after every 'up'.
oper_up() {
    python3 "$OPERUP" "$@" || log "warning: could not set link state to up on: $*"
}

# watchdog | other | unknown
reset_reason() {
    [ -r "$RSTS_FILE" ] || { echo unknown; return; }
    hex=$(od -An -tx1 "$RSTS_FILE" 2>/dev/null | tr -d ' \n')
    [ -n "$hex" ] || { echo unknown; return; }
    if [ $(( 0x$hex & 0x20 )) != 0 ]; then echo watchdog; else echo other; fi
}

failed_boots() { n=$(cat "$STATE/failed-boots" 2>/dev/null); case "$n" in ''|*[!0-9]*) n=0 ;; esac; echo "$n"; }

in_safe_mode() { [ -e "$STATE/safe-mode" ] || [ -e "$DISABLE_FILE" ]; }

# robot_heartbeat (/dev/mrccan) is needed by MrcCommDaemon (Driver Station link) and CTRE Phoenix.
# It pulls in can_sender, which at load time grabs every can_s* interface that exists, refuses to load
# if there are none ("No CAN devices found"), sends a heartbeat frame on each every 20 ms, and holds a
# reference that blocks deleting the interface. With it sending on the up vcans (0.1.4/0.1.5) the Pi 5
# froze within minutes. So: create only a decoy bus (HEARTBEAT_DUMMY, kept DOWN, so nothing is ever
# sent), load the module so it grabs just the decoy, and only then create IFACES.
load_heartbeat() {
    [ "$HEARTBEAT" = 1 ] || { log "robot_heartbeat not loaded (HEARTBEAT=0 in $CONF)"; return 0; }
    in_safe_mode && { log "robot_heartbeat not loaded (safe mode)"; return 0; }
    [ -d "$MODULE_DIR/robot_heartbeat" ] && return 0
    for i in $IFACES; do
        if [ -e "$NET_DIR/$i" ]; then
            log "robot_heartbeat not loaded: $i already exists, so can_sender would grab it. Reboot to load it"
            return 0
        fi
    done
    d=$HEARTBEAT_DUMMY
    case " $IFACES " in *" $d "*) log "robot_heartbeat not loaded: HEARTBEAT_DUMMY ($d) is one of IFACES"; return 0 ;; esac
    if [ ! -e "$NET_DIR/$d" ] && ! ip link add dev "$d" type vcan; then
        log "robot_heartbeat not loaded: could not create decoy bus $d"
        return 0
    fi
    ip link set "$d" down
    if modprobe robot_heartbeat; then log "loaded robot_heartbeat (it holds only $d, which stays down, so no heartbeat frames)"
    else log "warning: modprobe robot_heartbeat did not load (see dmesg)"; fi
    return 0
}

# Runs once per boot (start may run again on upgrade; the boot id check skips repeats).
boot_guard() {
    mkdir -p "$STATE" || return 0
    id=$(cat "$BOOT_ID_FILE" 2>/dev/null)
    [ -n "$id" ] && [ "$id" = "$(cat "$STATE/boot-id" 2>/dev/null)" ] && return 0
    n=$(failed_boots)
    reason=$(reset_reason)
    if [ -e "$STATE/pending" ] && [ "$reason" != other ]; then
        n=$((n + 1))
        log "previous boot never reached stable or shut down cleanly (last reset: $reason) - failed boots in a row: $n"
    else
        n=0
    fi
    echo "$n" > "$STATE/failed-boots"
    echo "$id" > "$STATE/boot-id"
    touch "$STATE/pending"
    if [ "$MAX_FAILED_BOOTS" -gt 0 ] 2>/dev/null && [ "$n" -ge "$MAX_FAILED_BOOTS" ] && [ ! -e "$STATE/safe-mode" ]; then
        echo "$(date '+%F %T') $n failed boots in a row (last reset: $reason)" > "$STATE/safe-mode"
        log "BOOT LOOP DETECTED: safe mode on. Only vcans are created; clear with 'vcan.sh clear-safe-mode' and reboot"
    fi
    echo "$(date '+%F %T') boot=$id last_reset=$reason failed_in_a_row=$n safe_mode=$([ -e "$STATE/safe-mode" ] && echo yes || echo no)" >> "$STATE/boots.log"
    tail -n 50 "$STATE/boots.log" > "$STATE/boots.log.tmp" && mv "$STATE/boots.log.tmp" "$STATE/boots.log"
    sync   # a watchdog reset is a power cut as far as the disk is concerned
}

# This boot survived (timer) or is shutting down cleanly: it isn't part of a loop.
mark_ok() {
    [ -d "$STATE" ] || return 0
    rm -f "$STATE/pending"
    [ "$1" = stable ] && echo 0 > "$STATE/failed-boots"
    sync
    return 0
}

clear_safe_mode() {
    rm -f "$STATE/safe-mode" "$STATE/pending"
    mkdir -p "$STATE" && echo 0 > "$STATE/failed-boots"
    sync
    log "safe mode cleared. Reboot to apply the limelight_canbusprocess/robot overrides again"
    [ -e "$DISABLE_FILE" ] && log "note: $DISABLE_FILE still exists, so the overrides stay off"
    return 0
}

start() {
    model_ok || exit 0
    boot_guard
    modprobe vcan 2>/dev/null   # may be built in; the ip link add below is the real test
    load_heartbeat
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
    up_list=
    for i in $IFACES; do
        is_vcan "$i" && ip link set "$i" up && up_list="$up_list $i"
    done
    [ -n "$up_list" ] && oper_up $up_list
    in_safe_mode && log "SAFE MODE: $(cat "$STATE/safe-mode" 2>/dev/null || echo "$DISABLE_FILE exists")"
    return 0
}

# Replacement for limelight_canbusprocess's ExecStart on a Pi 5. The original sets a bitrate and
# ethtool ring/coalesce options, which a vcan can't take, so its chain stopped right after taking
# can_s0 down. This keeps the parts that apply to vcans.
canbus_setup() {
    for i in $IFACES; do
        if ! is_vcan "$i"; then
            log "$i missing or not a vcan - is frc302-pi5-vcan.service running?"
            exit 1   # limelight_canbusprocess has Restart=on-failure, so this retries
        fi
        ip link set "$i" txqueuelen 1000
        ip link set "$i" up
    done
    oper_up $IFACES
    log "CAN buses up: $IFACES"
    # The original also loads robot_heartbeat and i2c-dev here. robot_heartbeat is loaded by
    # 'start' instead, before the vcans exist (see load_heartbeat). Loading it here, after them,
    # made can_sender send frames on every vcan, and the Pi 5 hard-froze within minutes
    # (pi5-vcan 0.1.4/0.1.5). i2c-dev stays off: /dev/i2c-* is different hardware on a Pi 5.
    return 0
}

# Replacement for robot.service's ExecStartPre on a Pi 5: same 15 s wait, but checks the IFF_UP
# flag (a vcan's operstate never says UP). Like the original, never fails robot startup.
wait_up() {
    t=15
    while [ "$t" -gt 0 ]; do
        good=true
        for i in $IFACES; do
            f=$(cat "$NET_DIR/$i/flags" 2>/dev/null || echo 0)
            [ $(( f & 1 )) = 1 ] || { good=false; echo "$i down"; }
        done
        $good && return 0
        sleep 1; t=$((t - 1))
    done
    echo "could not find can bus interfaces"
    return 0
}

stop() {
    mark_ok clean
    # can_sender holds every can_s* it grabbed: deleting one then blocks forever in
    # unregister_netdevice and hangs shutdown. Leave the vcans in place; they vanish at reboot.
    if [ -d "$MODULE_DIR/can_sender" ]; then
        log "can_sender is loaded, leaving the vcans in place (deleting them could hang)"
        return 0
    fi
    for i in $IFACES; do
        is_vcan "$i" && ip link delete "$i" && log "removed $i"
    done
    return 0
}

status() {
    for i in $IFACES; do
        if [ -d "$NET_DIR/$i" ]; then
            # bit 0 of flags = IFF_UP (a vcan's operstate is always "unknown")
            up=down; [ $(( $(cat "$NET_DIR/$i/flags") & 1 )) = 1 ] && up=up
            echo "$i: $(is_vcan "$i" && echo vcan || echo real) $up link=$(cat "$NET_DIR/$i/operstate" 2>/dev/null) mtu=$(cat "$NET_DIR/$i/mtu") frames_sent=$(cat "$NET_DIR/$i/statistics/tx_packets")"
        else
            echo "$i: missing"
        fi
    done
    if [ -e "$STATE/safe-mode" ]; then echo "safe mode: ON since $(cat "$STATE/safe-mode")"
    elif [ -e "$DISABLE_FILE" ]; then echo "safe mode: ON ($DISABLE_FILE exists)"
    else echo "safe mode: off"; fi
    echo "watchdog resets in a row: $(failed_boots) (safe mode at $MAX_FAILED_BOOTS)"
    echo "this boot: $([ -e "$STATE/pending" ] && echo "not yet stable" || echo stable)"
    echo "last reset: $(reset_reason)"
    echo "heartbeat setting: HEARTBEAT=$HEARTBEAT"
    echo "limelight_canbusprocess: $(systemctl is-active limelight_canbusprocess 2>/dev/null)"
    if [ -d "$MODULE_DIR/robot_heartbeat" ]; then echo "robot_heartbeat: loaded"
    elif [ "$HEARTBEAT" = 1 ] && ! in_safe_mode; then echo "robot_heartbeat: not loaded (journalctl -u frc302-pi5-vcan)"
    else echo "robot_heartbeat: not loaded"; fi
    if [ -d "$NET_DIR/$HEARTBEAT_DUMMY" ]; then
        up=down; [ $(( $(cat "$NET_DIR/$HEARTBEAT_DUMMY/flags") & 1 )) = 1 ] && up="UP (should be down)"
        echo "$HEARTBEAT_DUMMY (decoy for can_sender): $up frames_sent=$(cat "$NET_DIR/$HEARTBEAT_DUMMY/statistics/tx_packets")"
    fi
    echo "/dev/mrccan: $(ls /dev/mrccan 2>/dev/null | tr '\n' ' ' || true)"
}

case "$1" in
    start) start ;;
    stop) stop ;;
    status) status ;;
    canbus-setup) canbus_setup ;;
    wait-up) wait_up ;;
    mark-stable) mark_ok stable ;;
    clear-safe-mode) clear_safe_mode ;;
    *) echo "usage: $0 start|stop|status|canbus-setup|wait-up|mark-stable|clear-safe-mode"; exit 2 ;;
esac

# systemcore-pkg-starter

Systemcore `.ipk` packages (Team 302). Each folder is one package, laid out like Limelight's
`package_examples` in https://github.com/LimelightVision/systemcore-os-public

```
<package>/control/   opkg control file + postinst/prerm/postrm (systemctl enable/start/stop)
<package>/overlay/   files laid onto / at install (systemd unit, app, icon)
build.sh             builds <package>/<Package>_<Version>.ipk with tar + ar
art/                 card icons for every package
```

`helloworld/` is the minimal example: a status page with nothing else to it.

## Build
Linux, macOS or WSL/Git Bash (needs `tar` and `ar`; on Windows use WSL):

    ./build.sh                 # every folder with control/control; lists any that failed
    ./build.sh cv-tuner        # one package folder

`.ipk` files aren't committed (see `.gitignore`). GitHub Actions (`.github/workflows/build.yml`) builds them
on every push and pull request; download them from the run's **ipk-packages** artifact. To publish a
release with every `.ipk` attached, push a tag starting with `v`:

    git tag v2026.1 && git push origin v2026.1

## Install
http://robot.local -> "Add Package" -> pick the `.ipk`, e.g. `helloworld/frc302-hello_<ver>.ipk`.
A card appears (X-Has-UI / X-Port 9010). Status JSON: http://robot.local:9010/api/status

## Debug (ssh systemcore@robot.local, password systemcore)
    systemctl status frc302-hello
    journalctl -u frc302-hello -f

## Web-UI control fields (<package>/control/control)
| Field | Effect |
|---|---|
| X-Port | port the launch card opens |
| X-Has-UI | show launch card |
| X-Auto-Start | autostart vs on-demand |
| X-Icon-Path | card icon (.png/.mp4) |
| X-Services | comma list of units; adds restart/stop buttons |
| X-Https | UI uses https URL |

Bump `Version:` in the package's control/control on every change, rebuild, reinstall.

## questnav-bridge
`questnav-bridge/` subscribes to QuestNav's protobuf topics
(`/QuestNav/frameData`, `/deviceData`, `/version`) and republishes chosen fields as plain
NT values under `/QuestNavBridge`, so dashboards and non-Java code can read them.
Pure Python stdlib (own NT4 client + protobuf decoder), nothing to install on the robot.

    ./build.sh questnav-bridge      # -> questnav-bridge/frc302-questnav-bridge_<ver>.ipk

Status page: http://robot.local:9011 (JSON at `/api/status`, lists every available source).

Pick outputs in `/etc/frc302-questnav-bridge.json` (kept across upgrades), then
`sudo systemctl restart frc302-questnav-bridge`. Each output is
`{"topic", "source", "type"}`; type is `double`, `int`, `boolean`, `string` or `double[]`;
strings take an optional Python `format`, e.g. `"{:.2f}"`.

| Sources | |
|---|---|
| `frame.x/y/z`, `frame.qw/qx/qy/qz` | Quest pose (m) and quaternion |
| `frame.roll/pitch/yaw` (rad), `frame.*_deg` | Same as WPILib Rotation3d getX/Y/Z |
| `frame.pose2d` | `[x, y, yaw_deg]` |
| `frame.is_tracking`, `frame.frame_count`, `frame.timestamp` | |
| `device.battery_percent`, `device.tracking_lost_counter` | |
| `version` | QuestNav app version |
| `bridge.status` | `tracking` / `not_tracking` / `stale` / `no_data` |
| `bridge.frame_age_ms`, `bridge.fps` | |

`only_when_tracking: true` holds `frame.*` outputs at their last good value while the Quest is
not tracking or frames are stale (`stale_after_ms`). This is the Quest's pose, not the robot's;
apply your mounting offset in robot code.

## pi5-vcan
For running the Systemcore image on a plain Raspberry Pi 5 (no CAN hardware): creates virtual
CAN buses `can_s0`..`can_s4` (CAN FD, mtu 72) at boot so software that expects them finds them.
Frames sent on a vcan only loop back to listeners on the same Pi; no real devices are reachable.
Does nothing unless `/proc/device-tree/model` contains `Raspberry Pi 5`, and never touches an
interface that already exists and is not a vcan, so it's harmless on a real Systemcore.

    ./build.sh pi5-vcan                       # -> pi5-vcan/frc302-pi5-vcan_<ver>.ipk
    /usr/local/bin/frc302-pi5-vcan/vcan.sh status

Settings in `/etc/frc302-pi5-vcan.conf` (interface names, CAN FD on/off, board check, `HEARTBEAT`,
`MAX_FAILED_BOOTS`). Needs the kernel's `vcan` module: check with `modinfo vcan` before installing.
Status page: http://robot.local:9050 (JSON at `/api/status`).

`robot_heartbeat` creates `/dev/mrccan`, which `MrcCommDaemon` (the Driver Station link, port 1740) and CTRE
Phoenix need. Its `can_sender` helper grabs every `can_s*` that exists when it loads, sends a frame on each every
20 ms, and refuses to load if there are none. Loaded after the vcans (0.1.4/0.1.5), the Pi 5 froze within minutes.
So at boot (`HEARTBEAT=1`) pi5-vcan first creates a decoy bus, `can_s9` (`HEARTBEAT_DUMMY`), keeps it down,
and loads the module. It grabs only the decoy and never sends anything, and the real buses are created after
that. `vcan.sh status` should show `frames_sent=0` everywhere and the decoy `down`. If the buses already
exist (e.g. installed on a running Pi), loading waits for the next reboot.

A vcan never reports its link state, so Linux shows it as `unknown` even while it's up. A real bus shows `up`,
and that is what Systemcore's system page, `robot.service` and `canbuswatchdog` check for. So after bringing the
buses up, `operup.py` sets their link state to `up` through rtnetlink. The kernel only allows that change from
`unknown`, never for a bus that is really down. `vcan.sh status` shows it as `link=up`.

**Boot-loop guard:** a boot counts as failed when it neither reached 5 minutes uptime nor shut down
cleanly, and the bootloader reports a watchdog reset (`/proc/device-tree/chosen/bootloader/rsts` bit 0x20).
Normal reboots and pulled batteries don't count. After `MAX_FAILED_BOOTS` (3) in a row, safe mode
latches: only the vcans are created, with no Limelight overrides and no heartbeat. The status page turns red.
Safe mode stays on across reboots, upgrades and reinstalls until you clear it:

    sudo /usr/local/bin/frc302-pi5-vcan/vcan.sh clear-safe-mode && sudo reboot

Manual off switch: `sudo touch /etc/frc302-pi5-vcan.disable` (same as safe mode until you delete it).
History: `/var/lib/frc302-pi5-vcan/boots.log`.

## terminal
Browser terminal at http://robot.local:9020 (xterm.js, bundled so it works offline).
Every session starts at a real `login:` prompt, so it's the same accounts and passwords as ssh,
and opening the page alone never gives a shell. The service runs as root because `/bin/login` needs it.
Other websites can't open sessions through your browser (Origin check). There's no TLS, so the
password crosses the network unencrypted; only use it on the robot's own network.

    ./build.sh terminal                       # -> terminal/frc302-terminal_<ver>.ipk

Settings in `/etc/frc302-terminal.json`: `port`, `bind` (e.g. `"127.0.0.1"`), `max_sessions`,
`command` (default `["/bin/login"]`), `check_origin`.

## cv-tuner
HSV and contour tuning for the USB cameras at http://robot.local:9030, using the OpenCV already in the
image. It reads the vision servers' full-size MJPEG streams (ports 5802/5812/5822/5832, about 5 fps), so
Limelight keeps its cameras. Click the target to pick a color, tune the sliders, then Export: values for a
Limelight Color pipeline (approximate), and a Python pipeline that runs the same detector.
Lock exposure, gain and white balance first. Presets are stored in your browser.

The Detect tab finds people and COCO's other 79 object classes with NanoDet (bundled, Apache 2.0), run on one
core by the image's own ONNX Runtime library (its cv2 is built without ONNX support). For robot code:
`GET /api/detections?cam=3&confidence=0.5&class=person`. Not a safety device.

    ./build.sh cv-tuner                       # -> cv-tuner/frc302-cv-tuner_<ver>.ipk

Settings in `/etc/frc302-cv-tuner.json`: `port`, `bind`, `stream_host`, `detect_threads`, `work_width` (images wider than
this are shrunk before tuning). There's no login: anyone on the robot's network can see the cameras here,
as they already can on the stream ports.

## power
Shutdown and reboot buttons at http://robot.local:9040 (press and hold). Uses `systemctl poweroff`, so services
stop and disks unmount cleanly. After shutdown, wait for the green activity LED to stay off before cutting power.
It does not check whether the robot is enabled: disable it first.

    ./build.sh power                          # -> power/frc302-power_<ver>.ipk

Settings in `/etc/frc302-power.json`: `port`, `bind`, `pin`. With no PIN (the default), anyone on the robot's
network can shut it down. After changing settings: `sudo systemctl restart frc302-power`.

The page also shows **how the last boot ended**. Pressing a button writes a record right away (who, when,
uptime). A small service, `frc302-power-marker`, notes when a shutdown gets past stopping services. On the next boot
both are combined with the previous boot's last log line:
- finished cleanly
- did not finish, with the line it was stuck on
- clean but from somewhere else (ssh, the web UI)
- power cut
- watchdog reset

History: `/var/lib/frc302-power/shutdowns.log`.

## spark-emu
Emulated REV SPARK MAX/Flex controllers on the pi5-vcan buses, so robot code that uses REVLib finds its
motors on a Pi 5. Without it, REVLib logs `Unable to get periodic status 0` and `not a SPARK MAX (is 0)`.
The status page is at http://robot.local:9060.

    ./build.sh spark-emu                      # -> spark-emu/frc302-spark-emu_<ver>.ipk

After installing, restart the robot program so REVLib finds the devices. The emulator:
- **Answers REVLib's handshake.** That covers firmware version (26.1.0; REVLib accepts 26–28), product ID (`0x2158` = MAX, `0x2159` = Flex), parameter reads, writes and types, reset and persist, status enables, motor interface and temperatures.
- **Sends `STATUS_0`–`STATUS_9`** at the periods REVLib sets. `STATUS_0`–`STATUS_2` are on by default; REVLib turns the others on.
- **Runs a motor model** for each device. It's a DC motor (NEO for MAX, Vortex for Flex), with no load beyond a time constant. Duty cycle, voltage and current commands drive it directly. Velocity, position, smart motion and MAXMotion commands run a PID using the gains and conversion factors the robot code configured, without motion profiling. Followers copy their leader, inverted if configured. Output drops to 0 when commands stop for 200 ms. Encoders report through `STATUS_2`.

Settings are in `/etc/frc302-spark-emu.json`. `buses` maps each bus to its device IDs per model. After changing settings, run `sudo systemctl restart frc302-spark-emu`.

**Safety.** The emulator never answers on real CAN hardware (`require_vcan`: an interface with `/sys/class/net/<if>/device` is refused), so it can't fight real SPARKs on a Systemcore.

**Not emulated:**
- enable/disable (the robot code already sends 0 while disabled)
- limit switches, absolute, alternate and analog sensors (they read 0)
- faults
- changing CAN IDs
- firmware updates

Requests it doesn't handle are listed on the page and in `journalctl -u frc302-spark-emu`. The protocol notes are in `docs/spark-can/`.

## Reference: SPARK CAN protocol
`docs/spark-can/` explains how REV SPARK MAX/Flex controllers talk on CAN, from our own captures. It includes:
- REV's frame database (`spark.public.dbc`, BSD-3)
- ID layout, startup handshake, status frames and links
- a `candump` log decoder

## Icons
Card icons (845x480 PNG) are drawn by `art/*.py` and rendered with headless Edge (Windows):

    pwsh art/render.ps1

That writes each PNG straight into its package's `overlay/usr/share/`. Bump the package
`Version:` afterwards so the robot picks up the new icon.

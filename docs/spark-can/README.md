# How REV SPARK motor controllers talk on CAN

Reference notes for reading SPARK MAX / SPARK Flex traffic and for emulating a SPARK on a vcan, e.g. on a
Pi 5 running the Systemcore image with `pi5-vcan`. The notes are based on:
- REV's own frame database, included here as `spark.public.dbc`
- captures of our 2026Year1Rebuilt robot code (REVLib 2027.0.0-alpha-6) on `can_s0`, taken 2026-12-09

| File | What it is |
|---|---|
| `spark.public.dbc` | REV's CAN database for SPARK firmware 25+: 329 frames with every signal's bit position, scale and units. Open it in any DBC tool (cantools, SavvyCAN, Vector CANdb++). |
| `LICENSE-REV.txt` | REV's BSD 3-Clause license for the DBC. |
| `decode_candump.py` | Summarizes a `candump -L` log with REV's frame names; `--api 2e0` prints a frame's layout. Stdlib Python. |

The DBC comes from REV's [node-revlog-converter](https://github.com/REVrobotics/node-revlog-converter),
`src/resources/spark.public.dbc`, commit `5528b4dc18bea41d1bf6ce788183f7f774494182` (2026-01-05).
Its SHA-256 is `a8bed79e1b55ece1631216624974b0a700b91458954c3e12ba1c938cd74de57d`. Copyright (c) 2025 REV Robotics,
BSD 3-Clause. To update it, download the file again from that repo and re-check this README's tables.

## CAN IDs

Every SPARK frame is a classic CAN frame (8 bytes max; no CAN FD seen) with a 29-bit extended ID in the
standard FRC layout ([WPILib: FRC CAN device specifications](https://docs.wpilib.org/en/stable/docs/software/can-devices/can-addressing.html)):

```
bits 28-24  device type    2 = motor controller
bits 23-16  manufacturer   5 = REV
bits 15-6   API            10 bits; REV's DBC names each one (class = API >> 4, index = API & 0xF)
bits 5-0    device number  the SPARK's CAN ID, 0-62 (63 = broadcast)
```

So `0x0205B803` = motor controller, REV, API `0x2e0` (`STATUS_0`), device 3. The DBC lists every frame with
device number 0, so to get the ID for device *n*, OR the DBC ID (minus bit 31, which only marks it as extended) with *n*.
A request and its reply use the **same ID**. REVLib sends every "get" request as a CAN **remote frame (RTR)**
of length 8, shown by `candump` as `02052600#R8`. The SPARK answers with an 8-byte data frame on that same ID.
For example, `GET_FIRMWARE_VERSION` works this way.

## What REVLib sends (from our captures)

Six SPARK MAXes (IDs 0-5). Chassis 0 and 2 get duty-cycle commands; 1 and 3 never get commands, so
they are probably followers. Vroom 4 and 5 use voltage control.

At startup, about 2.2 s after the robot program starts, for each device in turn:

| API | REV name | Data | Reply the SPARK sends |
|---|---|---|---|
| `0x002` to IDs 1-62, once | `DUTY_CYCLE_SETPOINT` | all zero | none (a zero command to every possible ID) |
| `0x098` | `GET_FIRMWARE_VERSION` | remote frame `#R8` (retried 6×) | same ID, 8 bytes: `MAJOR` u8, `MINOR` u8, `BUILD` u16 big-endian (DBC start bit 23, Motorola), `DEBUG_BUILD` u8, `HW_REV` u8, 2 reserved |
| `0x13d` | `READ_PARAMETER_154_AND_155` | remote frame `#R8` (retried 12×) | same ID, 8 bytes: two 32-bit values. REV's comment: SPARK MAX did not support this read in v25.0.0-prerelease.4 |
| `0x015` | `RESET_SAFE_PARAMETERS` | `c48d` (16-bit magic number, 0x8DC4) | `RESET_SAFE_PARAMETERS_RESPONSE` (API `0x016`), 1 byte `RESULT_CODE`. This is `configure(..., kResetSafeParameters, ...)` in robot code. |

While running, about every 20 ms per commanded device:

| API | REV name | Layout (little-endian) |
|---|---|---|
| `0x002` | `DUTY_CYCLE_SETPOINT` | bytes 0-3 float32 setpoint (-1..1); bytes 4-5 int16 arbitrary feedforward (×0.0009765923); bits 48-49 PID slot; bit 50 feedforward units |
| `0x005` | `VOLTAGE_SETPOINT` | same layout, setpoint in volts |

With nothing answering, REVLib logs `Unable to get periodic status 0 ... device ID n` and
`SparkMax object created for CAN Bus ID 0 Device ID n, which is not a SPARK MAX (is 0)`.

An observation about our code, separate from the protocol: in most 20 ms loops, devices 0 and 2 got **two**
duty-cycle frames back to back, first 0 and then the joystick value. Something sets the chassis to 0 every loop
just before the drive command does.

## What a SPARK sends on its own

These are status frames, sent periodically from each device. Firmware 25+ uses `STATUS_0`-`STATUS_9`.
"Periodic status 0" in REVLib's error is `STATUS_0`.

| API | Name | Contents |
|---|---|---|
| `0x2e0` | `STATUS_0` | applied output int16 ×3.082e-5 (bits 0-15); bus voltage u12 ×0.0073260 V (16-27); current u12 ×0.0366300 A (28-39); motor temperature u8 °C (40-47); limit-reached bits for hard forward/reverse and soft forward/reverse (48-51); inverted (52); primary heartbeat lock (53); **SPARK model, 4 bits (54-57): 1 = Flex, 2 = MAX**. The public DBC calls bits 54-63 reserved, but REVLib 2027 reads the model there and logs `Received invalid model 0 in status 0` if it's missing. |
| `0x2e1` | `STATUS_1` | active faults (bits 0-7), warnings (16-23), sticky faults (24-31), sticky warnings (40-47), is-follower (48) |
| `0x2e2` | `STATUS_2` | primary encoder velocity float32 (bytes 0-3), position float32 (bytes 4-7). This is what `GetEncoder()` reads. |
| `0x2e3` | `STATUS_3` | analog sensor |
| `0x2e4` | `STATUS_4` | external / alternate encoder |
| `0x2e5`-`0x2e6` | `STATUS_5`, `STATUS_6` | duty-cycle absolute encoder |
| `0x2e7`-`0x2e9` | `STATUS_7`-`STATUS_9` | closed-loop and MAXMotion diagnostics |
| `0x060` | `LEGACY_STATUS_0` | only tells pre-2025 software that a SPARK is present |
| `0x2f0` | `UNIQUE_ID_BROADCAST` | the device's unique ID, sent irregularly so duplicate CAN IDs can be detected |

Other frames to know about:
- `SET_STATUSES_ENABLED` (`0x010`) and its response (`0x011`)
- `PARAMETER_WRITE_RESPONSE` (`0x0e1`)
- `READ_PARAMETER_x_AND_y` and `WRITE_PARAMETER_x_AND_y`, for paired parameter access
- `GET_PARAMETER_*_TYPES` (`0x0d0`-`0x0df`)
- `SECONDARY_HEARTBEAT` (`0x0b2`), a 64-bit mask of which SPARKs are enabled
- follower start and stop, with their responses (`0x1f1`, `0x1f3`)

The DBC has the full layout of each; `python decode_candump.py log --api <hex>` prints it.

## How REVLib identifies a SPARK (from REVLib 2027.0.0-alpha-6's driver)

- **Firmware:** `GET_FIRMWARE_VERSION` must answer major 26-28, i.e. (major<<24 | minor<<16 | build) > `0x19FFFFFF`,
  and major ≤ 28. Older firmware gives "too old"; newer gives "too new".
- **Product ID:** parameter 155 must be `0x2158` (SPARK MAX) or `0x2159` (SPARK Flex). Anything else gives
  "which is not a SPARK MAX (is 0)".
- **`STATUS_0` model field:** bits 54-57 must match.
- **Status periods:** after creating a device, REVLib reads parameters 158-165, 199 and 224 (`Status0Period`-`Status9Period`).
- **Parameter types:** codes are int32 0, uint32 1, float 2, bool 3.

Parameter IDs and types are in REVLib's `rev/config/SparkParameters.h`.

## Followers

`config.Follow(leader, inverted)` writes `FollowerModeLeaderId` (194) and `FollowerModeIsInverted` (195), then
sends `START_FOLLOWER_MODE`. A following SPARK ignores setpoints sent to it until `STOP_FOLLOWER_MODE`.
Parameter 194 is the plain leader device number (seen on the bus: `Follow(2, true)` writes `0x2`). **0 means "not
following":** `Follow(0, true)` writes 0 and REVLib then sends `STOP_FOLLOWER_MODE` instead of
`START_FOLLOWER_MODE`. The firmware also only auto-starts follow mode on boot when 194 is non-zero. So a SPARK
at CAN ID 0 can't be a leader. REV recommends not using ID 0 at all, since that's the factory default.

## Enabling

On a roboRIO or Systemcore, a SPARK only drives its outputs while it hears the robot's heartbeat. On
Systemcore that heartbeat comes from the kernel's `can_sender` / `robot_heartbeat` modules, not from REVLib
(see `pi5-vcan` in the main README). `SECONDARY_HEARTBEAT` is respected only when the SPARK isn't locked to the
universal or primary heartbeat (`STATUS_0` bit 53 shows the lock). An emulator on a Pi can use
`/dev/mrccan/enabledro` (robot enabled or not) instead.

## Still unknown

- **How REVLib decides "is a SPARK MAX (is 0)":** likely `HW_REV` in the firmware reply or parameters 154/155.
  To be worked out by testing.
- **What REVLib requests once devices answer:** likely more parameter reads and writes, or `SET_STATUSES_ENABLED`.
  The DBC defines those frames; capture again once something answers.
- **Parameter numbering in firmware 25:** the older community list
  ([sparkcan](https://github.com/grayson-arendt/sparkcan), `SparkBase.hpp`) has 154 = duty-cycle zero offset, which may
  not match.

## Capturing

On the robot, `candump` is in the image. BusyBox there has no `timeout`, so stop it with a kill:

```sh
candump -L can_s0 > /home/systemcore/capture.log &  p=$!;  sleep 60;  kill -INT $p
```

Restart the robot program during the capture (`sudo systemctl restart robot`) to record REVLib's startup.

## Links

- [REV `spark.public.dbc` (node-revlog-converter)](https://github.com/REVrobotics/node-revlog-converter/blob/HEAD/src/resources/spark.public.dbc), the source of the DBC here
- [REV docs: SPARK MAX control interfaces](https://docs.revrobotics.com/brushless/spark-max/control-interfaces), CAN basics and status frames
- [REV docs: SPARK MAX configuration parameters](https://docs.revrobotics.com/brushless/spark-max/parameters)
- [WPILib: FRC CAN device specifications](https://docs.wpilib.org/en/stable/docs/software/can-devices/can-addressing.html), the 29-bit ID layout
- [grayson-arendt/sparkcan](https://github.com/grayson-arendt/sparkcan) (MIT), a Linux SocketCAN library for SPARK MAX/Flex, with the older status 0-4 frames and the firmware reply
- [REVrobotics/cantools](https://github.com/REVrobotics/cantools), REV's fork of the Python DBC library

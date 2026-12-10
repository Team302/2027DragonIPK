#!/usr/bin/env python3
"""FRC 302 SPARK MAX / SPARK Flex emulator for virtual CAN buses.

Answers REVLib's handshake on vcan (firmware version, product ID, parameter reads/writes, resets, status
enables), sends the periodic STATUS_0..STATUS_9 frames, and runs a simple motor model, so robot code sees
"motors" on a Pi 5 that has no real CAN. Frame layouts come from REV's spark.public.dbc; see
docs/spark-can/README.md in the package repo. Stdlib only.

Config: /etc/frc302-spark-emu.json (or the path given as the first argument). Status page: port 9060.
Safety: by default it refuses any interface that is real hardware (has /sys/class/net/<if>/device), so it
can never answer for, or fight with, real SPARKs.
"""
import json
import math
import os
import select
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = sys.argv[1] if len(sys.argv) > 1 else "/etc/frc302-spark-emu.json"
WWW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
DEFAULTS = {
    "buses": {"can_s0": {"max": [0, 1, 2, 3, 4, 5], "flex": []}},
    "firmware": "26.1.0",
    "command_timeout_ms": 200,
    "bus_voltage": 12.0,
    "port": 9060,
    "require_vcan": True,
    "log_unknown": True,
}

# --- CAN ids (FRC layout: type 2 = motor controller, manufacturer 5 = REV) --------------------------------
EFF = 0x80000000
RTR = 0x40000000  # REVLib sends every "get" request as a remote frame (candump: #R8); treat it as empty
REV_BASE = 0x02050000
REV_MASK = 0x1FFF0000
FRAME = struct.Struct("=IB3x8s")  # struct can_frame (classic CAN)


def can_id(api, dev):
    return REV_BASE | (api << 6) | dev


# APIs (REV names from spark.public.dbc)
VELOCITY, DUTY, SMART_VEL, POSITION, VOLTAGE, CURRENT, SMART_MOTION, MM_POS, MM_VEL = 0x000, 0x002, 0x003, \
    0x004, 0x005, 0x006, 0x007, 0x008, 0x009
SETPOINTS = {VELOCITY: "velocity", DUTY: "duty cycle", SMART_VEL: "smart velocity", POSITION: "position",
             VOLTAGE: "voltage", CURRENT: "current", SMART_MOTION: "smart motion", MM_POS: "MAXMotion position",
             MM_VEL: "MAXMotion velocity"}
SET_STATUSES_ENABLED, SET_STATUSES_ENABLED_RESP = 0x010, 0x011
PERSIST_RESP, RESET_SAFE, RESET_SAFE_RESP, FACTORY_RESET, FACTORY_RESET_RESP = 0x014, 0x015, 0x016, 0x017, 0x018
CLEAR_FAULTS, IDENTIFY_UNIQUE, IDENTIFY, LED_SYNC = 0x06E, 0x076, 0x077, 0x093
GET_FIRMWARE = 0x098
SET_ENCODER_POS, SET_I_ACCUM, SET_ANALOG_POS, SET_ALT_POS, SET_DC_POS = 0x0A0, 0x0A2, 0x0A3, 0x0A4, 0x0A5
SECONDARY_HEARTBEAT = 0x0B2
GET_TEMPERATURES, GET_MOTOR_INTERFACE = 0x0C0, 0x0C5
GET_TYPES_FIRST, GET_TYPES_LAST = 0x0D0, 0x0DF
PARAM_WRITE, PARAM_WRITE_RESP = 0x0E0, 0x0E1
READ_PAIR_FIRST, READ_PAIR_LAST = 0x0F0, 0x16F
WRITE_PAIR_FIRST, WRITE_PAIR_LAST = 0x170, 0x1EF
START_FOLLOWER, START_FOLLOWER_RESP, STOP_FOLLOWER, STOP_FOLLOWER_RESP = 0x1F0, 0x1F1, 0x1F2, 0x1F3
STATUS_FIRST = 0x2E0  # STATUS_0 .. STATUS_9 = 0x2E0 .. 0x2E9
PERSIST = 0x3FF
IGNORED = {CLEAR_FAULTS, IDENTIFY_UNIQUE, IDENTIFY, LED_SYNC, SECONDARY_HEARTBEAT, SET_I_ACCUM, SET_ANALOG_POS,
           SET_ALT_POS, SET_DC_POS}

PRODUCT_ID = {"max": 0x2158, "flex": 0x2159}  # what REVLib's GetSparkModelFromProductId accepts
# Simple DC motor models: NEO (SPARK MAX) and NEO Vortex (SPARK Flex)
MOTORS = {"max": {"kv": 473.0, "r": 0.114, "tau": 0.08}, "flex": {"kv": 565.0, "r": 0.0857, "tau": 0.06}}

# --- parameters (ids and types from REVLib 2027 SparkParameters.h; type codes: int32 0, uint32 1, float 2,
# bool 3, the order of REVLib's ParameterType variant) ----------------------------------------------------
U, F, B = 1, 2, 3
PARAMS = {
    0: ("CANID", U, 0), 1: ("InputMode", U, 1), 2: ("MotorType", U, 1), 3: ("CommutationAdvance", F, 0.0),
    5: ("ControlType", U, 0), 6: ("IdleMode", U, 0), 7: ("InputDeadband", F, 0.05),
    9: ("ClosedLoopControlSensor", U, 1), 10: ("PolePairs", U, 7), 11: ("CurrentChop", F, 115.0),
    12: ("CurrentChopCycles", U, 0),
    45: ("Inverted", B, 0), 50: ("LimitSwitchFwdPolarity", B, 0), 51: ("LimitSwitchRevPolarity", B, 0),
    52: ("HardLimitFwdEn", U, 1), 53: ("HardLimitRevEn", U, 1), 54: ("SoftLimitFwdEn", B, 0),
    55: ("SoftLimitRevEn", B, 0), 56: ("OpenLoopRampRate", F, 0.0), 57: ("LegacyFollowerID", U, 0),
    58: ("LegacyFollowerConfig", U, 0), 59: ("SmartCurrentStallLimit", U, 80), 60: ("SmartCurrentFreeLimit", U, 20),
    61: ("SmartCurrentConfig", U, 10000), 62: ("SmartCurrentReserved", U, 0), 63: ("MotorKv", U, 473),
    69: ("EncoderCountsPerRev", U, 42), 70: ("EncoderAverageDepth", U, 64), 71: ("EncoderSampleDelta", U, 32),
    72: ("EncoderInverted", B, 0), 74: ("VoltageCompensationMode", U, 0), 75: ("CompensatedNominalVoltage", F, 0.0),
    112: ("PositionConversionFactor", F, 1.0), 113: ("VelocityConversionFactor", F, 1.0),
    114: ("ClosedLoopRampRate", F, 0.0), 115: ("SoftLimitForward", F, 0.0), 116: ("SoftLimitReverse", F, 0.0),
    119: ("AnalogPositionConversion", F, 1.0), 120: ("AnalogVelocityConversion", F, 1.0),
    121: ("AnalogAverageDepth", U, 0), 122: ("AnalogSensorMode", U, 0), 123: ("AnalogInverted", B, 0),
    124: ("AnalogSampleDelta", U, 0), 127: ("CompatibilityPortConfig", U, 0), 128: ("AltEncoderCountsPerRev", U, 4096),
    129: ("AltEncoderAverageDepth", U, 64), 130: ("AltEncoderSampleDelta", U, 0), 131: ("AltEncoderInverted", B, 0),
    132: ("AltEncoderPositionConversion", F, 1.0), 133: ("AltEncoderVelocityConversion", F, 1.0),
    136: ("UvwSensorSampleRate", F, 0.0), 137: ("UvwSensorAverageDepth", U, 0), 138: ("NumParameters", U, 227),
    139: ("DutyCyclePositionFactor", F, 1.0), 140: ("DutyCycleVelocityFactor", F, 1.0),
    141: ("DutyCycleInverted", B, 0), 142: ("DutyCycleSensorMode", U, 0), 143: ("DutyCycleAverageDepth", U, 0),
    144: ("DutyCycleRangeOffset", F, 0.0), 145: ("DutyCycleOffsetLegacy", F, 0.0),
    149: ("PositionPIDWrapEnable", B, 0), 150: ("PositionPIDMinInput", F, 0.0), 151: ("PositionPIDMaxInput", F, 0.0),
    152: ("DutyCycleZeroCentered", B, 0), 153: ("DutyCycleSensorPrescaler", U, 0), 154: ("DutyCycleOffset", F, 0.0),
    155: ("ProductId", U, 0), 156: ("DeviceMajorVersion", U, 0), 157: ("DeviceMinorVersion", U, 0),
    158: ("Status0Period", U, 10), 159: ("Status1Period", U, 20), 160: ("Status2Period", U, 20),
    161: ("Status3Period", U, 50), 162: ("Status4Period", U, 20), 163: ("Status5Period", U, 200),
    164: ("Status6Period", U, 200), 165: ("Status7Period", U, 20),
    194: ("FollowerModeLeaderId", U, 0), 195: ("FollowerModeIsInverted", B, 0),
    196: ("DutyCycleEncoderStartPulseUs", F, 0.0), 197: ("DutyCycleEncoderEndPulseUs", F, 0.0),
    198: ("ParamTableVersion", U, 0), 199: ("Status8Period", U, 20), 201: ("LimitSwitchPositionSensor", U, 0),
    202: ("LimitSwitchFwdPosition", F, 0.0), 203: ("LimitSwitchRevPosition", F, 0.0),
    224: ("Status9Period", U, 20), 226: ("DetachedEncoderDeviceID", U, 0),
}
for _s in range(4):  # closed-loop slots 0..3
    _b = 13 + 8 * _s
    for _i, _n in enumerate(("P", "I", "D", "V", "IZone", "DFilter")):
        PARAMS[_b + _i] = (f"{_n}_{_s}", F, 0.0)
    PARAMS[_b + 6] = (f"OutputMin_{_s}", F, -1.0)
    PARAMS[_b + 7] = (f"OutputMax_{_s}", F, 1.0)
    PARAMS[96 + 4 * _s] = (f"IMaxAccum_{_s}", F, 0.0)
    PARAMS[97 + 4 * _s] = (f"AllowedClosedLoopError_{_s}", F, 0.0)
    for _i, _n in enumerate(("MAXMotionCruiseVelocity", "MAXMotionMaxAccel", "MAXMotionMaxJerk",
                             "MAXMotionAllowedProfileError")):
        PARAMS[166 + 5 * _s + _i] = (f"{_n}_{_s}", F, 0.0)
    PARAMS[170 + 5 * _s] = (f"MAXMotionPositionMode_{_s}", U, 0)
    for _i, _n in enumerate(("S", "A", "G", "Cos", "CosRatio")):
        PARAMS[204 + 5 * _s + _i] = (f"{_n}_{_s}", F, 0.0)
for _k in range(10):  # ForceEnableStatus_0..9
    PARAMS[(186 + _k) if _k < 8 else (200 if _k == 8 else 225)] = (f"ForceEnableStatus_{_k}", B, 0)
STATUS_PERIOD_PARAM = [158, 159, 160, 161, 162, 163, 164, 165, 199, 224]
FORCE_ENABLE_PARAM = [186, 187, 188, 189, 190, 191, 192, 193, 200, 225]
# kept by Reset Safe Parameters (REV: CAN ID, motor type, idle mode, PWM input deadband, duty cycle offset)
SAFE_KEEP = {0, 2, 6, 7, 154, 155, 156, 157, 138, 198}


def f2u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def u2f(u):
    return struct.unpack("<f", struct.pack("<I", u & 0xFFFFFFFF))[0]


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


class Spark:
    """One emulated SPARK: parameters, last command, motor state and status timing."""

    def __init__(self, emu, bus, dev, model):
        self.emu, self.bus, self.dev, self.model = emu, bus, dev, model
        self.motor = MOTORS[model]
        self.params = {}
        self.reset(keep=set())
        self.mode, self.setpoint, self.ff, self.slot = "none", 0.0, 0.0, 0
        self.last_cmd = 0.0
        self.applied = 0.0      # duty cycle -1..1 actually applied
        self.rpm = 0.0          # motor velocity
        self.rot = 0.0          # motor position (rotations)
        self.amps = 0.0
        self.i_accum = 0.0
        self.prev_err = 0.0
        self.following = False
        self.ignored_setpoints = 0
        self.enabled_mask = 0b111  # STATUS_0..2 on; REVLib turns others on with SET_STATUSES_ENABLED
        self.next_due = [0.0] * 10
        self.rx = self.tx = 0
        self.answered = set()  # request names answered at least once (for the status page)

    # -- parameters --
    def reset(self, keep):
        old = dict(self.params)
        for pid, (_, typ, default) in PARAMS.items():
            self.params[pid] = f2u(default) if typ == F else int(default)
        self.params[0] = self.dev
        self.params[155] = PRODUCT_ID[self.model]
        self.params[156], self.params[157] = self.emu.fw[0], self.emu.fw[1]
        if self.model == "flex":
            self.params[63] = 565
        for pid in keep:
            if pid in old:
                self.params[pid] = old[pid]

    def pf(self, pid):
        return u2f(self.params.get(pid, 0))

    def ptype(self, pid):
        return PARAMS[pid][1] if pid in PARAMS else U

    # -- conversions --
    def pos_user(self):
        return self.rot * (self.pf(112) or 1.0)

    def vel_user(self):
        return self.rpm * (self.pf(113) or 1.0)

    # -- control --
    def command(self, api, data, now):
        sp = u2f(int.from_bytes(data[0:4], "little"))
        ff_raw = int.from_bytes(data[4:6], "little", signed=True) * 0.0009765923
        bits = int.from_bytes(data[6:8], "little")
        self.slot = bits & 0x3
        ff_units_duty = (bits >> 2) & 1
        if math.isnan(sp) or math.isinf(sp):
            sp = 0.0
        if SETPOINTS[api] != self.mode:
            self.i_accum = 0.0
        self.mode, self.setpoint = SETPOINTS[api], sp
        self.ff = ff_raw if ff_units_duty else ff_raw / self.emu.vbus
        self.last_cmd = now

    def control(self, now, dt):
        """Work out the applied duty cycle for this tick."""
        if self.following:
            leader = self.emu.devices.get((self.bus, self.params.get(194, 0) & 0x3F))
            out = leader.applied if leader is not None and leader is not self else 0.0
            return -out if self.params.get(195) else out
        if self.mode == "none" or now - self.last_cmd > self.emu.timeout:
            return 0.0  # a real SPARK stops when commands stop
        s = 13 + 8 * self.slot
        p, i, d, v = self.pf(s), self.pf(s + 1), self.pf(s + 2), self.pf(s + 3)
        lo, hi = self.pf(s + 6), self.pf(s + 7)
        if self.mode == "duty cycle":
            out = self.setpoint
        elif self.mode == "voltage":
            out = self.setpoint / self.emu.vbus
        elif self.mode == "current":
            out = self.setpoint * self.motor["r"] / self.emu.vbus + self.rpm / self.motor["kv"] / self.emu.vbus
        else:  # closed loop on velocity or position, with REV's gains (units = the conversion factors)
            meas = self.vel_user() if "velocity" in self.mode else self.pos_user()
            err = self.setpoint - meas
            self.i_accum += err * dt
            deriv = (err - self.prev_err) / dt if dt > 0 else 0.0
            self.prev_err = err
            out = p * err + i * self.i_accum + d * deriv + (v * self.setpoint if "velocity" in self.mode else 0.0)
            out = clamp(out, lo if lo < hi else -1.0, hi if lo < hi else 1.0)
        return clamp(out + self.ff, -1.0, 1.0)

    def physics(self, dt):
        volts = self.applied * self.emu.vbus
        kv, r, tau = self.motor["kv"], self.motor["r"], self.motor["tau"]
        target = volts * kv
        self.rpm += (target - self.rpm) * (1.0 - math.exp(-dt / tau))
        self.rot += self.rpm / 60.0 * dt
        limit = float(self.params.get(59, 80) or 80)
        self.amps = clamp(abs(volts - self.rpm / kv) / r, 0.0, limit) + (1.8 if abs(self.rpm) > 1 else 0.0)

    # -- status frames --
    def status(self, k):
        if k == 0:
            out = int(clamp(round(self.applied / 3.082369457075716e-5), -32768, 32767)) & 0xFFFF
            volts = int(clamp(round(self.emu.vbus / 0.0073260073260073), 0, 4095))
            amps = int(clamp(round(self.amps / 0.0366300366300366), 0, 4095))
            # bits 54-57: SPARK model (1 Flex, 2 MAX). REV's public DBC calls them reserved, but REVLib 2027 checks
            # them ("Received invalid model 0 in status 0").
            model = 2 if self.model == "max" else 1
            v = out | volts << 16 | amps << 28 | 25 << 40 | (1 if self.params.get(45) else 0) << 52 | model << 54
            return v.to_bytes(8, "little")
        if k == 1:
            return ((1 if self.following else 0) << 48).to_bytes(8, "little")
        if k == 2:
            return struct.pack("<ff", self.vel_user(), self.pos_user())
        return bytes(8)  # analog / alternate / absolute encoders and closed-loop diagnostics: nothing attached

    def status_enabled(self, k):
        return (self.enabled_mask >> k) & 1 or self.params.get(FORCE_ENABLE_PARAM[k], 0)

    def snapshot(self, now):
        return {"bus": self.bus, "id": self.dev, "model": "SPARK MAX" if self.model == "max" else "SPARK Flex",
                "mode": self.mode if self.mode == "none" or now - self.last_cmd <= self.emu.timeout or self.following
                else self.mode + " (timed out)",
                "following": self.params.get(194, 0) & 0x3F if self.following else None,
                "setpoint": round(self.setpoint, 4), "applied": round(self.applied, 4),
                "rpm": round(self.rpm, 1), "position": round(self.pos_user(), 3), "velocity": round(self.vel_user(), 3),
                "amps": round(self.amps, 1), "statuses": [k for k in range(10) if self.status_enabled(k)],
                "answered": sorted(self.answered), "rx": self.rx, "tx": self.tx}


class Emulator:
    def __init__(self, conf):
        self.conf = conf
        self.fw = [int(x) for x in str(conf["firmware"]).split(".")] + [0, 0]
        self.timeout = conf["command_timeout_ms"] / 1000.0
        self.vbus = float(conf["bus_voltage"])
        self.devices = {}
        for bus, models in conf["buses"].items():
            for model, ids in models.items():
                for dev in ids:
                    if model in PRODUCT_ID and 0 <= int(dev) <= 62:
                        self.devices[(bus, int(dev))] = Spark(self, bus, int(dev), model)
        self.send = None  # set by the transport: send(bus, can_id, data)
        self.unknown = {}
        self.events = []
        self.started = time.time()
        self.bus_state = {}

    def log(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.events = (self.events + [line])[-40:]
        print(msg, flush=True)

    def reply(self, d, api, data):
        self.send(d.bus, can_id(api, d.dev), bytes(data))
        d.tx += 1

    def receive(self, bus, cid, data, now):
        """Handle one REV motor-controller frame from the robot code."""
        api, dev = (cid >> 6) & 0x3FF, cid & 0x3F
        d = self.devices.get((bus, dev))
        if d is None:
            return
        d.rx += 1
        n = len(data)
        if api in SETPOINTS and n == 8:
            if d.following:  # REV: a follower only listens to its own setpoints again after Stop Follower Mode
                if not d.ignored_setpoints:
                    self.log(f"{bus} #{dev}: ignoring setpoints sent to it while following")
                d.ignored_setpoints += 1
            else:
                d.command(api, data, now)
        elif api == GET_FIRMWARE and n == 0:
            build = self.fw[2]
            self.reply(d, api, [self.fw[0], self.fw[1], build >> 8 & 0xFF, build & 0xFF, 0, 0, 0, 0])
            self.mark(d, "firmware version")
        elif READ_PAIR_FIRST <= api <= READ_PAIR_LAST and n == 0:
            first = (api - READ_PAIR_FIRST) * 2
            self.reply(d, api, struct.pack("<II", d.params.get(first, 0), d.params.get(first + 1, 0)))
            self.mark(d, "parameter reads")
        elif WRITE_PAIR_FIRST <= api <= WRITE_PAIR_LAST and n == 8:
            first = (api - WRITE_PAIR_FIRST) * 2
            a, b = struct.unpack("<II", data)
            self.write_param(d, first, a)
            self.write_param(d, first + 1, b)
        elif api == PARAM_WRITE and n >= 5:
            self.write_param(d, data[0], int.from_bytes(data[1:5], "little"))
        elif GET_TYPES_FIRST <= api <= GET_TYPES_LAST and n == 0:
            first = (api - GET_TYPES_FIRST) * 16
            v = 0
            for i in range(16):
                v |= (d.ptype(first + i) & 0xF) << (4 * i)
            self.reply(d, api, v.to_bytes(8, "little"))
            self.mark(d, "parameter types")
        elif api == RESET_SAFE and n >= 2:
            d.reset(keep=SAFE_KEEP)
            self.reply(d, RESET_SAFE_RESP, [0])
            self.mark(d, "reset safe parameters")
        elif api == FACTORY_RESET and n >= 2:
            d.reset(keep={0})
            self.reply(d, FACTORY_RESET_RESP, [0])
            self.mark(d, "factory reset")
        elif api == PERSIST and n >= 2:
            self.reply(d, PERSIST_RESP, [0])
            self.mark(d, "persist parameters")
        elif api == SET_STATUSES_ENABLED and n >= 4:
            mask, bits = struct.unpack("<HH", data[:4])
            d.enabled_mask = (d.enabled_mask & ~mask) | (bits & mask)
            self.reply(d, SET_STATUSES_ENABLED_RESP, struct.pack("<BHH", 0, mask, d.enabled_mask & 0xFFFF))
            self.mark(d, "status enables")
        elif api == GET_MOTOR_INTERFACE and n == 0:
            self.reply(d, api, [0, 0, 1])  # interface 0 (no dock), primary sensor 1 (hall / built-in encoder)
            self.mark(d, "motor interface")
        elif api == GET_TEMPERATURES and n == 0:
            self.reply(d, api, [25, 30, 28, 0, 0, 0, 0, 0b111])
            self.mark(d, "temperatures")
        elif api == START_FOLLOWER:
            d.following = True
            self.reply(d, START_FOLLOWER_RESP, [0])
            self.log(f"{bus} #{dev}: following #{d.params.get(194, 0) & 0x3F}"
                     f"{' inverted' if d.params.get(195) else ''}")
        elif api == STOP_FOLLOWER:
            d.following = False
            self.log(f"{bus} #{dev}: stopped following")
            self.reply(d, STOP_FOLLOWER_RESP, [])
        elif api == SET_ENCODER_POS and n >= 4:
            raw = int.from_bytes(data[0:4], "little", signed=True)
            pos = u2f(raw) if n < 5 or data[4] == 2 else float(raw)
            d.rot = pos / (d.pf(112) or 1.0)
        elif api in IGNORED:
            pass
        elif self.conf.get("log_unknown", True):
            key = (api, n)
            if key not in self.unknown:
                self.log(f"{bus} #{dev}: unhandled request api={api:#05x} len={n} data={data.hex()}")
            self.unknown[key] = self.unknown.get(key, 0) + 1

    def mark(self, d, what):
        if what not in d.answered:
            d.answered.add(what)
            self.log(f"{d.bus} #{d.dev}: answered {what}")

    def write_param(self, d, pid, value):
        if pid == 0 and value != d.dev:
            value = d.dev  # changing the CAN ID isn't emulated
        if pid in (155, 156, 157, 138, 198):
            value = d.params.get(pid, 0)  # read-only identity
        d.params[pid] = value & 0xFFFFFFFF
        if pid in (57, 58, 194, 195):  # follower setup: log the raw value (leader ID encoding is unconfirmed)
            self.log(f"{d.bus} #{d.dev}: {PARAMS[pid][0]} = {value:#x}")
        if pid in STATUS_PERIOD_PARAM:
            d.next_due[STATUS_PERIOD_PARAM.index(pid)] = 0.0
        self.reply(d, PARAM_WRITE_RESP, struct.pack("<BBIB", pid & 0xFF, d.ptype(pid), d.params[pid], 0))
        self.mark(d, "parameter writes")

    def tick(self, now, dt):
        """Run the motor model and send every status frame that is due. Returns seconds to the next one."""
        for d in self.devices.values():
            d.applied = d.control(now, dt)
        for d in self.devices.values():
            d.physics(dt)
        soonest = 0.005
        for d in self.devices.values():
            for k in range(10):
                if not d.status_enabled(k):
                    continue
                period = max(d.params.get(STATUS_PERIOD_PARAM[k], 20), 1) / 1000.0
                if now >= d.next_due[k]:
                    d.next_due[k] = now + period if now - d.next_due[k] > period else d.next_due[k] + period
                    self.reply(d, STATUS_FIRST + k, d.status(k))
                soonest = min(soonest, d.next_due[k] - now)
        return max(soonest, 0.001)

    def snapshot(self):
        now = time.monotonic()
        return {"uptime_s": round(time.time() - self.started), "firmware": ".".join(map(str, self.fw[:3])),
                "devices": [d.snapshot(now) for d in self.devices.values()],
                "unknown": [{"api": f"{a:#05x}", "len": n, "count": c} for (a, n), c in sorted(self.unknown.items())],
                "events": self.events, "buses": self.bus_state}


def parse(raw):
    """struct can_frame -> (29-bit id, data) for extended frames; a remote (RTR) request has no data."""
    if len(raw) < FRAME.size:
        return None
    cid, n, data = FRAME.unpack(raw[:FRAME.size])
    if not cid & EFF:
        return None
    return cid & 0x1FFFFFFF, b"" if cid & RTR else data[:n]


class Transport:
    """One raw SocketCAN socket per bus, filtered to REV motor-controller frames."""

    def __init__(self, emu):
        self.emu, self.socks, self.bus_of = emu, {}, {}
        emu.bus_state = {b: "waiting" for b in emu.conf["buses"]}
        emu.send = self.send

    def is_vcan(self, bus):
        return not os.path.exists(f"/sys/class/net/{bus}/device")

    def open_missing(self):
        for bus in self.emu.conf["buses"]:
            if bus in self.socks or not os.path.exists(f"/sys/class/net/{bus}"):
                continue
            if self.emu.conf.get("require_vcan", True) and not self.is_vcan(bus):
                if self.emu.bus_state.get(bus) != "refused":
                    self.emu.log(f"{bus} is real CAN hardware: not emulating there (require_vcan)")
                self.emu.bus_state[bus] = "refused"
                continue
            try:
                s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
                s.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER,
                             struct.pack("=II", REV_BASE | EFF, REV_MASK | EFF))
                s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
                s.bind((bus,))
                s.setblocking(False)
            except OSError as e:
                self.emu.bus_state[bus] = f"error: {e}"
                continue
            self.socks[bus] = s
            self.bus_of[s.fileno()] = bus
            self.emu.bus_state[bus] = "emulating"
            self.emu.log(f"{bus}: emulating " + ", ".join(
                f"#{d.dev}" for d in self.emu.devices.values() if d.bus == bus))

    def send(self, bus, cid, data):
        s = self.socks.get(bus)
        if s is None:
            return
        try:
            s.send(FRAME.pack(cid | EFF, len(data), data.ljust(8, b"\0")))
        except OSError:
            pass  # bus down or queue full: drop, like a real bus with nobody listening

    def run(self):
        last = time.monotonic()
        next_open = 0.0
        wait = 0.001
        while True:
            now = time.monotonic()
            if now >= next_open:
                self.open_missing()
                next_open = now + 2.0
            ready = select.select(list(self.socks.values()), [], [], wait)[0] if self.socks else (time.sleep(wait) or [])
            now = time.monotonic()
            for s in ready:
                for _ in range(256):
                    try:
                        raw = s.recv(FRAME.size)
                    except BlockingIOError:
                        break
                    except OSError:
                        bus = self.bus_of.pop(s.fileno(), None)
                        self.socks.pop(bus, None)
                        s.close()
                        self.emu.bus_state[bus] = "waiting"
                        self.emu.log(f"{bus}: socket error, reopening")
                        break
                    frame = parse(raw)
                    if frame:
                        self.emu.receive(self.bus_of[s.fileno()], frame[0], frame[1], now)
            dt = now - last
            if dt >= 0.001:
                wait = self.emu.tick(now, dt)
                last = now


def serve(emu, port):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/api/status"):
                body, ctype = json.dumps(emu.snapshot()).encode(), "application/json"
            elif self.path in ("/", "/index.html"):
                body, ctype = open(WWW, "rb").read(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("", port), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def load_conf(path):
    conf = dict(DEFAULTS)
    try:
        conf.update(json.load(open(path)))
    except FileNotFoundError:
        print(f"{path} not found, using defaults", flush=True)
    return conf


def main():
    conf = load_conf(CONF)
    emu = Emulator(conf)
    t = Transport(emu)
    serve(emu, int(conf["port"]))
    emu.log(f"SPARK emulator: {len(emu.devices)} devices, firmware {conf['firmware']}, status page :{conf['port']}")
    t.run()


if __name__ == "__main__":
    main()

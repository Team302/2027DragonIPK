"""Minimal protobuf wire decoder + QuestNav message unpacking (no protobuf library needed).

Field numbers come from QuestNav's protos/ (data.proto, geometry3d.proto).
proto3 omits fields equal to their default (0 / false / empty), so every getter defaults.
"""
import math, struct

def _varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7F) << s
        if c < 0x80:
            return r, i
        s += 7

def fields(b):
    """bytes -> {field_number: [value, ...]}; varints as int, fixed as raw bytes, len-delimited as bytes."""
    out, i, n = {}, 0, len(b)
    while i < n:
        key, i = _varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            v, i = b[i:i + 8], i + 8
        elif wt == 2:
            ln, i = _varint(b, i)
            v, i = b[i:i + ln], i + ln
        elif wt == 5:
            v, i = b[i:i + 4], i + 4
        else:
            raise ValueError(f"unsupported wire type {wt}")
        out.setdefault(num, []).append(v)
    return out

def _last(f, num, default):
    return f[num][-1] if num in f else default

def _double(f, num):
    v = _last(f, num, None)
    return struct.unpack("<d", v)[0] if v is not None else 0.0

def _int32(f, num):
    v = _last(f, num, 0)
    v &= 0xFFFFFFFF  # negative int32 is sent as a 10-byte varint
    return v - (1 << 32) if v >= 1 << 31 else v

def _msg(f, num):
    return fields(_last(f, num, b""))

def quat_to_rpy(w, x, y, z):
    """Same convention as WPILib Rotation3d getX/getY/getZ (radians)."""
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return roll, pitch, yaw

def frame_data(b):
    """ProtobufQuestNavFrameData -> flat dict of 'frame.*' sources."""
    f = fields(b)
    pose = _msg(f, 3)
    t, rot = _msg(pose, 1), _msg(pose, 2)
    if 1 in rot:
        q = _msg(rot, 1)
        w, x, y, z = (_double(q, n) for n in (1, 2, 3, 4))
    else:
        w, x, y, z = 1.0, 0.0, 0.0, 0.0  # rotation omitted = identity
    roll, pitch, yaw = quat_to_rpy(w, x, y, z)
    px, py, pz = _double(t, 1), _double(t, 2), _double(t, 3)
    return {
        "frame.frame_count": _int32(f, 1),
        "frame.timestamp": _double(f, 2),
        "frame.is_tracking": bool(_last(f, 4, 0)),
        "frame.x": px, "frame.y": py, "frame.z": pz,
        "frame.qw": w, "frame.qx": x, "frame.qy": y, "frame.qz": z,
        "frame.roll": roll, "frame.pitch": pitch, "frame.yaw": yaw,
        "frame.roll_deg": math.degrees(roll),
        "frame.pitch_deg": math.degrees(pitch),
        "frame.yaw_deg": math.degrees(yaw),
        "frame.pose2d": [px, py, math.degrees(yaw)],
    }

def device_data(b):
    """ProtobufQuestNavDeviceData -> flat dict of 'device.*' sources."""
    f = fields(b)
    return {
        "device.tracking_lost_counter": _int32(f, 1),
        "device.battery_percent": _int32(f, 3),
    }

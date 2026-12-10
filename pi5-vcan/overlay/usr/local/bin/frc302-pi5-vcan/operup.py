#!/usr/bin/env python3
"""Usage: operup.py IFACE...  Sets each interface's link state (operstate) to UP.

A vcan never reports its link state, so it stays "unknown" even while up. A real CAN bus reports "up",
and Systemcore's tools (the system page, robot.service's bus wait, canbuswatchdog) check for that.
This sends RTM_SETLINK with IFLA_OPERSTATE=UP over rtnetlink. The kernel only allows that change from
UNKNOWN, DORMANT or TESTING, so it can't make an interface that is really down look up.
Needs CAP_NET_ADMIN. Exit status 1 if any interface failed.
"""
import socket, struct, sys

NETLINK_ROUTE, RTM_SETLINK, NLM_F_REQUEST, NLM_F_ACK, NLMSG_ERROR = 0, 19, 0x1, 0x4, 2
IFLA_OPERSTATE, IF_OPER_UP = 16, 6


def oper_up(name):
    idx = socket.if_nametoindex(name)                                      # OSError if missing
    ifi = struct.pack("=BxHiII", socket.AF_UNSPEC, 0, idx, 0, 0)          # struct ifinfomsg
    attr = struct.pack("=HHB3x", 5, IFLA_OPERSTATE, IF_OPER_UP)           # rtattr + u8, padded to 4
    body = ifi + attr
    msg = struct.pack("=IHHII", 16 + len(body), RTM_SETLINK, NLM_F_REQUEST | NLM_F_ACK, 1, 0) + body
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_ROUTE) as s:
        s.settimeout(2)
        s.bind((0, 0))
        s.send(msg)
        reply = s.recv(4096)
    typ = struct.unpack("=IHHII", reply[:16])[1]
    if typ == NLMSG_ERROR:
        err = struct.unpack("=i", reply[16:20])[0]
        if err:
            raise OSError(-err, f"RTM_SETLINK {name}")


def main(names):
    ok = True
    for n in names:
        try:
            oper_up(n)
        except OSError as e:
            print(f"operup: {n}: {e.strerror or e}", file=sys.stderr)
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

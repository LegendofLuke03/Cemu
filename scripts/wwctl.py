#!/usr/bin/env python3
"""Control the running WWHD bridge: python3 wwctl.py snapshot, actors, warp, teleport."""
import argparse
import json

from ww import control


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=10)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("ping", "status", "frame", "snapshot", "actors"):
        commands.add_parser(name)
    warp = commands.add_parser("warp")
    warp.add_argument("stage")
    warp.add_argument("--room", type=int, default=0)
    warp.add_argument("--spawn", type=int, default=0)
    warp.add_argument("--layer", type=int, default=-1)
    warp.add_argument("--wipe", type=int, default=0)
    teleport = commands.add_parser("teleport")
    for axis in ("x", "y", "z"):
        teleport.add_argument(axis, type=float)
    speed = commands.add_parser("speed")
    speed.add_argument("value", type=float)
    health = commands.add_parser("health")
    health.add_argument("value", type=int)
    args = vars(parser.parse_args())
    operation = args.pop("command")
    timeout = args.pop("timeout")
    if not 0 < timeout <= 120:
        parser.error("timeout must be between 0 and 120 seconds")
    try:
        response = control.request(operation, args, timeout)
    except (OSError, TimeoutError, ValueError) as error:
        response = dict(ok=False, error=str(error))
    print(json.dumps(response, indent=2))
    return 0 if response.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

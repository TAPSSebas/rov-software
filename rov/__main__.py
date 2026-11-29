"""Entry point:  python -m rov [--simulate | --hardware] [--config FILE]"""

from __future__ import annotations

import argparse
import logging
import sys

from rov import __version__


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rov", description="ROV on-board software")
    ap.add_argument("--config", help="extra YAML config merged over default/local")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--simulate", action="store_true", help="force simulation mode")
    mode.add_argument("--hardware", action="store_true",
                      help="use real camera/sensors/UDP (motor output is still simulated)")
    ap.add_argument("--host", help="web server bind address")
    ap.add_argument("--port", type=int, help="web server port")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    from rov.config import load_config
    from rov.logging_setup import setup_logging

    overrides: dict = {}
    if args.simulate:
        overrides.setdefault("system", {})["simulation"] = True
    if args.hardware:
        overrides.setdefault("system", {})["simulation"] = False
    if args.host:
        overrides.setdefault("web", {})["host"] = args.host
    if args.port:
        overrides.setdefault("web", {})["port"] = args.port

    try:
        cfg = load_config(args.config, overrides)
    except Exception as exc:  # noqa: BLE001 - show config errors clearly
        print(f"Configuration error:\n{exc}", file=sys.stderr)
        return 2

    setup_logging(cfg.system)
    log = logging.getLogger("rov")
    log.info("ROV software %s", __version__)

    import uvicorn

    from rov.app import Rov
    from rov.web.server import create_app

    try:
        rov = Rov(cfg)
    except ValueError as exc:
        log.error("%s", exc)
        return 2
    app = create_app(rov)
    log.info("web interface on http://%s:%d", cfg.web.host, cfg.web.port)
    uvicorn.run(app, host=cfg.web.host, port=cfg.web.port, log_config=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())

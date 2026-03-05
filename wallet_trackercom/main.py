import asyncio
import sys

from config_app import apply_to_env, load_config, setup_interactive
import tracker


def main() -> int:
    if "--setup" in sys.argv:
        setup_interactive(load_config())
        return 0

    cfg = load_config()
    apply_to_env(cfg)
    try:
        asyncio.run(tracker.run())
    except ValueError as exc:
        print(f"Config error: {exc}")
        print("Run `python main.py --setup` and fill candidate wallets plus RPC URL.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

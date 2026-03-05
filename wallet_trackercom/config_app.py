import json
import os
from pathlib import Path

APP_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "WalletTrackerCom"
CONFIG_FILE = APP_DIR / "config.json"

DEFAULTS = {
    "rpc_url": "",
    "candidate_wallets": "",
    "auto_discover": True,
    "discovery_lookback_minutes": 60,
    "discovery_max_program_signatures": 300,
    "discovery_max_wallets": 100,
    "lookback_hours": 24,
    "max_signatures": 200,
    "max_buy_sol": 0.15,
    "min_trades": 8,
    "min_active_days": 1,
    "min_net_pnl_sol": 0.0,
    "refresh_minutes": 60,
    "auto_loop": True,
}


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        return dict(DEFAULTS)
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        out = dict(DEFAULTS)
        out.update(data)
        return out
    except Exception:
        return dict(DEFAULTS)


def save_config(cfg: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _prompt(name: str, default):
    raw = input(f"{name} [{default}]: ").strip()
    if raw == "":
        return default
    return raw


def setup_interactive(existing: dict | None = None) -> dict:
    cfg = dict(DEFAULTS)
    if existing:
        cfg.update(existing)

    print("\n=== Wallet Tracker Setup ===")
    cfg["rpc_url"] = _prompt("RPC URL", cfg["rpc_url"])
    cfg["candidate_wallets"] = _prompt("Candidate wallets (optional, comma-separated)", cfg["candidate_wallets"])
    cfg["auto_discover"] = _prompt("Auto discover wallets (true/false)", str(cfg["auto_discover"])).lower() == "true"
    cfg["discovery_lookback_minutes"] = int(_prompt("Discovery lookback minutes", cfg["discovery_lookback_minutes"]))
    cfg["discovery_max_program_signatures"] = int(_prompt("Discovery max pump signatures", cfg["discovery_max_program_signatures"]))
    cfg["discovery_max_wallets"] = int(_prompt("Discovery max wallets", cfg["discovery_max_wallets"]))
    cfg["lookback_hours"] = int(_prompt("Lookback hours", cfg["lookback_hours"]))
    cfg["max_signatures"] = int(_prompt("Max signatures per wallet", cfg["max_signatures"]))
    cfg["max_buy_sol"] = float(_prompt("Max average buy SOL", cfg["max_buy_sol"]))
    cfg["min_trades"] = int(_prompt("Min closed trades", cfg["min_trades"]))
    cfg["min_active_days"] = int(_prompt("Min active days", cfg["min_active_days"]))
    cfg["min_net_pnl_sol"] = float(_prompt("Min net PnL SOL", cfg["min_net_pnl_sol"]))
    cfg["refresh_minutes"] = int(_prompt("Refresh minutes", cfg["refresh_minutes"]))
    cfg["auto_loop"] = _prompt("Auto loop (true/false)", str(cfg["auto_loop"])).lower() == "true"

    save_config(cfg)
    print(f"\nSaved config to: {CONFIG_FILE}")
    return cfg


def apply_to_env(cfg: dict) -> None:
    os.environ["RPC_URL"] = str(cfg["rpc_url"])
    os.environ["CANDIDATE_WALLETS"] = str(cfg["candidate_wallets"])
    os.environ["AUTO_DISCOVER"] = "1" if cfg["auto_discover"] else "0"
    os.environ["DISCOVERY_LOOKBACK_MINUTES"] = str(cfg["discovery_lookback_minutes"])
    os.environ["DISCOVERY_MAX_PROGRAM_SIGNATURES"] = str(cfg["discovery_max_program_signatures"])
    os.environ["DISCOVERY_MAX_WALLETS"] = str(cfg["discovery_max_wallets"])
    os.environ["LOOKBACK_HOURS"] = str(cfg["lookback_hours"])
    os.environ["MAX_SIGNATURES"] = str(cfg["max_signatures"])
    os.environ["MAX_BUY_SOL"] = str(cfg["max_buy_sol"])
    os.environ["MIN_TRADES"] = str(cfg["min_trades"])
    os.environ["MIN_ACTIVE_DAYS"] = str(cfg["min_active_days"])
    os.environ["MIN_NET_PNL_SOL"] = str(cfg["min_net_pnl_sol"])
    os.environ["REFRESH_MINUTES"] = str(cfg["refresh_minutes"])
    os.environ["AUTO_LOOP"] = "1" if cfg["auto_loop"] else "0"

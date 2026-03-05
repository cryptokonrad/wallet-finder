import asyncio
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed
from solders.pubkey import Pubkey
from solders.signature import Signature

STATE_DIR = Path("state")
STATE_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_FILE = STATE_DIR / "ranked_wallets.json"

PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
SOL_MINT = "So11111111111111111111111111111111111111112"
LAMPORTS_PER_SOL = 1_000_000_000


@dataclass
class RunConfig:
    rpc_url: str = ""
    candidate_wallets: list[str] | None = None
    auto_discover: bool = True
    discovery_lookback_minutes: int = 60
    discovery_max_program_signatures: int = 300
    discovery_max_wallets: int = 100
    lookback_hours: int = 24
    max_signatures: int = 200
    max_buy_sol: float = 0.15
    min_trades: int = 8
    min_active_days: int = 1
    min_net_pnl_sol: float = 0.0
    refresh_minutes: int = 60
    auto_loop: bool = False


@dataclass
class TradeEvent:
    ts: int
    signature: str
    side: str
    mint: str
    sol_delta: float


@dataclass
class TradeSegment:
    mint: str
    buy_sig: str
    buy_ts: int
    buy_cost_sol: float
    sell_count: int
    sell_ts: int
    proceeds_sol: float
    pnl_sol: float
    hold_sec: int


@dataclass
class WalletReport:
    wallet: str
    trades: int
    buys: int
    sells: int
    active_days: int
    avg_buy_sol: float
    median_buy_sol: float
    avg_hold_sec: float
    median_hold_sec: float
    avg_sell_slices: float
    win_rate_pct: float
    net_pnl_sol: float
    avg_pnl_sol: float
    profit_factor: float
    passes_filters: bool


CFG = RunConfig()


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return float((ordered[mid - 1] + ordered[mid]) / 2)


def _load_cfg() -> None:
    CFG.rpc_url = os.getenv("RPC_URL", "").strip()
    CFG.candidate_wallets = [w.strip() for w in os.getenv("CANDIDATE_WALLETS", "").split(",") if w.strip()]
    CFG.auto_discover = os.getenv("AUTO_DISCOVER", "1") == "1"
    CFG.discovery_lookback_minutes = int(os.getenv("DISCOVERY_LOOKBACK_MINUTES", "60"))
    CFG.discovery_max_program_signatures = int(os.getenv("DISCOVERY_MAX_PROGRAM_SIGNATURES", "300"))
    CFG.discovery_max_wallets = int(os.getenv("DISCOVERY_MAX_WALLETS", "100"))
    CFG.lookback_hours = int(os.getenv("LOOKBACK_HOURS", "24"))
    CFG.max_signatures = int(os.getenv("MAX_SIGNATURES", "200"))
    CFG.max_buy_sol = float(os.getenv("MAX_BUY_SOL", "0.15"))
    CFG.min_trades = int(os.getenv("MIN_TRADES", "8"))
    CFG.min_active_days = int(os.getenv("MIN_ACTIVE_DAYS", "1"))
    CFG.min_net_pnl_sol = float(os.getenv("MIN_NET_PNL_SOL", "0.0"))
    CFG.refresh_minutes = int(os.getenv("REFRESH_MINUTES", "60"))
    CFG.auto_loop = os.getenv("AUTO_LOOP", "0") == "1"


async def _rpc_json(client: AsyncClient, wallet: str, limit: int, before: str | None = None):
    resp = await client.get_signatures_for_address(Pubkey.from_string(wallet), limit=limit, before=Signature.from_string(before) if before else None)
    return resp.value or []


async def _load_signatures(client: AsyncClient, wallet: str) -> list:
    cutoff = int(time.time()) - (CFG.lookback_hours * 3600)
    rows: list = []
    before: str | None = None
    while len(rows) < CFG.max_signatures:
        batch = await _rpc_json(client, wallet, min(100, CFG.max_signatures - len(rows)), before)
        if not batch:
            break
        stop = False
        for item in batch:
            block_time = int(getattr(item, "block_time", 0) or 0)
            if block_time and block_time < cutoff:
                stop = True
                break
            if getattr(item, "err", None) is None:
                rows.append(item)
        if stop or len(batch) < 100:
            break
        before = str(batch[-1].signature)
    return rows


def _extract_trading_wallets(tx: dict) -> set[str]:
    meta = tx.get("meta") or {}
    if meta.get("err") is not None:
        return set()

    logs = [str(line).lower() for line in (meta.get("logMessages") or [])]
    if not any("instruction: buy" in line or "instruction: sell" in line for line in logs):
        return set()

    message = (tx.get("transaction") or {}).get("message") or {}
    instructions = message.get("instructions") or []
    wallets: set[str] = set()
    for ix in instructions:
        if str(ix.get("programId") or "") != PUMP_PROGRAM:
            continue
        accounts = ix.get("accounts") or []
        if len(accounts) >= 7:
            wallet = str(accounts[6])
            if wallet:
                wallets.add(wallet)
    return wallets


async def _discover_wallets(client: AsyncClient) -> list[str]:
    cutoff = int(time.time()) - (CFG.discovery_lookback_minutes * 60)
    rows: list = []
    before: str | None = None
    print(
        f"discovery: scanning pump.fun signatures "
        f"(window={CFG.discovery_lookback_minutes}m, max_sigs={CFG.discovery_max_program_signatures})"
    )

    while len(rows) < CFG.discovery_max_program_signatures:
        batch = await _rpc_json(
            client,
            PUMP_PROGRAM,
            min(100, CFG.discovery_max_program_signatures - len(rows)),
            before,
        )
        if not batch:
            break
        stop = False
        for item in batch:
            block_time = int(getattr(item, "block_time", 0) or 0)
            if block_time and block_time < cutoff:
                stop = True
                break
            if getattr(item, "err", None) is None:
                rows.append(item)
        if stop or len(batch) < 100:
            break
        before = str(batch[-1].signature)

    print(f"discovery: loaded {len(rows)} candidate pump.fun signatures")

    discovered: list[str] = []
    seen_wallets = set(CFG.candidate_wallets or [])
    for item in rows:
        if len(discovered) >= CFG.discovery_max_wallets:
            break
        tx = await _get_tx(client, str(item.signature))
        if not tx:
            continue
        for wallet in _extract_trading_wallets(tx):
            if wallet in seen_wallets:
                continue
            seen_wallets.add(wallet)
            discovered.append(wallet)
            print(f"discovery: found wallet {wallet} ({len(discovered)}/{CFG.discovery_max_wallets})")
            if len(discovered) >= CFG.discovery_max_wallets:
                break
    print(f"discovery: total new wallets {len(discovered)}")
    return discovered


async def _get_tx(client: AsyncClient, sig: str):
    try:
        resp = await client.get_transaction(
            Signature.from_string(sig),
            encoding="jsonParsed",
            commitment=Confirmed,
            max_supported_transaction_version=0,
        )
        if not resp.value:
            return None
        return json.loads(resp.to_json()).get("result") or json.loads(resp.to_json()).get("value")
    except Exception:
        return None


def _wallet_sol_delta(tx: dict, wallet: str) -> float:
    message = (tx.get("transaction") or {}).get("message") or {}
    meta = tx.get("meta") or {}
    account_keys = message.get("accountKeys") or []
    pre_balances = meta.get("preBalances") or []
    post_balances = meta.get("postBalances") or []
    for idx, key in enumerate(account_keys):
        pubkey = key.get("pubkey") if isinstance(key, dict) else str(key)
        if pubkey != wallet:
            continue
        if idx >= len(pre_balances) or idx >= len(post_balances):
            return 0.0
        return (int(post_balances[idx]) - int(pre_balances[idx])) / LAMPORTS_PER_SOL
    return 0.0


def _extract_trade_event(tx: dict, wallet: str, signature: str, block_time: int) -> TradeEvent | None:
    meta = tx.get("meta") or {}
    if meta.get("err") is not None:
        return None

    logs = [str(line).lower() for line in (meta.get("logMessages") or [])]
    side = None
    if any("instruction: buy" in line for line in logs):
        side = "buy"
    if any("instruction: sell" in line for line in logs):
        side = "sell"
    if side is None:
        return None

    message = (tx.get("transaction") or {}).get("message") or {}
    instructions = message.get("instructions") or []
    mint = None
    for ix in instructions:
        if str(ix.get("programId") or "") != PUMP_PROGRAM:
            continue
        accounts = ix.get("accounts") or []
        if len(accounts) >= 3:
            mint = str(accounts[2])
            break
    if not mint or mint == SOL_MINT:
        return None

    sol_delta = _wallet_sol_delta(tx, wallet)
    if side == "buy" and sol_delta >= 0:
        return None
    if side == "sell" and sol_delta <= 0:
        return None

    return TradeEvent(
        ts=block_time,
        signature=signature,
        side=side,
        mint=mint,
        sol_delta=sol_delta,
    )


def _build_segments(events: list[TradeEvent]) -> list[TradeSegment]:
    segments: list[TradeSegment] = []
    active: dict[str, dict] = {}
    for event in sorted(events, key=lambda e: (e.ts, e.signature)):
        state = active.get(event.mint)
        if event.side == "buy":
            if state and state["sells"]:
                proceeds = sum(item.sol_delta for item in state["sells"])
                hold_sec = max(0, state["sells"][-1].ts - state["buy"].ts)
                segments.append(
                    TradeSegment(
                        mint=event.mint,
                        buy_sig=state["buy"].signature,
                        buy_ts=state["buy"].ts,
                        buy_cost_sol=-state["buy"].sol_delta,
                        sell_count=len(state["sells"]),
                        sell_ts=state["sells"][-1].ts,
                        proceeds_sol=proceeds,
                        pnl_sol=proceeds + state["buy"].sol_delta,
                        hold_sec=hold_sec,
                    )
                )
            active[event.mint] = {"buy": event, "sells": []}
            continue

        if not state:
            continue
        state["sells"].append(event)

    for mint, state in active.items():
        if not state["sells"]:
            continue
        proceeds = sum(item.sol_delta for item in state["sells"])
        hold_sec = max(0, state["sells"][-1].ts - state["buy"].ts)
        segments.append(
            TradeSegment(
                mint=mint,
                buy_sig=state["buy"].signature,
                buy_ts=state["buy"].ts,
                buy_cost_sol=-state["buy"].sol_delta,
                sell_count=len(state["sells"]),
                sell_ts=state["sells"][-1].ts,
                proceeds_sol=proceeds,
                pnl_sol=proceeds + state["buy"].sol_delta,
                hold_sec=hold_sec,
            )
        )

    return segments


def _profit_factor(segments: list[TradeSegment]) -> float:
    gross_profit = sum(seg.pnl_sol for seg in segments if seg.pnl_sol > 0)
    gross_loss = abs(sum(seg.pnl_sol for seg in segments if seg.pnl_sol < 0))
    if gross_loss == 0:
        return gross_profit if gross_profit > 0 else 0.0
    return gross_profit / gross_loss


def _active_days(events: list[TradeEvent]) -> int:
    return len({time.strftime("%Y-%m-%d", time.gmtime(event.ts)) for event in events})


def _build_report(wallet: str, events: list[TradeEvent]) -> WalletReport:
    segments = _build_segments(events)
    buys = [event for event in events if event.side == "buy"]
    sells = [event for event in events if event.side == "sell"]
    buy_sizes = [-event.sol_delta for event in buys]
    holds = [float(seg.hold_sec) for seg in segments]
    pnls = [seg.pnl_sol for seg in segments]
    sell_slices = [float(seg.sell_count) for seg in segments]
    net_pnl = sum(pnls)
    wins = sum(1 for pnl in pnls if pnl > 0)
    passes = (
        len(segments) >= CFG.min_trades
        and _active_days(events) >= CFG.min_active_days
        and (sum(buy_sizes) / len(buy_sizes) if buy_sizes else 999.0) <= CFG.max_buy_sol
        and net_pnl >= CFG.min_net_pnl_sol
    )
    return WalletReport(
        wallet=wallet,
        trades=len(segments),
        buys=len(buys),
        sells=len(sells),
        active_days=_active_days(events),
        avg_buy_sol=round(sum(buy_sizes) / len(buy_sizes), 6) if buy_sizes else 0.0,
        median_buy_sol=round(_median(buy_sizes), 6),
        avg_hold_sec=round(sum(holds) / len(holds), 2) if holds else 0.0,
        median_hold_sec=round(_median(holds), 2),
        avg_sell_slices=round(sum(sell_slices) / len(sell_slices), 2) if sell_slices else 0.0,
        win_rate_pct=round((wins / len(segments)) * 100.0, 2) if segments else 0.0,
        net_pnl_sol=round(net_pnl, 6),
        avg_pnl_sol=round(sum(pnls) / len(pnls), 6) if pnls else 0.0,
        profit_factor=round(_profit_factor(segments), 4),
        passes_filters=passes,
    )


async def _analyze_wallet(client: AsyncClient, wallet: str) -> WalletReport | None:
    try:
        print(f"analyze: {wallet} -> loading signatures")
        sigs = await _load_signatures(client, wallet)
        print(f"analyze: {wallet} -> {len(sigs)} signatures")
        events: list[TradeEvent] = []
        for row in sigs:
            sig = str(row.signature)
            block_time = int(getattr(row, "block_time", 0) or 0)
            tx = await _get_tx(client, sig)
            if not tx:
                continue
            event = _extract_trade_event(tx, wallet, sig, block_time)
            if event:
                events.append(event)
        if not events:
            print(f"analyze: {wallet} -> no pump trade events")
            return None
        report = _build_report(wallet, events)
        print(
            f"analyze: {wallet} -> trades={report.trades} avg_buy={report.avg_buy_sol:.4f} "
            f"net={report.net_pnl_sol:+.4f} {'PASS' if report.passes_filters else 'SKIP'}"
        )
        return report
    except Exception:
        print(f"analyze: {wallet} -> failed")
        return None


def _save_reports(reports: list[WalletReport]) -> None:
    payload = {
        "generated_at": int(time.time()),
        "lookback_hours": CFG.lookback_hours,
        "wallets": [asdict(report) for report in reports],
    }
    RESULTS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _print_reports(reports: list[WalletReport]) -> None:
    print("=== Wallet Tracker ===")
    print(
        f"lookback={CFG.lookback_hours}h max_buy={CFG.max_buy_sol:.3f} "
        f"min_trades={CFG.min_trades} min_active_days={CFG.min_active_days}"
    )
    print(
        f"auto_discover={'on' if CFG.auto_discover else 'off'} "
        f"discovery_window={CFG.discovery_lookback_minutes}m "
        f"max_wallets={CFG.discovery_max_wallets}"
    )
    print("-" * 96)
    for report in reports:
        flag = "PASS" if report.passes_filters else "SKIP"
        print(
            f"{flag:<4} {report.wallet} | trades={report.trades:<3} active_days={report.active_days:<2} "
            f"avg_buy={report.avg_buy_sol:.4f} net={report.net_pnl_sol:+.4f} "
            f"win={report.win_rate_pct:>5.1f}% pf={report.profit_factor:>5.2f} "
            f"hold={report.avg_hold_sec:>5.1f}s slices={report.avg_sell_slices:>4.2f}"
        )
    print("-" * 96)
    print(f"saved: {RESULTS_FILE}")


async def _scan_once() -> list[WalletReport]:
    if not CFG.rpc_url:
        raise ValueError("RPC_URL missing")

    client = AsyncClient(CFG.rpc_url, commitment=Confirmed)
    try:
        wallets = list(CFG.candidate_wallets or [])
        if wallets:
            print(f"seed wallets: {len(wallets)}")
        if CFG.auto_discover:
            discovered = await _discover_wallets(client)
            for wallet in discovered:
                if wallet not in wallets:
                    wallets.append(wallet)
        if not wallets:
            raise ValueError("No wallets to analyze. Enable AUTO_DISCOVER or provide CANDIDATE_WALLETS.")
        print(f"scan: analyzing {len(wallets)} wallets")

        reports: list[WalletReport] = []
        for wallet in wallets:
            report = await _analyze_wallet(client, wallet)
            if report:
                reports.append(report)
        print(f"scan: completed, reports={len(reports)}")
        reports.sort(key=lambda item: (item.passes_filters, item.net_pnl_sol, item.profit_factor), reverse=True)
        _save_reports(reports)
        _print_reports(reports)
        return reports
    finally:
        await client.close()


async def run() -> None:
    _load_cfg()
    if not CFG.auto_loop:
        await _scan_once()
        return

    while True:
        started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        print(f"\n[{started}] scan start")
        try:
            await _scan_once()
        except Exception as exc:
            print(f"scan failed: {exc}")
        await asyncio.sleep(max(60, CFG.refresh_minutes * 60))


if __name__ == "__main__":
    asyncio.run(run())

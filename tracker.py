"""
Wallet Tracker - Core logic for scanning Solana wallets via Helius API
"""

import aiohttp
import asyncio
import logging
from datetime import datetime, timezone
from collections import defaultdict
import base58

logger = logging.getLogger(__name__)

HELIUS_BASE = "https://api.helius.xyz/v0"
HELIUS_RPC = "https://mainnet.helius-rpc.com"

# Thresholds for "fresh wallet" detection
FRESH_WALLET_MAX_AGE_DAYS = 7
FRESH_WALLET_MIN_SOL = 0.1
SUSPICIOUS_FUNDING_THRESHOLD = 0.5  # SOL


class WalletTracker:
    def __init__(self, api_key: str):
        self.api_key = api_key
        # {chat_id: set(wallets)}
        self.watched: dict[int, set] = defaultdict(set)
        # Track last seen signatures per wallet to avoid duplicate alerts
        self.last_signatures: dict[str, str] = {}
        # Cache of known connected wallets {dev_wallet: set(connected_wallets)}
        self.connected_wallets: dict[str, set] = defaultdict(set)

    # ── Validation ──────────────────────────────────────────────────────────

    def is_valid_solana_address(self, address: str) -> bool:
        try:
            decoded = base58.b58decode(address)
            return len(decoded) == 32
        except Exception:
            return False

    # ── Watch management ────────────────────────────────────────────────────

    def add_watched_wallet(self, wallet: str, chat_id: int):
        self.watched[chat_id].add(wallet)

    def remove_watched_wallet(self, wallet: str, chat_id: int) -> bool:
        if wallet in self.watched.get(chat_id, set()):
            self.watched[chat_id].discard(wallet)
            return True
        return False

    def get_watched_wallets(self, chat_id: int) -> list:
        return list(self.watched.get(chat_id, set()))

    def get_total_watched(self) -> int:
        return sum(len(w) for w in self.watched.values())

    # ── Helius API calls ─────────────────────────────────────────────────────

    async def _get_transactions(self, wallet: str, limit: int = 20) -> list:
        url = f"{HELIUS_BASE}/addresses/{wallet}/transactions?api-key={self.api_key}&limit={limit}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    return await resp.json()
                else:
                    logger.warning(f"Helius TX fetch failed {resp.status} for {wallet}")
                    return []

    async def _get_balance(self, wallet: str) -> float:
        """Get SOL balance in SOL units"""
        payload = {
            "jsonrpc": "2.0", "id": 1,
            "method": "getBalance",
            "params": [wallet, {"commitment": "confirmed"}]
        }
        url = f"{HELIUS_RPC}/?api-key={self.api_key}"
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                data = await resp.json()
                lamports = data.get("result", {}).get("value", 0)
                return lamports / 1_000_000_000

    async def _get_wallet_age(self, wallet: str) -> int | None:
        """Return wallet age in days (None if can't determine)"""
        url = f"{HELIUS_BASE}/addresses/{wallet}/transactions?api-key={self.api_key}&limit=1&type=TRANSFER"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return None
                txs = await resp.json()
                if not txs:
                    return None
                ts = txs[-1].get("timestamp", 0)
                if not ts:
                    return None
                age = (datetime.now(timezone.utc).timestamp() - ts) / 86400
                return int(age)

    # ── Analysis ─────────────────────────────────────────────────────────────

    def _extract_connected_wallets(self, transactions: list, dev_wallet: str) -> list[dict]:
        """Find wallets that received SOL/tokens from dev wallet"""
        connected = []
        dev_lower = dev_wallet.lower()

        for tx in transactions:
            if tx.get("type") not in ("TRANSFER", "SOL_TRANSFER", None):
                continue

            native_transfers = tx.get("nativeTransfers", [])
            for transfer in native_transfers:
                sender = transfer.get("fromUserAccount", "")
                receiver = transfer.get("toUserAccount", "")
                amount = transfer.get("amount", 0) / 1_000_000_000  # lamports → SOL

                if sender.lower() == dev_lower and receiver and receiver != dev_wallet:
                    connected.append({
                        "wallet": receiver,
                        "amount_sol": amount,
                        "timestamp": tx.get("timestamp", 0),
                        "signature": tx.get("signature", ""),
                        "type": "funded_by_dev"
                    })

        return connected

    def _detect_token_activity(self, transactions: list) -> list[dict]:
        """Detect token buys/sells and new deployments"""
        activities = []

        for tx in transactions:
            tx_type = tx.get("type", "")
            desc = tx.get("description", "")

            if tx_type in ("SWAP", "DEX_SWAP"):
                activities.append({
                    "type": "token_swap",
                    "description": desc,
                    "timestamp": tx.get("timestamp", 0),
                    "signature": tx.get("signature", ""),
                    "source": tx.get("source", "")
                })

            elif tx_type in ("CREATE_ACCOUNT", "INITIALIZE_MINT", "TOKEN_MINT"):
                activities.append({
                    "type": "token_deployment",
                    "description": desc,
                    "timestamp": tx.get("timestamp", 0),
                    "signature": tx.get("signature", "")
                })

            # Check token transfers (potential sells/buys)
            token_transfers = tx.get("tokenTransfers", [])
            if token_transfers and tx_type not in ("SWAP", "DEX_SWAP"):
                for tt in token_transfers[:3]:  # Limit per tx
                    activities.append({
                        "type": "token_transfer",
                        "mint": tt.get("mint", "unknown"),
                        "from": tt.get("fromUserAccount", ""),
                        "to": tt.get("toUserAccount", ""),
                        "amount": tt.get("tokenAmount", 0),
                        "timestamp": tx.get("timestamp", 0),
                        "signature": tx.get("signature", "")
                    })

        return activities

    # ── Scan (one-time) ───────────────────────────────────────────────────────

    async def scan_wallet(self, dev_wallet: str) -> str:
        """Full one-time scan of a dev wallet"""
        try:
            txs = await self._get_transactions(dev_wallet, limit=50)
        except Exception as e:
            raise Exception(f"Failed to fetch transactions: {e}")

        connected = self._extract_connected_wallets(txs, dev_wallet)
        activities = self._detect_token_activity(txs)

        # Deduplicate connected wallets
        unique_wallets = {c["wallet"]: c for c in connected}.values()

        lines = [f"🔍 *Scan Results for*\n`{dev_wallet}`\n"]

        # Connected wallets
        lines.append(f"\n💸 *Wallets Funded by Dev ({len(list(unique_wallets))}):*")
        unique_wallets = {c["wallet"]: c for c in connected}.values()
        if unique_wallets:
            for cw in list(unique_wallets)[:10]:
                ts = datetime.fromtimestamp(cw["timestamp"]).strftime("%Y-%m-%d") if cw["timestamp"] else "unknown"
                lines.append(
                    f"• `{cw['wallet'][:8]}...{cw['wallet'][-4:]}`\n"
                    f"  ↳ {cw['amount_sol']:.3f} SOL sent on {ts}"
                )
        else:
            lines.append("• No direct funding found in last 50 txs")

        # Token activity
        swaps = [a for a in activities if a["type"] == "token_swap"]
        deployments = [a for a in activities if a["type"] == "token_deployment"]

        lines.append(f"\n🔄 *Token Swaps:* {len(swaps)}")
        for s in swaps[:3]:
            ts = datetime.fromtimestamp(s["timestamp"]).strftime("%m-%d %H:%M") if s["timestamp"] else "?"
            lines.append(f"• {s['description'][:60] or 'Swap'} [{ts}]")

        lines.append(f"\n🚀 *Token Deployments:* {len(deployments)}")
        for d in deployments[:3]:
            ts = datetime.fromtimestamp(d["timestamp"]).strftime("%m-%d %H:%M") if d["timestamp"] else "?"
            lines.append(f"• {d['description'][:60] or 'New token'} [{ts}]")

        lines.append(f"\n📊 *Total transactions scanned:* {len(txs)}")
        lines.append(f"\n💡 Use /watch `{dev_wallet}` for live alerts!")

        return "\n".join(lines)

    # ── Live monitoring ────────────────────────────────────────────────────────

    async def check_all_wallets(self) -> list[tuple[int, str]]:
        """Check all watched wallets for new activity. Returns list of (chat_id, alert_message)."""
        alerts = []
        seen_wallets = set()

        # Build reverse map: wallet → list of chat_ids
        wallet_chats: dict[str, list[int]] = defaultdict(list)
        for chat_id, wallets in self.watched.items():
            for wallet in wallets:
                wallet_chats[wallet].append(chat_id)

        for wallet, chat_ids in wallet_chats.items():
            if wallet in seen_wallets:
                continue
            seen_wallets.add(wallet)

            try:
                new_alerts = await self._check_wallet(wallet)
                for alert_msg in new_alerts:
                    for chat_id in chat_ids:
                        alerts.append((chat_id, alert_msg))
                await asyncio.sleep(0.5)  # Rate limit
            except Exception as e:
                logger.error(f"Error checking wallet {wallet}: {e}")

        return alerts

    async def _check_wallet(self, dev_wallet: str) -> list[str]:
        """Check a single wallet for new activity since last check"""
        txs = await self._get_transactions(dev_wallet, limit=10)
        if not txs:
            return []

        latest_sig = txs[0].get("signature") if txs else None
        last_known = self.last_signatures.get(dev_wallet)

        # First time seeing this wallet - just record, don't alert
        if last_known is None:
            self.last_signatures[dev_wallet] = latest_sig
            return []

        # Find new transactions
        new_txs = []
        for tx in txs:
            if tx.get("signature") == last_known:
                break
            new_txs.append(tx)

        if not new_txs:
            return []

        # Update last seen
        self.last_signatures[dev_wallet] = latest_sig

        alerts = []
        short_addr = f"`{dev_wallet[:6]}...{dev_wallet[-4:]}`"

        # Check for fresh wallets funded
        connected = self._extract_connected_wallets(new_txs, dev_wallet)
        for cw in connected:
            receiver = cw["wallet"]
            # Check if wallet is fresh
            age = await self._get_wallet_age(receiver)
            balance = await self._get_balance(receiver)

            is_fresh = age is not None and age <= FRESH_WALLET_MAX_AGE_DAYS

            flag = "🚨 FRESH WALLET" if is_fresh else "⚠️ New Funding"
            msg = (
                f"{flag} DETECTED\n\n"
                f"👤 Dev Wallet: {short_addr}\n"
                f"💸 Funded: `{receiver[:6]}...{receiver[-4:]}`\n"
                f"💰 Amount: {cw['amount_sol']:.4f} SOL\n"
                f"📅 Wallet Age: {'~' + str(age) + ' days' if age is not None else 'Unknown'}\n"
                f"💼 Current Balance: {balance:.4f} SOL\n"
                f"🔗 [View TX](https://solscan.io/tx/{cw['signature']})"
            )
            alerts.append(msg)

        # Check for token activity
        activities = self._detect_token_activity(new_txs)
        for act in activities[:5]:  # Max 5 alerts per cycle
            ts_str = datetime.fromtimestamp(act["timestamp"]).strftime("%H:%M:%S") if act.get("timestamp") else "?"

            if act["type"] == "token_deployment":
                msg = (
                    f"🚀 *NEW TOKEN DEPLOYED*\n\n"
                    f"👤 Dev Wallet: {short_addr}\n"
                    f"📝 {act.get('description', 'Token created')[:100]}\n"
                    f"🕐 Time: {ts_str}\n"
                    f"🔗 [View TX](https://solscan.io/tx/{act['signature']})"
                )
                alerts.append(msg)

            elif act["type"] == "token_swap":
                msg = (
                    f"🔄 *TOKEN SWAP DETECTED*\n\n"
                    f"👤 Dev Wallet: {short_addr}\n"
                    f"📝 {act.get('description', 'Swap')[:100]}\n"
                    f"🔀 Via: {act.get('source', 'DEX')}\n"
                    f"🕐 Time: {ts_str}\n"
                    f"🔗 [View TX](https://solscan.io/tx/{act['signature']})"
                )
                alerts.append(msg)

        return alerts

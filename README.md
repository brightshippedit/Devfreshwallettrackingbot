# 🤖 Solana Dev Wallet Tracker Bot

A Telegram bot that tracks fresh wallets connected to developer/creator wallets on Solana.

## 🚀 Features
- 🔍 **Fresh wallet detection** — alerts when dev wallets fund new wallets (≤7 days old)
- 🔄 **Token swap tracking** — detects buys/sells by connected wallets
- 🚀 **Token deployment alerts** — notified when dev deploys new tokens
- 💸 **Funding pattern analysis** — tracks SOL movements from dev wallets
- 📊 **One-time scan** — instant analysis of any wallet

## ⚙️ Setup

### 1. Prerequisites
- Python 3.10+
- A [Helius API key](https://helius.xyz) (free tier works)
- A Telegram bot token from [@BotFather](https://t.me/BotFather)

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure environment
```bash
cp .env.example .env
# Edit .env with your tokens
```

### 4. Run the bot
```bash
# Option A: export vars manually
export TELEGRAM_BOT_TOKEN=your_token
export HELIUS_API_KEY=your_key
python bot.py

# Option B: use python-dotenv
pip install python-dotenv
# Add this to top of bot.py: from dotenv import load_dotenv; load_dotenv()
python bot.py
```

## 📱 Bot Commands

| Command | Description |
|---------|-------------|
| `/watch <wallet>` | Start monitoring a dev wallet |
| `/unwatch <wallet>` | Stop monitoring a wallet |
| `/list` | Show all your watched wallets |
| `/scan <wallet>` | One-time deep scan of a wallet |
| `/status` | Bot health check |
| `/help` | Show all commands |

## 📡 Alert Types

### 🚨 Fresh Wallet Funded
Triggered when a dev wallet sends SOL to a wallet less than 7 days old.
```
🚨 FRESH WALLET DETECTED

👤 Dev Wallet: `ABC123...XYZ`
💸 Funded: `DEF456...UVW`
💰 Amount: 1.5000 SOL
📅 Wallet Age: ~2 days
💼 Current Balance: 1.4980 SOL
🔗 View TX
```

### 🚀 New Token Deployed
Triggered when dev wallet deploys/initializes a new token mint.

### 🔄 Token Swap
Triggered when dev wallet performs a DEX swap (Raydium, Jupiter, etc.)

## 🔧 Configuration

Edit these constants in `tracker.py` to adjust sensitivity:

```python
FRESH_WALLET_MAX_AGE_DAYS = 7      # What counts as "fresh"
FRESH_WALLET_MIN_SOL = 0.1         # Min SOL to trigger alert
SUSPICIOUS_FUNDING_THRESHOLD = 0.5  # SOL threshold for suspicious alert
```

Polling interval is set to **30 seconds** in `bot.py`. Lower = faster alerts but more API calls.

## 🏗️ Running 24/7 (VPS)

```bash
# Using screen
screen -S tracker
python bot.py
# Ctrl+A, D to detach

# Using systemd service (recommended)
# Create /etc/systemd/system/solana-tracker.service
```

## ⚠️ Limitations
- Helius free tier: 1M credits/month (~100K transactions)
- Tracks 1 level deep (direct connections from dev wallet only)
- 30 second polling delay

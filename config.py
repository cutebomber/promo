# ═══════════════════════════════════════════════════════════════
#  config.py  —  edit this file directly, no .env needed
# ═══════════════════════════════════════════════════════════════

# ── Telegram ──────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = "8694299888:AAGLt4aTK8jbRisFAgklNZ58VECGY_GliWQ"

# Your numeric Telegram user ID (get it from @userinfobot)
ADMIN_TELEGRAM_ID = 1899208318

# ── TON Wallet ────────────────────────────────────────────────
# The fixed admin wallet that holds TON for sending ad micropayments
ADMIN_TON_WALLET   = "UQAvAJUDMFJRfBZeRG2-zCTrirjBAx0y31k9rXdkCMS8jEpj"
ADMIN_TON_MNEMONIC = "cash matrix behind engage hover shoulder include dove process bachelor body cousin lemon around kitten utility trend sunset arm swift host purity animal dose"

# ── TON HTTP API (free key at https://toncenter.com) ──────────
TON_API_URL = "https://toncenter.com/api/v2"
TON_API_KEY = ""   # leave empty to use public rate-limited endpoint

# ── Ad delivery settings ──────────────────────────────────────
TON_SEND_AMOUNT   = 0.0001   # TON sent to each user per ad
TON_FEE_AMOUNT    = 0.05  # platform fee per delivery (charged to advertiser)
AD_SEND_INTERVAL  = 15     # seconds between scheduler runs

# ── Database ──────────────────────────────────────────────────
DB_PATH = "ton_ad_bot.db"  # SQLite file path (relative to project root)

# ── Web UI ────────────────────────────────────────────────────
WEB_HOST   = "0.0.0.0"
WEB_PORT   = 8000
SECRET_KEY = "mYb0t$ecr3tK3y#2024!xQpLzR9vTnWk"  # used for session security

# ── OxaPay — automated crypto deposits ───────────────────────
# 1. Sign up at https://oxapay.com (no KYC needed)
# 2. Go to Merchant -> API Keys -> copy your Merchant API Key
OXAPAY_MERCHANT_KEY = "P5JRXH-BGKQTO-TID5OG-OATXBQ"

# Currencies users can deposit (must be enabled in your OxaPay dashboard)
OXAPAY_CURRENCIES = ["TON", "BTC", "ETH", "USDT", "USDC", "LTC"]
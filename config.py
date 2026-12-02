
import os
import sys
from dotenv import load_dotenv

load_dotenv()


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        print(f"{name} belum diisi di ENV", file=sys.stderr)
        raise SystemExit(1)
    return value


# Telegram dan Supabase
BOT_TOKEN = required("BOT_TOKEN")
SUPABASE_URL = required("SUPABASE_URL")
SUPABASE_KEY = required("SUPABASE_KEY")

# Admin
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
OWNER_ID = int(os.getenv("OWNER_ID", str(ADMIN_ID or 0)))
FIXED_TASK_ADMIN_ID = int(os.getenv("FIXED_TASK_ADMIN_ID", "9197034086"))

# Tujuan join wajib: 1 grup dan 2 channel.
# CHANNEL_ID mempertahankan channel lama yang diatur di Railway.
GROUP_ID = os.getenv("GROUP_ID", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "@testimonyryzz").strip()
CHANNEL2_ID = os.getenv("CHANNEL2_ID", "@inpocuanryzz").strip()
if CHANNEL_ID == CHANNEL2_ID:
    # Hindari dua pemeriksaan mengarah ke channel yang sama.
    CHANNEL_ID = "@testimonyryzz"


GROUP_LINK = os.getenv(
    "GROUP_LINK",
    "https://t.me/marketplaceryzz"
)

CHANNEL_LINK = os.getenv(
    "CHANNEL_LINK",
    "https://t.me/testimonyryzz"
)
CHANNEL2_LINK = os.getenv(
    "CHANNEL2_LINK",
    "https://t.me/inpocuanryzz"
)

# Channel promosi dan username bot
PROMO_CHANNEL_ID = os.getenv("PROMO_CHANNEL_ID", "@inpocuanryzz")
BOT_USERNAME = os.getenv("BOT_USERNAME", "ryzzcuan_bot")

# Pembayaran
OWNER_QRIS_PHOTO = os.getenv("OWNER_QRIS_PHOTO", "qris.webp")
OWNER_DANA_NUMBER = os.getenv("OWNER_DANA_NUMBER", "")

# Pengaturan transaksi
FEE_PERSEN = int(os.getenv("FEE_PERSEN", "5"))
MIN_WITHDRAW = max(20000, int(os.getenv("MIN_WITHDRAW", "20000")))
MAX_WITHDRAW = int(os.getenv("MAX_WITHDRAW", "100000"))
MIN_DEPOSIT = int(os.getenv("MIN_DEPOSIT", "1000"))
MAX_DEPOSIT = int(os.getenv("MAX_DEPOSIT", "100000"))

# Referral
KOMISI_REFERRAL = 1500

# Default tugas baru (bisa diubah lewat Railway Variables)
TASK_DEFAULT_REWARD = int(os.getenv("TASK_DEFAULT_REWARD", "100"))
TASK_DEFAULT_QUOTA = int(os.getenv("TASK_DEFAULT_QUOTA", "4"))

# Lainnya
CONTACT_ADMIN = os.getenv("CONTACT_ADMIN", "@ryzzoffc")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Jakarta")

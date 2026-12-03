import logging, re, os, random, html
from datetime import datetime, timedelta, timezone, time as dt_time
from zoneinfo import ZoneInfo
from decimal import Decimal
from telegram import (Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup,
                      InlineKeyboardButton)
from telegram.ext import (Application, CommandHandler, MessageHandler, CallbackQueryHandler,
                          ConversationHandler, ContextTypes, filters)
from telegram.error import TelegramError
from telegram.ext import ApplicationHandlerStop
import config, database as db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ryzzcuan")

MENU = [
    ["⚡ AMBIL TUGAS"],
    ["💎 BUAT TUGAS", "💰 DOMPET"],
    ["💳 DEPOSIT", "🌟 REFERRAL"],
    ["🎟️ KODE PENUKARAN", "🏆 LEADERBOARD"],
    ["🎲 MINI GAME"],
    ["📥 RIWAYAT DEPOSIT", "📤 RIWAYAT PENARIKAN"],
    ["ℹ️ TENTANG"],
]
def keyboard():
    return ReplyKeyboardMarkup(MENU, resize_keyboard=True, one_time_keyboard=False)

def rupiah(n): return "Rp " + f"{int(n):,}".replace(",", ".")
def decor(title): return f"✦ ┌「{title}」┐ ✦"

def penarikan_dibuka():
    """Jam layanan penarikan: 16.00 sampai sebelum 23.00 WIB."""
    sekarang = datetime.now(ZoneInfo("Asia/Jakarta")).time()
    return dt_time(16, 0) <= sekarang < dt_time(23, 0)


def pesan_jam_penarikan():
    return (
        f"{decor('⏰ JAM PENARIKAN')}\n\n"
        "✦ Penarikan saldo hanya tersedia pukul 16.00–23.00 WIB.\n"
        "✦ Silakan kembali saat jam penarikan dibuka."
    )

def notif_transaksi(judul, txid, nama, jumlah, metode, status, catatan=""):
    waktu = datetime.now(ZoneInfo(config.TIMEZONE)).strftime("%d/%m/%Y %H:%M:%S")
    rows = [
        ("ID Transaksi", txid),
        ("Nama Pengguna", nama),
        ("Jumlah", rupiah(jumlah)),
        ("Metode", metode),
        ("Waktu", f"{waktu} WIB"),
        ("Status", status),
    ]
    lebar = max(len(label) for label, _ in rows)
    isi = "\n".join(
        f"{html.escape(label.ljust(lebar))} : {html.escape(str(value))}"
        for label, value in rows
    )
    if catatan:
        isi += f"\n\n{html.escape(catatan)}"
    return (
        f"💸 <b>{html.escape(judul)}</b> 💸\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<pre>{isi}</pre>"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<b>✦ RYZZCUAN ✦</b>"
    )

def hitung_lama_acc(created_at):
    """Hitung durasi sejak penarikan diajukan sampai admin menekan ACC."""
    try:
        awal = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        zona = ZoneInfo(config.TIMEZONE)
        if awal.tzinfo is None:
            awal = awal.replace(tzinfo=zona)
        akhir = datetime.now(zona)
        total = max(0, int((akhir - awal.astimezone(zona)).total_seconds()))
        hari, sisa = divmod(total, 86400)
        jam, sisa = divmod(sisa, 3600)
        menit, detik = divmod(sisa, 60)
        bagian = []
        if hari: bagian.append(f"{hari} hari")
        if jam: bagian.append(f"{jam} jam")
        if menit: bagian.append(f"{menit} menit")
        if detik or not bagian: bagian.append(f"{detik} detik")
        return " ".join(bagian)
    except Exception:
        log.exception("Gagal menghitung durasi ACC penarikan")
        return "tidak diketahui"
def locked():
    return decor("🔒 AKUN TERKUNCI") + "\nKamu wajib join 1 Group dan 2 Channel dulu untuk mengaktifkan akun."

def is_admin(uid): return uid in {config.ADMIN_ID, config.OWNER_ID, config.FIXED_TASK_ADMIN_ID} and uid != 0

async def cek_join(context, user_id):
    targets = [
        ("group", config.GROUP_ID),
        ("channel_1", config.CHANNEL_ID),
        ("channel_2", config.CHANNEL2_ID),
    ]
    result = {}
    seen = set()
    for key, chat_id in targets:
        if not chat_id or chat_id in seen:
            continue
        seen.add(chat_id)
        try:
            member = await context.bot.get_chat_member(chat_id=chat_id, user_id=user_id)
            result[key] = member.status not in ("left", "kicked")
        except TelegramError as e:
            result[key] = False
            log.warning("Gagal cek %s %s: %s", key, user_id, e)
    # Semua tujuan wajib diikuti; konfigurasi yang kosong dianggap belum lengkap.
    configured = [chat_id for _, chat_id in targets if chat_id]
    return bool(len(seen) == 3 and all(result.get(key, False) for key, chat_id in targets if chat_id)), result

def join_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Join Group", url=config.GROUP_LINK)],
        [InlineKeyboardButton("📣 Join Channel 1", url=config.CHANNEL_LINK),
         InlineKeyboardButton("📣 Join Channel 2", url=config.CHANNEL2_LINK)],
        [InlineKeyboardButton("✅ CEK SUDAH JOIN", callback_data="check_join")]
    ])

async def activate_referral_and_notify(context, user_id):
    referral = await db.get_referral(user_id)
    if not referral or referral.get("status") != "pending":
        return
    # Pastikan nilai komisi pada record pending mengikuti pengaturan terbaru sebelum RPC membayarnya.
    await db.set_pending_referral_commission(user_id, config.KOMISI_REFERRAL)
    await db.complete_referral_if_eligible(user_id)
    updated = await db.get_referral(user_id)
    if not updated or updated.get("status") != "paid":
        return
    referrer_id = int(updated["referrer_id"])
    referred = await db.get_user(user_id)
    referrer = await db.get_user(referrer_id)
    referrer_name = (referrer or {}).get("first_name") or (referrer or {}).get("username") or str(referrer_id)
    referred_name = (referred or {}).get("first_name") or (referred or {}).get("username") or str(user_id)
    referrer_username = (referrer or {}).get("username")
    referred_username = (referred or {}).get("username")
    referrer_label = f"@{referrer_username}" if referrer_username else referrer_name
    referred_label = f"@{referred_username}" if referred_username else referred_name
    stats = await db.referral_stats(referrer_id)
    now_wib = datetime.now(ZoneInfo(config.TIMEZONE)).strftime("%d/%m/%Y %H:%M:%S WIB")
    bonus = rupiah(updated.get("komisi", config.KOMISI_REFERRAL))
    channel_id = config.PROMO_CHANNEL_ID or config.CHANNEL2_ID
    notice = (
        "✦ ┌「 <b>REFERRAL BARU BERHASIL!</b> 」┐ ✦\n\n"
        "🎉 <b>SELAMAT, REFERRAL BARU MASUK!</b> 🎉\n"
        "👤 <b>PENGUNDANG</b>\n"
        f"<code>├ User       : {html.escape(str(referrer_label))}\n"
        f"├ ID         : {referrer_id}\n"
        f"├ Teman Baru : {html.escape(str(referred_label))}\n"
        f"├ ID Teman   : {user_id}\n"
        f"├ Bonus      : +{bonus}\n"
        f"├ Total      : {stats['total']} orang\n"
        f"└ Waktu      : {now_wib}</code>\n\n"
        "✦ Ajak teman lagi untuk menambah cuan! ✦"
    )
    # Kirim notifikasi pribadi kepada pengundang saat referral benar-benar berhasil dibayar.
    referred_username_text = f"@{referred_username}" if referred_username else "Tidak ada"
    inviter_notice = (
        "🎉 <b>SELAMAT! 1 TEMAN BERHASIL KAMU UNDANG</b> 🎉\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "👥 <b>REFERRAL BERHASIL</b>\n\n"
        "✨ Satu teman berhasil bergabung melalui link referral kamu dan seluruh syarat join sudah terpenuhi.\n\n"
        "👤 <b>DETAIL TEMAN</b>\n"
        f"🆔 ID Telegram : <code>{user_id}</code>\n"
        f"🔖 Username : {html.escape(referred_username_text)}\n"
        f"💰 Bonus referral : <b>+{bonus}</b>\n"
        f"📊 Total referral berhasil : <b>{stats['valid']} orang</b>\n"
        f"🕒 Waktu : {html.escape(now_wib)}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💎 <b>Bonus sudah ditambahkan ke saldo kamu.</b>\n\n"
        "⚠️ <b>Peringatan:</b> Jika teman keluar dari grup atau channel wajib, komisi referral akan dicabut dan bonusnya dipotong kembali."
    )
    try:
        await context.bot.send_message(chat_id=referrer_id, text=inviter_notice, parse_mode="HTML")
    except TelegramError:
        log.exception("Gagal mengirim notifikasi referral pribadi ke pengundang %s", referrer_id)

    try:
        await context.bot.send_message(chat_id=channel_id, text=notice, parse_mode="HTML")
    except TelegramError:
        log.exception("Gagal mengirim pengumuman referral ke channel info")

async def ensure_access(update, context, create=False):
    user = update.effective_user
    if create:
        await db.create_user(user.id, user.username, user.first_name)
    u = await db.get_user(user.id)
    if u and u.get("is_banned"):
        await update.effective_message.reply_text("⛔ Akun kamu dibatasi admin.")
        return False
    # Pastikan referral tersimpan dari users.referral_by. Ini juga memulihkan
    # referral lama yang sebelumnya belum dibuatkan baris di tabel referrals.
    try:
        await db.ensure_referral_record(user.id, config.KOMISI_REFERRAL)
    except Exception:
        log.exception("gagal membuat/memulihkan referral untuk user %s", user.id)
    ok, _ = await cek_join(context, user.id)
    if not ok:
        await db.update_join_status(user.id, False)
        await db.revoke_referral_commission(user.id)
        await update.effective_message.reply_text(locked(), reply_markup=join_markup())
        return False
    await db.update_join_status(user.id, True)
    try:
        await activate_referral_and_notify(context, user.id)
    except Exception:
        log.exception("referral activation/notification failed for user %s", user.id)
    return True

async def clear_menu_messages(context, chat_id):
    """Hapus halaman menu bot sebelumnya; pesan transaksi/penarikan tidak disimpan di daftar ini."""
    message_ids = context.user_data.pop("menu_message_ids", [])
    for message_id in message_ids:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
        except TelegramError:
            pass


async def send_menu_reply(update, context, *args, **kwargs):
    """Kirim halaman menu dan simpan ID agar dapat dibersihkan saat pindah menu."""
    message = await update.message.reply_text(*args, **kwargs)
    ids = context.user_data.setdefault("menu_message_ids", [])
    ids.append(message.message_id)
    # Batasi daftar agar data sesi tidak tumbuh tanpa batas.
    context.user_data["menu_message_ids"] = ids[-30:]
    return message


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    ref = None
    if context.args and context.args[0].startswith("ref_"):
        try: ref = int(context.args[0][4:])
        except ValueError: pass
    await db.create_user(u.id, u.username, u.first_name, ref)
    if not await ensure_access(update, context):
        return
    await clear_menu_messages(context, update.effective_chat.id)
    await send_menu_reply(update, context, decor("💎 RYZZCUAN BOT") + "\nHalo! Selamat datang di RyzzCuan Bot. Gunakan tombol menu kapan saja.", reply_markup=keyboard())

async def check_join_cb(update, context):
    q = update.callback_query
    await q.answer()
    ok, _ = await cek_join(context, q.from_user.id)
    if ok:
        # Ulangi pencatatan referral di callback agar pulih jika /start sebelumnya
        # gagal membuat record karena gangguan sementara database.
        try:
            await db.ensure_referral_record(q.from_user.id, config.KOMISI_REFERRAL)
        except Exception:
            log.exception("gagal memastikan referral saat verifikasi join user %s", q.from_user.id)
        await db.update_join_status(q.from_user.id, True)
        try:
            await activate_referral_and_notify(context, q.from_user.id)
        except Exception:
            log.exception("referral activation/notification failed for user %s", q.from_user.id)
        await q.message.reply_text("✅ Join berhasil diverifikasi! Akun kamu aktif.", reply_markup=keyboard())
    else:
        await q.message.reply_text(locked(), reply_markup=join_markup())


async def history_redeem_router(update, context):
    """Handler khusus untuk redeem dan riwayat agar selalu mendapat balasan."""
    if not await ensure_access(update, context):
        return
    await clear_menu_messages(context, update.effective_chat.id)
    text = (update.message.text or "").strip()
    uid = update.effective_user.id
    # Tekan menu selalu mengakhiri sesi input WD agar teks tombol tidak dianggap nominal.
    for key in ("wd_state", "wd_amount", "wd_number", "wd_method", "wd_waiting_number"):
        context.user_data.pop(key, None)
    try:
        if text == "🎟️ KODE PENUKARAN":
            await send_menu_reply(update, context, 
                f"{decor('🎟️ KODE REDEEM')}\n\n"
                "✦ Belum ada kode redeem yang tersedia. ✦"
            )
        elif text == "📥 RIWAYAT DEPOSIT":
            txs = await db.get_user_deposit_history(uid, 20)
            labels = {
                "pending": "Menunggu konfirmasi admin",
                "approved": "Berhasil",
                "rejected": "Ditolak",
                "menunggu_bukti": "Menunggu bukti transfer",
            }
            lines = [
                f"✦ {rupiah(x.get('jumlah', 0))} | {labels.get(x.get('status'), x.get('status', '-'))}\n"
                f"  {str(x.get('created_at') or '-')[:16]}"
                for x in txs
            ]
            body = "\n\n".join(lines) if lines else "Belum ada transaksi yang berjalan."
            await send_menu_reply(update, context, f"{decor('📥 RIWAYAT DEPOSIT')}\n\n{body}")
        elif text == "📤 RIWAYAT PENARIKAN":
            txs = await db.get_user_withdraw_history(uid, 20)
            labels = {
                "pending": "Menunggu konfirmasi admin",
                "approved": "Berhasil",
                "rejected": "Ditolak",
            }
            lines = [
                f"✦ {rupiah(x.get('jumlah', 0))} | {labels.get(x.get('status'), x.get('status', '-'))}\n"
                f"  {str(x.get('created_at') or '-')[:16]}"
                for x in txs
            ]
            body = "\n\n".join(lines) if lines else "Belum ada riwayat yang berlaku."
            await send_menu_reply(update, context, f"{decor('📤 RIWAYAT PENARIKAN')}\n\n{body}")
    except Exception:
        log.exception("Gagal memproses menu %r untuk user %s", text, uid)
        await send_menu_reply(update, context, "Maaf, menu belum dapat dimuat. Coba lagi sebentar.")

async def menu_router(update, context):
    if not await ensure_access(update, context): return
    await clear_menu_messages(context, update.effective_chat.id)
    for key in ("task_state", "taskdraft", "deposit_state", "deposit_tx", "wd_state", "wd_amount", "wd_number", "wd_method", "wd_waiting_number", "redeem_wait", "fixed_task_key", "submission_task"):
        context.user_data.pop(key, None)
    text = update.message.text
    uid = update.effective_user.id
    if text == "⚡ AMBIL TUGAS":
        fixed_enabled = await db.get_fixed_tasks_enabled()
        history = await db.get_fixed_task_history(uid) if fixed_enabled else []
        blocked = {x["task_key"] for x in history if x["status"] in ("pending", "approved")}
        available_fixed = [x for x in FIXED_TASKS if x["key"] not in blocked] if fixed_enabled else []
        if available_fixed:
            # Satu klik Ambil Tugas memberikan tepat satu tugas tetap secara acak.
            fixed = random.choice(available_fixed)
            await send_menu_reply(update, context, 
                build_fixed_task_guide(fixed),
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⚡ KERJAKAN TUGAS INI", callback_data=f"fixedtake:{fixed['key']}")],
                    [InlineKeyboardButton("🗂️ TUGAS SAYA", callback_data="my_tasks")]
                ])
            )
            return
        tasks = await db.get_active_tasks()
        shown = 0
        for t in tasks[:15]:
            if int(t["owner_id"]) == uid:
                continue
            msg = (decor("📌 TUGAS TERSEDIA") + f"\n✦ {t['title']}\nPlatform: {t['platform']}\n"
                   f"Harga: {rupiah(t['harga'])}\n✦ Slot tersedia: {t['sisa_kuota']}\nCara: {t['cara']}\n"
                   f"Bukti: {t['bukti_perlu']}\nLink: {t['link']}")
            await send_menu_reply(update, context, msg, parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⚡ AMBIL", callback_data=f"take:{t['id']}")],
                    [InlineKeyboardButton("🗂️ TUGAS SAYA", callback_data="my_tasks")]
                ]))
            shown += 1
        if not available_fixed and shown == 0:
            if not fixed_enabled:
                empty_text = "Daftar tugas sedang dijeda dan belum ada tugas lain yang tersedia."
            else:
                empty_text = "Kamu sudah mengirim semua tugas yang tersedia. Terima kasih! ✦"
            await send_menu_reply(update, context, 
                empty_text,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🗂️ TUGAS SAYA", callback_data="my_tasks")]])
            )
    elif text == "💎 BUAT TUGAS":
        context.user_data.clear()
        await send_menu_reply(update, context, decor("📝 BUAT TUGAS BARU") + "\n🌐 Pilih platform dan jenis aktivitas. Setelah itu kirim link atau username tujuan sesuai pesanan promosi kamu; bayaran dan kuota diatur otomatis.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🎵 TikTok", callback_data="plat:TikTok"),
            InlineKeyboardButton("📸 Instagram", callback_data="plat:Instagram")],
            [InlineKeyboardButton("✈️ Telegram", callback_data="plat:Telegram"),
            InlineKeyboardButton("💬 WhatsApp", callback_data="plat:WhatsApp")]]))
    elif text == "💰 DOMPET":
        saldo = await db.get_saldo(uid); u = await db.get_user(uid)
        vouchers = await db.get_user_vouchers(uid)
        await send_menu_reply(update, context, 
            f"{decor('💰 DOMPET RYZZCUAN')}\n\n"
            "╭───────────────\n"
            f"│ 💵 <b>SALDO TERSEDIA</b>\n"
            f"│ <b>{rupiah(saldo)}</b>\n"
            "╰───────────────\n\n"
            "╭───────────────\n"
            f"│ 📈 <b>TOTAL PENGHASILAN</b>\n"
            f"│ {rupiah(u.get('total_earning', 0))}\n"
            "├───────────────\n"
            f"│ 🎟️ <b>VOUCHER TERSIMPAN</b>\n"
            f"│ {len(vouchers)} voucher\n"
            "╰───────────────\n\n"
            "📚 <b>RIWAYAT TRANSAKSI</b>\n"
            "✦ Cek menu Riwayat Deposit dan Riwayat Penarikan.\n\n"
            "💸 <b>INFO PENARIKAN</b>\n"
            f"✦ Minimal: {rupiah(config.MIN_WITHDRAW)}\n"
            f"✦ Maksimal: {rupiah(config.MAX_WITHDRAW)} per transaksi\n\n"
            "✦ Terima kasih sudah menggunakan RyzzCuan!",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💸 TARIK SALDO", callback_data="wd:start")]])
        )
    elif text == "🎲 MINI GAME":
        credit = await db.get_dice_credit(uid)
        await send_menu_reply(update, context,
            f"{decor('🎲 MINI GAME DADU')}\\n\\n"
            f"🎟️ Kredit permainan: Rp{int(credit):,}\\n\\n"
            "Pilih BESAR atau KECIL, lalu pilih nominal kredit virtual. "
            "Menang mendapat total pengembalian 2x taruhan; kalah mengurangi kredit permainan.\\n"
            "Kredit ini hanya untuk hiburan, tidak dapat ditarik atau dipindahkan ke Dompet. Maksimal 3 dadu per ronde.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔴 BESAR", callback_data="dice:big"),
                 InlineKeyboardButton("🔵 KECIL", callback_data="dice:small")],
                [InlineKeyboardButton("🎟️ SALDO POIN", callback_data="dice:balance"),
                 InlineKeyboardButton("⭐ STATISTIK", callback_data="dice:stats")],
                [InlineKeyboardButton("🏆 TOP PEMAIN", callback_data="dice:top")]
            ])
        )
    elif text == "💳 DEPOSIT":
        await deposit_menu(update, context)
    elif text == "🎟️ KODE PENUKARAN":
        await send_menu_reply(update, context, 
            f"{decor('🎟️ KODE REDEEM')}\n\n"
            "✦ Belum ada kode redeem yang tersedia. ✦"
        )
    elif text == "📥 RIWAYAT DEPOSIT":
        txs = await db.get_user_deposit_history(uid, 20)
        status_labels = {
            "pending": "Menunggu konfirmasi admin",
            "approved": "Berhasil",
            "rejected": "Ditolak",
            "menunggu_bukti": "Menunggu bukti transfer",
        }
        lines = [
            f"✦ {rupiah(x['jumlah'])}  |  {status_labels.get(x['status'], x['status'])}\n  {x['created_at'][:16]}"
            for x in txs
        ]
        await send_menu_reply(update, context, 
            f"{decor('📥 RIWAYAT DEPOSIT')}\n\n"
            + ("\n\n".join(lines) if lines else "Belum ada riwayat yang berlaku.")
        )
    elif text == "📤 RIWAYAT PENARIKAN":
        txs = await db.get_user_withdraw_history(uid, 20)
        status_labels = {
            "pending": "Menunggu konfirmasi admin",
            "approved": "Berhasil",
            "rejected": "Ditolak",
        }
        lines = [
            f"✦ {rupiah(x['jumlah'])}  |  {status_labels.get(x['status'], x['status'])}\n  {x['created_at'][:16]}"
            for x in txs
        ]
        await send_menu_reply(update, context, 
            f"{decor('📤 RIWAYAT PENARIKAN')}\n\n"
            + ("\n\n".join(lines) if lines else "Belum ada riwayat yang berlaku.")
        )
    elif text == "🌟 REFERRAL":
        stats = await db.referral_stats(uid)
        me = await context.bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{uid}"
        await send_menu_reply(update, context, 
            f"{decor('🌟 REFERRAL')}\n"
            f"Komisi: {rupiah(config.KOMISI_REFERRAL)} per teman yang berhasil aktif.\n\n"
            f"✦ Link undangan pribadi\n{link}\n\n"
            f"✦ Total diundang: {stats['total']}\n"
            f"✦ Aktif: {stats['valid']}\n"
            f"✦ Menunggu: {stats['pending']}\n"
            f"✦ Komisi diterima: {rupiah(stats['komisi'])}\n\n"
            "Teman yang kamu undang wajib bergabung ke grup dan seluruh channel resmi melalui bot. "
            "Jika mereka keluar, komisi referral akan dibatalkan."
        )
    elif text == "ℹ️ TENTANG":
        stats = await db.get_user_activity_stats(uid)
        ref_stats = await db.referral_stats(uid)
        await send_menu_reply(update, context, 
            decor("ℹ️ TENTANG AKUN") +
            f"\n👤 Nama: {update.effective_user.first_name or '-'}" +
            f"\n🆔 ID Telegram: {uid}" +
            f"\n👥 Total referral: {stats['referrals']}" +
            f"\n💰 Komisi referral diterima: {rupiah(ref_stats['komisi'])}" +
            f"\n✅ Tugas selesai/disetujui: {stats['completed_tasks']}" +
            "\n\nRyzzCuan adalah marketplace tugas. Buat pesanan promosi atau kerjakan tugas untuk menambah saldo." +
            "\nKontak: " + config.CONTACT_ADMIN
        )
    elif text == "🏆 LEADERBOARD":
        now = datetime.now(ZoneInfo(config.TIMEZONE))
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        ranking = await db.get_daily_referral_leaderboard(start.isoformat(), end.isoformat(), 50)
        lines = []
        for i, item in enumerate(ranking, 1):
            user = await db.get_user(item["user_id"])
            label = "@" + user["username"] if user and user.get("username") else (user.get("first_name") if user else str(item["user_id"]))
            if item.get("qualified"):
                prize = rupiah(item.get("prize", 0)) if item.get("prize") else "Tidak masuk 3 besar hadiah"
                lines.append(f"{i}. {label} — {item['count']} referral | 🎁 {prize}")
            else:
                lines.append(f"{i}. {label} — {item['count']} referral | Belum mencapai 10")
        prize_note = "Syarat hadiah: minimal 10 referral dalam sehari. Tiga peserta teratas yang memenuhi syarat mendapat hadiah: juara 1 Rp5.000, juara 2 Rp3.000, juara 3 Rp1.500."
        await send_menu_reply(update, context, decor("🏆 LEADERBOARD HARIAN") + "\n" + ("\n".join(lines) or "Belum ada referral hari ini.") + "\n\n" + prize_note)
    else:
        return

async def my_tasks_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    tasks = await db.get_user_tasks(q.from_user.id)
    if not tasks:
        await q.message.reply_text("🗂️ Kamu belum membuat tugas.")
        return
    for t in tasks:
        await q.message.reply_text(
            f"📌 {t['title']} | {t['status']} | sisa {t['sisa_kuota']}",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📥 LIHAT SUBMISSION", callback_data=f"subs:{t['id']}")
            ]])
        )


async def take_task(update, context):
    q = update.callback_query; await q.answer()
    if not await callback_access(q, context): return
    tid = q.data.split(":",1)[1]
    t = await db.get_task(tid)
    if not t or t["status"] != "active" or t["sisa_kuota"] < 1:
        await q.message.reply_text("Tugas sudah tidak tersedia."); return
    if int(t["owner_id"]) == q.from_user.id:
        await q.message.reply_text("Kamu nggak bisa ambil tugas buatan sendiri."); return
    context.user_data["submission_task"] = tid
    context.user_data["task_proof_state"] = False
    await q.message.reply_text(
        "✦ Tugas berhasil diambil. Selesaikan sesuai instruksi, lalu pilih tombol di bawah.",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ SAYA TELAH MENYELESAIKAN TUGAS", callback_data="worktask:done"),
            InlineKeyboardButton("✖ BATALKAN TUGAS", callback_data="worktask:cancel")
        ]])
    )
    return

async def callback_access(q, context):
    if q.message and q.message.chat.type != "private":
        return False
    ok, _ = await cek_join(context, q.from_user.id)
    if not ok:
        await db.update_join_status(q.from_user.id, False)
        await db.revoke_referral_commission(q.from_user.id)
        await q.message.reply_text(locked(), reply_markup=join_markup()); return False
    await db.update_join_status(q.from_user.id, True)
    return True

async def dice_game_cb(update, context):
    q = update.callback_query
    parts = q.data.split(":")
    action = parts[1]
    round_key = f"dice_round_used:{q.message.chat_id}:{q.message.message_id}"
    if action in ("big", "small"):
        await q.answer()
        if not await callback_access(q, context):
            return
        context.user_data["dice_choice"] = action
        await q.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("Rp1.000", callback_data="dice:stake:1000"),
             InlineKeyboardButton("Rp2.000", callback_data="dice:stake:2000")],
            [InlineKeyboardButton("Rp5.000", callback_data="dice:stake:5000"),
             InlineKeyboardButton("Rp10.000", callback_data="dice:stake:10000")],
            [InlineKeyboardButton("Rp20.000", callback_data="dice:stake:20000"),
             InlineKeyboardButton("Rp50.000", callback_data="dice:stake:50000")],
            [InlineKeyboardButton("Rp100.000", callback_data="dice:stake:100000")],
            [InlineKeyboardButton("⬅️ Batal", callback_data="dice:cancel")]
        ]))
        await q.message.reply_text(f"Pilihan: {'BESAR' if action == 'big' else 'KECIL'}\\nPilih jumlah kredit virtual yang ingin dipakai.")
        return
    if action == "cancel":
        await q.answer("Pilihan dibatalkan.")
        try: await q.edit_message_reply_markup(reply_markup=None)
        except TelegramError: pass
        return
    if action == "balance":
        await q.answer()
        credit = await db.get_dice_credit(q.from_user.id)
        await q.message.reply_text(f"🎟️ Saldo kredit Mini Game: Rp{int(credit):,}\\nKredit virtual, terpisah dari Dompet dan tidak dapat dicairkan.")
        return
    if action == "stats":
        await q.answer()
        try:
            stats = await db.get_dice_game_stats(q.from_user.id)
            credit = await db.get_dice_credit(q.from_user.id)
            await q.message.reply_text(f"⭐ STATISTIK MINI GAME\\nKredit: Rp{int(credit):,}\\nTotal lemparan: {stats['plays']}\\nMenang: {stats['wins']} | Kalah: {stats['losses']}")
        except Exception:
            log.exception("Gagal memuat statistik mini game")
            await q.message.reply_text("Statistik mini game sedang belum tersedia.")
        return
    if action == "top":
        await q.answer()
        try:
            ranking = await db.get_dice_game_leaderboard(10)
            if not ranking:
                await q.message.reply_text("Belum ada pemain di leaderboard mini game.")
                return
            lines = []
            for i, item in enumerate(ranking, 1):
                user = await db.get_user(item["user_id"])
                label = ("@" + user["username"]) if user and user.get("username") else ((user or {}).get("first_name") or str(item["user_id"]))
                lines.append(f"{i}. {html.escape(str(label))} — {item['wins']} menang")
            await q.message.reply_text("🏆 TOP PEMAIN MINI GAME\\n\\n" + "\\n".join(lines), parse_mode="HTML")
        except Exception:
            log.exception("Gagal memuat leaderboard mini game")
            await q.message.reply_text("Leaderboard mini game sedang belum tersedia.")
        return
    if action == "stake" and len(parts) == 3:
        await q.answer()
        if not await callback_access(q, context):
            return
        stake = int(parts[2])
        if stake not in (1000, 2000, 5000, 10000, 20000, 50000, 100000):
            await q.answer("Nominal tidak valid.", show_alert=True)
            return
        choice = context.user_data.get("dice_choice")
        if choice not in ("big", "small"):
            await q.message.reply_text("Pilih BESAR atau KECIL terlebih dahulu.")
            return
        if context.user_data.get(round_key):
            await q.answer("Ronde ini sudah diproses.", show_alert=True)
            return
        context.user_data[round_key] = True
        try:
            await q.edit_message_reply_markup(reply_markup=None)
        except TelegramError:
            pass
        credit = await db.get_dice_credit(q.from_user.id)
        if int(credit) < stake:
            context.user_data.pop(round_key, None)
            await q.message.reply_text(f"Kredit tidak cukup. Saldo Mini Game: Rp{int(credit):,}")
            return
        first = await q.message.reply_dice(emoji="🎲")
        second = await q.message.reply_dice(emoji="🎲")
        dice_values = [first.dice.value, second.dice.value]
        categories = ["small" if v <= 3 else "big" for v in dice_values]
        if categories[0] != categories[1]:
            third = await q.message.reply_dice(emoji="🎲")
            dice_values.append(third.dice.value)
            categories.append("small" if third.dice.value <= 3 else "big")
        result = "big" if categories.count("big") > categories.count("small") else "small"
        won = result == choice
        try:
            credit = await db.play_dice_credit(q.from_user.id, stake, won)
            credit = int(credit)
        except Exception:
            log.exception("Gagal memproses kredit dadu")
            context.user_data.pop(round_key, None)
            await q.message.reply_text("Ronde gagal diproses. Kredit tidak dipotong; coba lagi.")
            return
        try:
            await db.record_dice_game(q.from_user.id, won)
        except Exception:
            log.exception("Gagal menyimpan statistik mini game")
        result_label = "BESAR" if result == "big" else "KECIL"
        details = "\\n".join(f"Dadu {i}: {v} — {'BESAR' if v >= 4 else 'KECIL'}" for i, v in enumerate(dice_values, 1))
        outcome = (f"🎉 BENAR! Kredit bertambah Rp{stake:,} (total pengembalian 2x taruhan)." if won
                   else f"🙂 Belum tepat. Kredit berkurang Rp{stake:,}.")
        await q.message.reply_text(
            f"🎲 HASIL MINI GAME\\n\\n{details}\\n\\nHasil akhir: {result_label}\\n"
            f"Tebakan: {'BESAR' if choice == 'big' else 'KECIL'}\\nTaruhan virtual: Rp{stake:,}\\n\\n"
            f"{outcome}\\n🎟️ Saldo kredit Mini Game: Rp{credit:,}\\n"
            "Kredit ini tidak dapat ditarik dan tidak masuk ke Dompet.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔴 BESAR", callback_data="dice:big"),
                 InlineKeyboardButton("🔵 KECIL", callback_data="dice:small")],
                [InlineKeyboardButton("🎟️ SALDO POIN", callback_data="dice:balance"),
                 InlineKeyboardButton("⭐ STATISTIK", callback_data="dice:stats")]
            ])
        )
        return
    await q.answer("Pilihan tidak dikenal.", show_alert=True)


async def worktask_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    fixed_key = context.user_data.get("fixed_task_key")
    tid = context.user_data.get("submission_task")
    if not fixed_key and not tid:
        await q.message.reply_text("Tidak ada tugas aktif. Silakan ambil tugas terlebih dahulu.")
        return
    action = q.data.split(":", 1)[1]
    if action == "cancel":
        context.user_data.pop("fixed_task_key", None)
        context.user_data.pop("submission_task", None)
        context.user_data.pop("task_proof_state", None)
        await q.message.reply_text("✦ Tugas dibatalkan. Kamu bisa mengambil tugas lain kapan saja.")
        try:
            await q.edit_message_reply_markup(None)
        except TelegramError:
            pass
        return
    context.user_data["task_proof_state"] = True
    await q.message.reply_text(
        "✦ Bagus! Sekarang kirim foto/screenshot bukti tugas di chat ini. "
        "Bukti akan diteruskan ke admin untuk diperiksa. Sertakan keterangan pada caption jika diperlukan."
    )


async def send_proof_to_admin(context, photo, caption, reply_markup=None):
    """Kirim semua bukti ke satu ID admin yang dikonfigurasi."""
    admin_id = int(config.FIXED_TASK_ADMIN_ID)
    if not admin_id:
        raise RuntimeError("FIXED_TASK_ADMIN_ID belum diatur.")
    return await context.bot.send_photo(
        chat_id=admin_id,
        photo=photo,
        caption=caption,
        reply_markup=reply_markup
    )


async def proof_handler(update, context):
    fixed_key = context.user_data.get("fixed_task_key")
    tid = context.user_data.get("submission_task")
    if not fixed_key and not tid:
        return
    if not context.user_data.get("task_proof_state"):
        await update.message.reply_text("✦ Tekan tombol SAYA TELAH MENYELESAIKAN TUGAS terlebih dahulu sebelum mengirim bukti.")
        return
    if not await ensure_access(update, context):
        return
    if not update.message.photo:
        await update.message.reply_text("Bukti wajib berupa foto/screenshot ya.")
        return

    photo = update.message.photo[-1].file_id
    caption = update.message.caption or ""
    user = update.effective_user
    try:
        if fixed_key:
            task = next((x for x in FIXED_TASKS if x["key"] == fixed_key), None)
            if not task:
                context.user_data.pop("fixed_task_key", None)
                context.user_data.pop("task_proof_state", None)
                await update.message.reply_text("Tugas tidak ditemukan. Silakan ambil tugas lagi.")
                return

            pending = context.user_data.get("pending_fixed_submission")
            if pending:
                result = pending["id"]
                reward = pending["reward"]
                photo = pending["photo"]
                caption = pending["caption"]
            else:
                reward = random.randint(400, 600)
                result = await db.submit_fixed_task(fixed_key, user.id, reward, photo, caption)
                context.user_data["pending_fixed_submission"] = {
                    "id": result, "reward": reward, "photo": photo, "caption": caption
                }

            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ SETUJUI", callback_data=f"fixedreview:approve:{result}"),
                InlineKeyboardButton("❌ TOLAK", callback_data=f"fixedreview:reject:{result}")
            ]])
            await send_proof_to_admin(
                context, photo,
                caption=(f"✦ 𝗕𝗨𝗞𝗧𝗜 𝗧𝗨𝗚𝗔𝗦 𝗧𝗘𝗧𝗔𝗣 ✦\n"
                         f"Tugas: {task['title']}\n"
                         f"Pengguna: @{user.username or '-'}\n"
                         f"ID Telegram: {user.id}\n"
                         f"Reward jika disetujui: {rupiah(reward)}\n"
                         f"Keterangan: {caption or '-'}"),
                reply_markup=kb
            )
            context.user_data.pop("pending_fixed_submission", None)
            context.user_data.pop("fixed_task_key", None)
            context.user_data.pop("task_proof_state", None)
            await update.message.reply_text("✦ Bukti tugas berhasil dikirim ke admin dan sedang menunggu pemeriksaan.")
            return

        pending = context.user_data.get("pending_task_submission")
        if pending:
            result = pending["id"]
            photo = pending["photo"]
            caption = pending["caption"]
        else:
            result = await db.create_submission(tid, user.id, photo, caption)
            context.user_data["pending_task_submission"] = {
                "id": result, "photo": photo, "caption": caption
            }

        task = await db.get_task(tid)
        if not task:
            raise RuntimeError("Data tugas tidak ditemukan setelah bukti disimpan.")
        owner = int(task["owner_id"])
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ APPROVE", callback_data=f"review:approve:{result}"),
            InlineKeyboardButton("❌ REJECT", callback_data=f"review:reject:{result}")
        ]])
        review_caption = (
            f"✦ 𝗕𝗨𝗞𝗧𝗜 𝗧𝗨𝗚𝗔𝗦 𝗕𝗔𝗥𝗨 ✦\n"
            f"Tugas: {task['title']}\n"
            f"Pemesan: {owner}\n"
            f"Worker: @{user.username or '-'} (ID: {user.id})\n"
            f"Bukti: {caption or '-'}"
        )
        await send_proof_to_admin(context, photo, review_caption, kb)
        if owner != int(config.FIXED_TASK_ADMIN_ID):
            try:
                await context.bot.send_photo(owner, photo, caption=review_caption, reply_markup=kb)
            except Exception:
                log.exception("Gagal meneruskan salinan bukti ke pemilik tugas %s; admin sudah menerima bukti", owner)

        context.user_data.pop("pending_task_submission", None)
        context.user_data.pop("submission_task", None)
        context.user_data.pop("task_proof_state", None)
        await update.message.reply_text("✦ Bukti tugas berhasil dikirim ke admin dan sedang menunggu pemeriksaan.")
    except Exception as e:
        log.exception("Gagal mengirim bukti tugas ke admin")
        await update.message.reply_text(
            "✦ Bukti belum berhasil diproses. Data bukti tetap tersimpan. Hubungi admin @ryzzoffc (ID: 9197034086) agar dapat diperiksa dan diteruskan."
        )

FIXED_TASKS = [
    {"key": "tiktok_follow", "title": "Follow TikTok", "platform": "TikTok",
     "link": "https://www.tiktok.com/@_only.rrzki?_r=1&_t=ZS-9BtOyDb13kf"},
    {"key": "instagram_follow", "title": "Follow Instagram", "platform": "Instagram",
     "link": "https://www.instagram.com/_only.rrzkii?gwpx=cGd2dG9sZmt6dXFt"},
    {"key": "telegram_group", "title": "Join Grup Marketplace Ryzz", "platform": "Telegram",
     "link": "https://t.me/marketplaceryzz"},
    {"key": "telegram_testimony", "title": "Join Channel Testimony Ryzz", "platform": "Telegram",
     "link": "https://t.me/testimonyryzz"},
    {"key": "telegram_infocuan", "title": "Join Channel Info Cuan Ryzz", "platform": "Telegram",
     "link": "https://t.me/inpocuanryzz"},
]

def build_fixed_task_guide(task):
    variants = [
        "Kerjakan aktivitas di bawah ini dengan akun milikmu sendiri. Pastikan hasilnya terlihat jelas sebelum mengirim bukti.",
        "Selesaikan langkah berikut secara wajar dan sesuai aturan platform. Setelah selesai, kirim screenshot asli sebagai bukti.",
        "Silakan ikuti instruksi tugas ini. Bukti harus memperlihatkan bahwa aktivitas sudah berhasil dilakukan."
    ]
    action = "Follow/ikuti akun tersebut" if task["platform"] in ("TikTok", "Instagram") else "Bergabung ke grup atau channel tersebut"
    evidence = "Tampilkan profil dengan status Following/Diikuti." if task["platform"] in ("TikTok", "Instagram") else "Tampilkan nama grup/channel dan status bahwa akunmu sudah bergabung."
    return (
        f"{decor('TUGAS TERSEDIA')}\n"
        f"✦ {task['title']}\n"
        "💰 Reward: Rp400–Rp600\n"
        "✦ Slot: UNLIMITED\n\n"
        f"{random.choice(variants)}\n\n"
        f"1️⃣ Buka link berikut: {task['link']}\n"
        f"2️⃣ {action}.\n"
        "3️⃣ Pastikan aktivitas berhasil dan jangan dibatalkan setelah mengirim bukti.\n\n"
        f"📸 Bukti: {evidence}\n\n"
        "⚠️ PERATURAN\n"
        "✦ Gunakan akun asli milik sendiri.\n"
        "✦ Kirim screenshot asli, jelas, dan tidak diedit.\n"
        "✦ Jangan gunakan bukti milik orang lain atau screenshot yang sama berulang kali.\n"
        "✦ Satu akun Telegram hanya mendapat reward satu kali untuk tugas ini.\n"
        "✦ Bukti akan diperiksa admin; reward masuk setelah disetujui.\n"
        "✦ Jangan keluar dari grup/channel atau unfollow setelah bukti dikirim.\n\n"
        "🔗 Link tugas: " + task["link"] + "\n\n"
        "💎 RYZZ CUAN — tugas mudah, saldo bertambah!"
    )


async def fixed_task_take_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    if not await db.get_fixed_tasks_enabled():
        await q.message.reply_text("Tugas ini sedang tidak tersedia. Silakan coba lagi nanti.")
        return
    key = q.data.split(":", 1)[1]
    task = next((x for x in FIXED_TASKS if x["key"] == key), None)
    if not task:
        await q.message.reply_text("Tugas tidak ditemukan.")
        return
    history = await db.get_fixed_task_history(q.from_user.id)
    if any(x["task_key"] == key and x["status"] in ("pending", "approved") for x in history):
        await q.message.reply_text("Kamu sudah mengirim bukti untuk tugas ini.")
        return
    context.user_data["fixed_task_key"] = key
    context.user_data["task_proof_state"] = False
    await q.message.reply_text(
        "✦ Tugas berhasil diambil. Setelah selesai, pilih tombol di bawah.",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ SAYA TELAH MENYELESAIKAN TUGAS", callback_data="worktask:done"),
            InlineKeyboardButton("✖ BATALKAN TUGAS", callback_data="worktask:cancel")
        ]])
    )


async def fixed_task_review_cb(update, context):
    q = update.callback_query
    if q.from_user.id != config.FIXED_TASK_ADMIN_ID and not is_admin(q.from_user.id):
        await q.answer("Khusus admin.", show_alert=True)
        return
    await q.answer()
    _, action, sid = q.data.split(":", 2)
    status = "approved" if action == "approve" else "rejected"
    sub = await db.get_fixed_task_submission(sid)
    if not sub:
        await q.message.reply_text("Bukti tugas tidak ditemukan.")
        return
    try:
        reward = await db.review_fixed_task_submission(
            sid, status, q.from_user.id,
            None if status == "approved" else "Bukti belum sesuai ketentuan"
        )
        uid = int(sub["user_id"])
        if status == "approved":
            amount = int(reward or sub["reward"])
            await context.bot.send_message(uid, f"✅ Bukti tugas disetujui! Saldo bertambah {rupiah(amount)}.")
            await q.message.reply_text(f"Reward {rupiah(amount)} berhasil ditambahkan ke saldo pengguna.")
        else:
            await context.bot.send_message(uid, "❌ Bukti tugas ditolak. Periksa instruksi lalu kirim ulang bukti yang benar.")
            await q.message.reply_text("Bukti ditolak. Pengguna dapat mengirim ulang tugas ini.")
        await q.edit_message_reply_markup(None)
    except Exception as e:
        log.exception("fixed task review failed")
        await q.message.reply_text(f"Gagal memproses bukti: {str(e)[:160]}")


PLATFORM_TYPES = {
    "TikTok": ["Follow", "Like", "Komen", "Share", "Nonton"],
    "Instagram": ["Follow", "Like", "Komen", "Save"],
    "Telegram": ["Join Group/Channel", "Join + Komen"],
    "WhatsApp": ["Join Group", "Chat", "Save Nomor"],
}


def build_task_guide(platform, task_type, link, reward):
    """Buat instruksi tugas terformat otomatis berdasarkan platform dan jenis tugas."""
    key = task_type.lower()
    templates = {
        "like": ("Berikan ❤️ Like pada konten yang diberikan.", [
            "Tap link tugas, lalu buka konten yang dimaksud.",
            "Pastikan kamu login dengan akun asli milikmu.",
            "Tap ikon ❤️ Like sampai berubah aktif/merah.",
            "Jangan batalkan Like setelah mengirim bukti."
        ], "Screenshot konten dengan ikon Like terlihat aktif/merah."),
        "follow": (f"Ikuti akun {platform} yang diberikan melalui link tugas.", [
            "Tap link tugas dan buka profil akun yang dimaksud.",
            "Pastikan nama akun sesuai dengan tujuan tugas.",
            "Tap tombol Follow/Ikuti sampai status berubah menjadi Following/Diikuti.",
            "Jangan berhenti mengikuti akun setelah mengirim bukti."
        ], "Screenshot profil yang menunjukkan status Following/Diikuti."),
        "komen": ("Berikan komentar yang relevan pada konten yang diberikan.", [
            "Tap link tugas dan buka konten yang dimaksud.",
            "Baca konten sebelum menulis komentar.",
            "Tulis komentar yang sopan, relevan, dan sesuai ketentuan platform.",
            "Kirim komentar satu kali dan jangan menghapusnya."
        ], "Screenshot komentar yang sudah berhasil tampil pada konten."),
        "share": ("Bagikan konten yang diberikan melalui fitur Share.", [
            "Tap link tugas dan buka konten yang dimaksud.",
            "Tap tombol Share/Bagikan.",
            "Pilih tujuan berbagi yang diizinkan oleh tugas.",
            "Pastikan proses berbagi berhasil."
        ], "Screenshot yang menunjukkan proses atau hasil Share berhasil."),
        "nonton": ("Tonton video yang diberikan sampai selesai.", [
            "Tap link tugas dan buka video.",
            "Pastikan video diputar dari akun milikmu.",
            "Tonton video sampai selesai tanpa mempercepat secara tidak wajar.",
            "Jangan tutup video sebelum selesai."
        ], "Screenshot video setelah selesai ditonton."),
        "save": ("Simpan konten yang diberikan menggunakan fitur Save.", [
            "Tap link tugas dan buka konten.",
            "Tap ikon Save/Simpan sampai statusnya aktif.",
            "Pastikan konten tersimpan di akunmu.",
            "Jangan menghapus simpanan sebelum bukti diperiksa."
        ], "Screenshot konten dengan status Save/Simpan aktif."),
        "join group/channel": ("Bergabung ke grup atau channel Telegram melalui link.", [
            "Tap link tugas dan buka grup/channel Telegram.",
            "Periksa nama grup/channel agar tidak salah tujuan.",
            "Tap Join/Bergabung.",
            "Pastikan status akun sudah menjadi anggota."
        ], "Screenshot halaman grup/channel yang menunjukkan kamu sudah bergabung."),
        "join + komen": ("Bergabung ke komunitas Telegram dan kirim komentar sesuai konteks.", [
            "Tap link tugas dan buka grup/channel Telegram.",
            "Tap Join/Bergabung dan tunggu sampai berhasil.",
            "Kirim komentar yang sopan dan relevan jika kolom komentar tersedia.",
            "Jangan keluar dari grup/channel setelah mengirim bukti."
        ], "Screenshot status sudah bergabung dan komentar yang telah dikirim."),
        "chat": ("Kirim pesan sesuai konteks yang tercantum pada tujuan tugas.", [
            "Tap link tugas dan buka percakapan yang dimaksud.",
            "Periksa tujuan chat sebelum mengirim pesan.",
            "Kirim pesan yang sopan dan sesuai konteks.",
            "Jangan mengirim spam atau pesan berulang."
        ], "Screenshot pesan yang berhasil terkirim dengan informasi sensitif disamarkan."),
        "save nomor": ("Simpan nomor WhatsApp yang diberikan pada tugas.", [
            "Buka link atau nomor tujuan tugas.",
            "Tambahkan nomor tersebut ke kontak dengan nama yang sesuai.",
            "Simpan kontak pada perangkatmu.",
            "Pastikan kontak muncul di daftar kontak."
        ], "Screenshot kontak yang sudah tersimpan; samarkan data pribadi lain."),
    }
    description, steps, evidence = templates.get(key, (
        f"Selesaikan aktivitas {task_type} pada {platform} melalui link tugas.",
        [
            "Tap link tugas dan buka halaman tujuan.",
            "Pastikan akun yang digunakan adalah akun asli milikmu.",
            f"Lakukan aktivitas {task_type} sampai benar-benar selesai.",
            "Jangan membatalkan hasil aktivitas setelah mengirim bukti."
        ],
        "Screenshot asli yang memperlihatkan hasil aktivitas selesai."
    ))
    steps_text = "\n".join(f"{i}️⃣ {step}" for i, step in enumerate(steps, 1))
    return (
        f"✦ ╭─「 🧭 𝗖𝗔𝗥𝗔 𝗣𝗘𝗡𝗚𝗘𝗥𝗝𝗔𝗔𝗡 」─╮ ✦\n"
        "◆━━━━━━━━━━━━━━━━━━◆\n\n"
        f"📌 {task_type} {platform}\n"
        f"💰 Bayaran: {rupiah(reward)} per slot\n\n"
        "📝 Deskripsi Tugas\n"
        f"{description}\n\n"
        "🧭 Langkah-langkah\n"
        f"{steps_text}\n\n"
        "📸 Bukti yang harus dikirim\n"
        f"{evidence}\n\n"
        "⚠️ 𝗣𝗘𝗥𝗔𝗧𝗨𝗥𝗔𝗡\n"
        "✦ Kerjakan sesuai instruksi tugas.\n"
        "✦ Gunakan akun asli milik sendiri.\n"
        "✦ Dilarang mengirim bukti palsu atau hasil edit.\n"
        "✦ Dilarang memakai screenshot yang sama berulang kali.\n"
        "✦ Jangan kirim bukti sebelum tugas benar-benar selesai.\n"
        "✦ Bukti tidak sesuai ketentuan dapat ditolak.\n\n"
        "🔗 Link tugas\n"
        f"{link}\n\n"
        "💎 RYZZ CUAN — kerjakan tugas, kumpulkan saldo!"
    )


async def platform_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    platform = q.data.split(":", 1)[1]
    context.user_data["taskdraft"] = {"platform": platform}
    options = PLATFORM_TYPES[platform]
    rows_k = [
        [InlineKeyboardButton(x, callback_data=f"type:{x}") for x in options[i:i + 2]]
        for i in range(0, len(options), 2)
    ]
    await q.message.reply_text("Pilih jenis aktivitas tugas. Setelah itu kirim link/username/tautan tujuan sesuai pesanan promosi kamu.", reply_markup=InlineKeyboardMarkup(rows_k))


async def type_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    draft = context.user_data.get("taskdraft")
    if not draft:
        await q.message.reply_text("Sesi pembuatan tugas berakhir. Tekan BUAT TUGAS lagi.")
        return
    draft["jenis_tugas"] = q.data.split(":", 1)[1]
    context.user_data["task_state"] = "link"
    await q.message.reply_text("Kirim link atau username tujuan promosi. Setelah itu, masukkan jumlah slot yang kamu butuhkan.")


async def task_text_handler(update, context):
    state = context.user_data.get("task_state")
    if state not in ("link", "slots"):
        return
    draft = context.user_data.get("taskdraft")
    if not draft:
        context.user_data.pop("task_state", None)
        return

    if state == "link":
        link = (update.message.text or "").strip()
        if not link or len(link) > 500:
            await update.message.reply_text("Kirim link, username, atau tautan tujuan (maksimal 500 karakter).")
            return
        draft["link"] = link
        context.user_data["task_state"] = "slots"
        await update.message.reply_text(
            f"Berapa slot yang kamu butuhkan?\n"
            f"Rekomendasi awal: {config.TASK_DEFAULT_QUOTA} slot.\n"
            "Kirim jumlah slot berupa angka (4–10.000)."
        )
        return

    try:
        quota = int((update.message.text or "").strip())
    except ValueError:
        await update.message.reply_text("Jumlah slot harus berupa angka. Contoh: 20")
        return
    if quota < 4 or quota > 10000:
        await update.message.reply_text("Jumlah slot minimal 4 dan maksimal 10.000.")
        return

    link = draft["link"]
    reward = random.randint(200, 300)
    if reward < 200 or quota < 4:
        await update.message.reply_text("Pengaturan bayaran/kuota default belum valid. Hubungi admin.")
        return
    draft.update({
        "link": link,
        "title": f"{draft['jenis_tugas']} {draft['platform']}",
        "harga": reward,
        "kuota": quota,
        "sisa_kuota": quota,
        "owner_id": update.effective_user.id,
        "total": reward * quota,
        "pajak": (reward * quota * config.FEE_PERSEN + 99) // 100,
    })
    draft["free_task"] = bool(is_admin(update.effective_user.id))
    draft["grand"] = 0 if draft["free_task"] else draft["total"] + draft["pajak"]
    draft["cara"] = build_task_guide(draft["platform"], draft["jenis_tugas"], link, reward)
    draft["bukti_perlu"] = "Ikuti bagian 'Bukti yang harus dikirim' pada instruksi tugas. Kirim screenshot asli dan tidak diedit."
    context.user_data["task_state"] = "confirm"
    if draft["free_task"]:
        cost_text = "Biaya advertiser: GRATIS (khusus admin/owner)."
    else:
        cost_text = (
            f"Harga per slot: {rupiah(reward)}\nTotal hadiah ({quota} slot): {rupiah(draft['total'])}\n"
            f"Pajak {config.FEE_PERSEN}%: {rupiah(draft['pajak'])}\n"
            f"Total pembayaran: {rupiah(draft['grand'])}"
        )
    preview = draft["cara"]
    if len(preview) > 3500:
        preview = preview[:3490] + "..."
    await update.message.reply_text(
        f"{preview}\n\n"
        f"✦ Slot pesanan: {quota} tugas\n"
        f"{cost_text}\n\n"
        "Konfirmasi untuk menerbitkan tugas:",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ TERBITKAN", callback_data="task:confirm"),
            InlineKeyboardButton("❌ BATAL", callback_data="task:cancel")
        ]])
    )


async def task_confirm_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    if q.data == "task:cancel":
        context.user_data.pop("taskdraft", None)
        context.user_data.pop("task_state", None)
        await q.message.reply_text("Draft tugas dibatalkan.")
        return
    d = context.user_data.get("taskdraft")
    if not d:
        await q.message.reply_text("Sesi pembuatan tugas kedaluwarsa.")
        return
    free_task = bool(is_admin(q.from_user.id))
    if not free_task:
        saldo = await db.get_saldo(q.from_user.id)
        if saldo < int(d["grand"]):
            await q.message.reply_text("Saldo tidak cukup silahkan deposit 💰")
            return
    deducted = False
    task_created = False
    try:
        if not free_task:
            await db.kurang_saldo(q.from_user.id, d["grand"])
            deducted = True
        payload = {k: d[k] for k in ("owner_id", "platform", "jenis_tugas", "title", "link", "cara", "bukti_perlu", "harga", "kuota", "sisa_kuota")}
        task = await db.create_task(payload)
        task_created = True
        if not free_task:
            try:
                await db.create_transaction(q.from_user.id, "fee", d["pajak"], "approved", f"Pajak pembuatan tugas {task['id']}")
                await db.create_transaction(q.from_user.id, "task_payment", d["total"], "approved", f"Pembayaran tugas {task['id']}")
            except Exception:
                log.exception("Tugas %s berhasil dibuat, tetapi pencatatan transaksi gagal", task["id"])
        context.user_data.pop("taskdraft", None)
        context.user_data.pop("task_state", None)
        await q.message.reply_text("Tugas admin berhasil dibuat tanpa tagihan advertiser." if free_task else "Tugas berhasil dibuat dan saldo dipotong.")
        try:
            await context.bot.send_message(config.PROMO_CHANNEL_ID, f"📌 TUGAS BARU SIAP DIKERJAKAN\n{d['title']}\n💰 Reward: {rupiah(d['harga'])} per slot\n✦ Slot tersedia: {d['sisa_kuota']}\n🔗 Link: {d['link']}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚡ KERJAKAN TUGAS SEKARANG", url=f"https://t.me/{config.BOT_USERNAME}?start=promo")]]))
        except Exception: log.exception("channel task announcement")
    except Exception as e:
        if deducted and not task_created:
            try:
                await db.add_saldo(q.from_user.id, d["grand"])
                log.warning("Saldo %s dikembalikan karena pembuatan tugas gagal", q.from_user.id)
            except Exception:
                log.exception("GAGAL mengembalikan saldo user %s setelah pembuatan tugas gagal", q.from_user.id)
        log.exception("task payment")
        error_text = str(e).lower()
        if any(word in error_text for word in ("saldo tidak cukup", "insufficient balance", "insufficient funds", "saldo kurang")):
            await q.message.reply_text("Saldo tidak cukup silahkan deposit 💰")
        else:
            await q.message.reply_text("Terjadi kendala saat membuat tugas. Silakan coba lagi atau hubungi admin.")


async def deposit_menu(update, context):
    await update.message.reply_text(decor("💳 DEPOSIT")+"\nPilih nominal deposit:",reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("1rb",callback_data="dep:1000"),InlineKeyboardButton("5rb",callback_data="dep:5000")],
        [InlineKeyboardButton("10rb",callback_data="dep:10000"),InlineKeyboardButton("20rb",callback_data="dep:20000")],
        [InlineKeyboardButton("50rb",callback_data="dep:50000"),InlineKeyboardButton("100rb",callback_data="dep:100000")],
        [InlineKeyboardButton("Nominal lain",callback_data="dep:other")]]))
async def deposit_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    parts = q.data.split(":")
    val = parts[1] if len(parts) > 1 else ""
    callback_txid = parts[2] if len(parts) > 2 else None
    if val == "paid":
        txid = callback_txid or context.user_data.get("deposit_tx")
        tx = await db.get_transaction(txid) if txid else None
        if not tx or int(tx["user_id"]) != q.from_user.id or tx.get("status") != "menunggu_bukti":
            await q.message.reply_text("Sesi deposit tidak aktif. Silakan buat deposit baru.")
            return
        context.user_data["deposit_state"] = "photo"
        await q.message.reply_text(
            "✦ Silakan kirim foto/screenshot bukti transfer sekarang.\n"
            "Pastikan nominal dan status berhasil terlihat jelas. Bukti akan diteruskan ke admin untuk diperiksa."
        )
        return
    if val == "cancel":
        txid = callback_txid or context.user_data.get("deposit_tx")
        tx = await db.get_transaction(txid) if txid else None
        if not tx:
            unpaid = await db.get_unpaid_deposits_for_user(q.from_user.id)
            tx = unpaid[0] if unpaid else None
            txid = tx.get("id") if tx else None
        if tx and int(tx.get("user_id", 0)) == q.from_user.id and tx.get("status") == "menunggu_bukti":
            # Batalkan semua QRIS belum dibayar milik user, termasuk record lama
            # yang mungkin tertinggal setelah chat atau sesi bot terhapus.
            unpaid = await db.get_unpaid_deposits_for_user(q.from_user.id)
            for old_tx in unpaid:
                if old_tx.get("qris_message_id"):
                    try:
                        await context.bot.delete_message(q.from_user.id, int(old_tx["qris_message_id"]))
                    except TelegramError:
                        pass
            deleted = await db.delete_all_user_unpaid_deposits(q.from_user.id)
            for key in ("deposit_tx", "deposit_state"):
                context.user_data.pop(key, None)
            if deleted:
                await q.message.reply_text("✦ Deposit berhasil dibatalkan. Kamu sekarang bisa langsung membuat deposit baru.")
            else:
                await q.message.reply_text("✦ QRIS lama sudah tidak aktif. Silakan buat deposit baru.")
        elif tx and int(tx.get("user_id", 0)) == q.from_user.id and tx.get("status") == "pending":
            await q.message.reply_text("✦ Bukti deposit sudah dikirim dan sedang menunggu pemeriksaan admin. Hubungi admin jika perlu pembatalan.")
        else:
            await q.message.reply_text("✦ Tidak ada deposit aktif yang perlu dibatalkan. Kamu bisa membuat deposit baru.")
        try:
            await q.edit_message_reply_markup(None)
        except TelegramError:
            pass
        return
    if val == "other":
        context.user_data["deposit_state"] = "amount"
        await q.message.reply_text("Kirim nominal deposit (1000–100000):")
        return
    await create_deposit(q, context, int(val))
async def create_deposit(q,context,amount):
    if amount<config.MIN_DEPOSIT or amount>config.MAX_DEPOSIT:
        await q.message.reply_text("Nominal deposit harus Rp1.000–Rp100.000."); return
    pending=await db.get_pending_deposits()
    if any(int(x["user_id"])==q.from_user.id for x in pending):
        await q.message.reply_text(
            "✦ Bukti deposit sebelumnya masih menunggu pemeriksaan admin. "
            "Deposit baru bisa dibuat setelah admin menyetujui atau menolak bukti tersebut. "
            "Hubungi @ryzzoffc jika transaksi itu sudah dibatalkan."
        )
        return
    # Jika user memulai deposit baru, QRIS lama yang belum dibayar dianggap ditinggalkan.
    # Hapus semuanya agar chat yang terhapus / sesi bot yang hilang tidak mengunci akun.
    unpaid = await db.get_unpaid_deposits_for_user(q.from_user.id)
    for old_tx in unpaid:
        if old_tx.get("qris_message_id"):
            try:
                await context.bot.delete_message(q.from_user.id, int(old_tx["qris_message_id"]))
            except TelegramError:
                pass
    if unpaid:
        await db.delete_all_user_unpaid_deposits(q.from_user.id)
        context.user_data.pop("deposit_tx", None)
        context.user_data.pop("deposit_state", None)
    # Bonus 10% untuk deposit minimal Rp20.000; jumlah transaksi adalah saldo total yang dikreditkan.
    bonus = int(amount * 0.10) if amount >= 20000 else 0
    saldo_masuk = amount + bonus
    deposit_code = f"{random.randint(0, 99999999):08d}"
    tx=await db.create_transaction(
        q.from_user.id, "deposit", saldo_masuk, "menunggu_bukti",
        keterangan=f"ID:{deposit_code}|NOMINAL:{amount}|BONUS:{bonus}"
    )
    try:
        if os.path.isfile(config.OWNER_QRIS_PHOTO):
            with open(config.OWNER_QRIS_PHOTO,"rb") as qris_file:
                qris_msg = await q.message.reply_photo(
                    qris_file,
                    caption=(
                        f"✦ 𝗗𝗘𝗣𝗢𝗦𝗜𝗧 𝗥𝗬𝗭𝗭𝗖𝗨𝗔𝗡 ✦\n"
                        "╭──────────────────────\n"
                        f"│ ID : {deposit_code}\n"
                        f"│ 💵 Nominal : {rupiah(amount)}\n"
                        + (f"│ 🎁 Bonus 10% : +{rupiah(bonus)}\n│ 💰 Saldo masuk : {rupiah(saldo_masuk)}\n" if bonus else "")
                        + "│ ⏳ Berlaku : 15 menit\n"
                        "╰──────────────────────\n\n"
                        "1. Scan QRIS dan selesaikan pembayaran.\n"
                        "2. Tekan tombol SUDAH BAYAR.\n"
                        "3. Kirim bukti transfer pada chat ini.\n\n"
                        "Jika tidak jadi, tekan BATALKAN."
                    ),
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("✅ SUDAH BAYAR", callback_data=f"dep:paid:{tx['id']}"),
                        InlineKeyboardButton("✖ BATALKAN", callback_data=f"dep:cancel:{tx['id']}")
                    ]])
                )
            await db.set_qris_message_id(tx["id"], qris_msg.message_id)
        else: await q.message.reply_text("QRIS belum dikonfigurasi. Hubungi admin.")
    except Exception: log.exception("QRIS send")
    context.user_data["deposit_tx"] = tx["id"]
    context.user_data["deposit_state"] = "awaiting_payment"

async def deposit_text_handler(update,context):
    if context.user_data.get("deposit_state")!="amount": return
    try: amount=int(update.message.text)
    except: await update.message.reply_text("Masukkan nominal berupa angka."); return
    if amount<config.MIN_DEPOSIT: await update.message.reply_text("Minimal deposit Rp 1.000"); return
    if amount>config.MAX_DEPOSIT: await update.message.reply_text("Maksimal Rp 100.000 per transaksi."); return
    class Q: pass
    q=Q(); q.from_user=update.effective_user; q.message=update.message
    await create_deposit(q,context,amount)

async def deposit_photo_handler(update, context):
    txid = context.user_data.get("deposit_tx")
    if not txid or not update.message.photo:
        return
    tx = await db.get_transaction(txid)
    if not tx or tx.get("status") not in ("menunggu_bukti", "pending"):
        context.user_data.pop("deposit_state", None)
        context.user_data.pop("deposit_tx", None)
        await update.message.reply_text("Sesi deposit tidak aktif. Silakan buat deposit baru.")
        return
    if context.user_data.get("deposit_state") != "photo":
        await update.message.reply_text("✦ Selesaikan pembayaran QRIS lalu tekan tombol SUDAH BAYAR sebelum mengirim bukti.")
        return
    if tx.get("status") == "menunggu_bukti":
        created = datetime.fromisoformat(tx["created_at"].replace("Z", "+00:00"))
        if datetime.now(timezone.utc) - created > timedelta(minutes=15):
            if tx.get("qris_message_id"):
                try:
                    await context.bot.delete_message(update.effective_user.id, int(tx["qris_message_id"]))
                except TelegramError:
                    pass
            await db.delete_transaction(txid)
            context.user_data.pop("deposit_state", None)
            context.user_data.pop("deposit_tx", None)
            await update.message.reply_text("Waktu deposit sudah habis. QRIS dan riwayat deposit yang belum dibayar telah dihapus. Silakan buat deposit baru.")
            return

    photo = tx.get("bukti_foto") if tx.get("status") == "pending" and tx.get("bukti_foto") else update.message.photo[-1].file_id
    if tx.get("status") == "menunggu_bukti":
        await db._run(lambda: db._db.table("transactions").update(
            {"bukti_foto": photo, "status": "pending"}
        ).eq("id", txid).execute())

    u = update.effective_user
    current_tx = await db.get_transaction(txid)
    if not current_tx:
        raise RuntimeError(f"Transaksi deposit {txid} tidak ditemukan.")
    saldo_masuk = int(current_tx.get("jumlah") or 0)
    metadata = current_tx.get("keterangan") or ""
    nominal_match = re.search(r"(?:^|\|)NOMINAL:(\d+)", metadata)
    bonus_match = re.search(r"(?:^|\|)BONUS:(\d+)", metadata)
    amount = int(nominal_match.group(1)) if nominal_match else saldo_masuk
    bonus = int(bonus_match.group(1)) if bonus_match else 0
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ APPROVE", callback_data=f"deposit:ok:{txid}"),
        InlineKeyboardButton("❌ TOLAK", callback_data=f"deposit:no:{txid}")
    ]])
    try:
        await send_proof_to_admin(
            context, photo,
            caption=(f"✦ 𝗗𝗘𝗣𝗢𝗦𝗜𝗧 𝗕𝗔𝗥𝗨 ✦\n"
                     f"User: @{u.username or '-'} (ID: {u.id})\n"
                     f"Nominal: {rupiah(amount)}\n"
                     + (f"Bonus 10%: +{rupiah(bonus)}\nTotal saldo masuk: {rupiah(saldo_masuk)}\n" if bonus else "")
                     + f"ID: {txid}"),
            reply_markup=kb
        )
    except Exception as e:
        log.exception("Gagal mengirim bukti deposit ke admin")
        await update.message.reply_text(
            "✦ Bukti deposit belum berhasil dikirim ke admin. Bukti tetap tersimpan; kirim ulang foto yang sama untuk mencoba lagi.\n"
            f"Detail: {str(e)[:160]}"
        )
        return

    context.user_data.pop("deposit_state", None)
    context.user_data.pop("deposit_tx", None)
    await update.message.reply_text(
        "✅ 𝗕𝗨𝗞𝗧𝗜 𝗧𝗥𝗔𝗡𝗦𝗙𝗘𝗥 𝗧𝗘𝗥𝗞𝗜𝗥𝗜𝗠\n"
        "Bukti deposit berhasil dikirim ke admin dan sedang menunggu konfirmasi. Saldo diperbarui setelah disetujui. ✦"
    )


async def withdraw_start(update, context):
    if not penarikan_dibuka():
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await update.effective_message.reply_text(pesan_jam_penarikan())
        return
    saldo = await db.get_saldo(update.effective_user.id)
    context.user_data["wd_state"] = "amount"
    amounts = [15000, 20000, 25000, 50000, 100000, 150000]
    available_amounts = [
        amount for amount in amounts
        if config.MIN_WITHDRAW <= amount <= config.MAX_WITHDRAW
    ]
    buttons = [
        [InlineKeyboardButton(rupiah(amount), callback_data=f"wd:{amount}")
         for amount in available_amounts[i:i + 2]]
        for i in range(0, len(available_amounts), 2)
    ]
    await update.effective_message.reply_text(
        f"𝗣𝗜𝗟𝗜𝗛 𝗡𝗢𝗠𝗜𝗡𝗔𝗟 𝗣𝗘𝗡𝗔𝗥𝗜𝗞𝗔𝗡\n"
        f"Saldo tersedia: {rupiah(saldo)}\n\n"
        "Pilih nominal yang ingin kamu tarik:",
        reply_markup=InlineKeyboardMarkup(buttons)
    )


async def wd_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    value = q.data.split(":", 1)[1]
    if value == "start":
        # Bersihkan halaman dompet; pesan-pesan proses penarikan berikutnya
        # sengaja tidak dimasukkan ke daftar pesan menu yang akan dihapus.
        await clear_menu_messages(context, q.message.chat_id)
        await withdraw_start(update, context)
        return
    if not penarikan_dibuka():
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await q.message.reply_text(pesan_jam_penarikan())
        return
    saldo = await db.get_saldo(q.from_user.id)
    if value == "other":
        context.user_data["wd_state"] = "amount_text"
        await q.message.reply_text("Kirim nominal penarikan:")
        return
    amount = min(saldo, config.MAX_WITHDRAW) if value == "all" else int(value)
    await wd_amount(q.message, context, q.from_user.id, amount)


async def wd_amount(message, context, uid, amount):
    if not penarikan_dibuka():
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await message.reply_text(pesan_jam_penarikan())
        return
    saldo = await db.get_saldo(uid)
    if amount < config.MIN_WITHDRAW:
        await message.reply_text(f"Minimal penarikan {rupiah(config.MIN_WITHDRAW)}. Saldo kamu {rupiah(saldo)}.")
        return
    if amount > config.MAX_WITHDRAW:
        await message.reply_text(f"Maksimal penarikan {rupiah(config.MAX_WITHDRAW)} per transaksi.")
        return
    if amount > saldo:
        await message.reply_text("Saldo tidak cukup.")
        return
    context.user_data["wd_amount"] = amount
    context.user_data["wd_state"] = "method"
    await message.reply_text(
        f"𝗡𝗢𝗠𝗜𝗡𝗔𝗟 𝗣𝗘𝗡𝗔𝗥𝗜𝗞𝗔𝗡: {rupiah(amount)}\nPilih rekening tujuan:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("DANA", callback_data="wdmethod:DANA"), InlineKeyboardButton("GoPay", callback_data="wdmethod:GoPay")],
            [InlineKeyboardButton("OVO", callback_data="wdmethod:OVO"), InlineKeyboardButton("SeaBank", callback_data="wdmethod:SeaBank")]
        ])
    )


async def wd_method_cb(update, context):
    q = update.callback_query
    await q.answer()
    if not await callback_access(q, context):
        return
    if not penarikan_dibuka():
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await q.message.reply_text(pesan_jam_penarikan())
        return
    method = q.data.split(":", 1)[1]
    if method not in ("DANA", "GoPay", "OVO", "SeaBank") or not context.user_data.get("wd_amount"):
        await q.message.reply_text("Sesi penarikan berakhir. Silakan ulangi dari Dompet.")
        return
    context.user_data["wd_method"] = method
    context.user_data["wd_state"] = "number"
    hint = "nomor rekening SeaBank" if method == "SeaBank" else "nomor HP (contoh 081234567890)"
    await q.message.reply_text(f"Kirim {hint} tujuan {method}:")


async def wd_text_handler(update, context):
    # Input teks hanya dipakai untuk nomor tujuan setelah nominal dipilih dari tombol.
    if context.user_data.get("wd_state") != "number":
        return
    if not penarikan_dibuka():
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await update.message.reply_text(pesan_jam_penarikan())
        return
    value = (update.message.text or "").strip()
    method = context.user_data.get("wd_method")
    number = re.sub(r"\s+", "", value)
    valid = bool(re.fullmatch(r"\d{10,16}", number)) if method == "SeaBank" else bool(re.fullmatch(r"08\d{8,11}", number))
    if not valid:
        await update.message.reply_text("✦ Nomor rekening tidak valid. Periksa kembali nomor tujuan.")
        return
    context.user_data["wd_number"] = number
    context.user_data["wd_state"] = "confirm"
    await update.message.reply_text(
        f"✦ Konfirmasi penarikan\nNominal: {rupiah(context.user_data['wd_amount'])}\nMetode: {method}\nTujuan: {number}",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("YA, TARIK", callback_data="wd:confirm"), InlineKeyboardButton("BATAL", callback_data="wd:cancel")]])
    )

async def wd_confirm_cb(update, context):
    q = update.callback_query
    await q.answer()
    if q.data == "wd:cancel":
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await q.message.reply_text("Penarikan dibatalkan.")
        return
    if not penarikan_dibuka():
        for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
            context.user_data.pop(key, None)
        await q.message.reply_text(pesan_jam_penarikan())
        return
    amount = context.user_data.get("wd_amount")
    number = context.user_data.get("wd_number")
    method = context.user_data.get("wd_method")
    if not amount or not number or not method:
        await q.message.reply_text("Sesi penarikan berakhir. Ulangi dari menu Dompet.")
        return
    try:
        tx = await db.create_withdraw(q.from_user.id, amount, number, method)
        saldo = await db.get_saldo(q.from_user.id)
        await q.message.reply_text(f"Pengajuan penarikan {rupiah(amount)} ke {method} {number} berhasil dikirim. Saldo sekarang {rupiah(saldo)}.")
        await context.bot.send_message(
            config.FIXED_TASK_ADMIN_ID,
            f"PENARIKAN BARU\nUser: @{q.from_user.username or '-'} (ID: {q.from_user.id})\nNominal: {rupiah(amount)}\nMetode: {method}\nTujuan: {number}\nID: {tx}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ SETUJUI / SUDAH TF", callback_data=f"withdraw:ok:{tx}"), InlineKeyboardButton("TOLAK", callback_data=f"withdraw:no:{tx}")]])
        )
    except Exception as e:
        await q.message.reply_text(f"Pengajuan gagal: {str(e)[:160]}")
    for key in ("wd_state", "wd_amount", "wd_number", "wd_method"):
        context.user_data.pop(key, None)


async def review_cb(update,context):
    q=update.callback_query; await q.answer()
    parts=q.data.split(":"); action,sid=parts[1],parts[2]
    sub=await db.get_submission(sid)
    if not sub: await q.message.reply_text("Submission tidak ditemukan."); return
    task=await db.get_task(sub["task_id"])
    if not (is_admin(q.from_user.id) or q.from_user.id == int(task["owner_id"])):
        await q.answer("Khusus pemilik tugas/admin.",show_alert=True); return
    if action=="reject":
        context.user_data["reject_submission"]=sid
        await q.message.reply_text("Kirim alasan penolakan sebagai pesan berikutnya.")
        return
    try:
        await db.update_submission_status(sid,"approved")
        await context.bot.send_message(sub["user_id"],"✅ Bukti tugas kamu disetujui! Saldo sudah ditambahkan.")
        await q.edit_message_reply_markup(None)
    except Exception as e: await q.message.reply_text(f"Gagal approve: {str(e)[:150]}")

async def reject_reason_handler(update,context):
    sid=context.user_data.pop("reject_submission",None)
    if not sid: return
    reason=update.message.text[:500]
    sub=await db.get_submission(sid)
    await db.update_submission_status(sid,"rejected",reason)
    await context.bot.send_message(sub["user_id"],f"❌ Bukti ditolak. Alasan: {reason}. Kamu dapat mengirim ulang sesuai instruksi tugas jika masih diizinkan.")
    await update.message.reply_text("Submission ditolak.")

async def subs_cb(update,context):
    q=update.callback_query; await q.answer()
    tid=q.data.split(":",1)[1]; t=await db.get_task(tid)
    if not t or (q.from_user.id!=int(t["owner_id"]) and not is_admin(q.from_user.id)): return
    subs=await db.get_task_submissions(tid)
    if not subs: await q.message.reply_text("Belum ada submission pending."); return
    for s in subs:
        await q.message.reply_text(f"Submission {s['id']}\nWorker: {s['user_id']}\n{ s.get('bukti_text') or ''}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ APPROVE",callback_data=f"review:approve:{s['id']}"),InlineKeyboardButton("❌ REJECT",callback_data=f"review:reject:{s['id']}")]]))

async def transaction_cb(update,context):
    q=update.callback_query
    if not is_admin(q.from_user.id):
        await q.answer("Khusus admin.",show_alert=True)
        return
    await q.answer()
    kind,action,txid=q.data.split(":")
    tx=await db.get_transaction(txid)
    if not tx: await q.message.reply_text("Transaksi tidak ditemukan."); return
    uid=int(tx["user_id"]); amount=int(tx["jumlah"])
    try:
        if kind=="deposit":
            metadata = tx.get("keterangan") or ""
            nominal_match = re.search(r"(?:^|\|)NOMINAL:(\d+)", metadata)
            bonus_match = re.search(r"(?:^|\|)BONUS:(\d+)", metadata)
            saldo_masuk = amount
            nominal = int(nominal_match.group(1)) if nominal_match else amount
            bonus = int(bonus_match.group(1)) if bonus_match else 0
            if action=="ok":
                await db.approve_deposit(txid)
                await context.bot.send_message(
                    uid,
                    f"✅ Deposit berhasil! Nominal: {rupiah(nominal)}"
                    + (f" | Bonus 10%: +{rupiah(bonus)}" if bonus else "")
                    + f"\nTotal saldo masuk: {rupiah(saldo_masuk)}.\nSaldo kamu sekarang {rupiah(await db.get_saldo(uid))}."
                )
                await context.bot.send_message(config.PROMO_CHANNEL_ID, notif_transaksi(
                    "DEPOSIT SUCCESS", txid, f"ID {uid}", nominal, "QRIS",
                    "✅ BERHASIL DISETUJUI",
                    f"📢 Total saldo masuk: {rupiah(saldo_masuk)}" + (f" (termasuk bonus {rupiah(bonus)})" if bonus else "")),
                    parse_mode="HTML")
            else:
                await db.reject_deposit(txid); await context.bot.send_message(uid,"❌ Bukti deposit ditolak. Pastikan foto jelas dan nominal sesuai.")
        elif kind=="withdraw":
            if action=="ok":
                lama_acc = hitung_lama_acc(tx.get("created_at"))
                await db.approve_withdraw(txid); await context.bot.send_message(uid, f"Penarikan {rupiah(amount)} ke {tx.get('metode_penarikan') or 'rekening'} {tx['nomor_dana']} berhasil! Terima kasih sudah menggunakan RyzzCuan Bot.")
                await context.bot.send_message(config.PROMO_CHANNEL_ID, notif_transaksi(
                    "WITHDRAWAL SUCCESS", txid, f"ID {uid}", amount,
                    tx.get("metode_penarikan") or "Transfer", "✅ BERHASIL DIKIRIM",
                    f"⏱️ Waktu ACC admin: {lama_acc} sejak pengajuan penarikan."),
                    parse_mode="HTML")
            else:
                await db.reject_withdraw(txid,"Ditolak oleh admin")
                await context.bot.send_message(uid,f"❌ Penarikan {rupiah(amount)} ditolak. Saldo {rupiah(amount)} sudah dikembalikan.")
        await q.edit_message_reply_markup(None)
        await q.message.reply_text("✅ Sudah diproses.")
    except Exception as e:
        log.exception("transaction review")
        await q.message.reply_text(f"Gagal memproses: {str(e)[:160]}")

async def admin_cmd(update,context):
    if not is_admin(update.effective_user.id): return
    s=await db.admin_stats()
    await update.message.reply_text(f"{decor('ADMIN PANEL')}\nUser: {s['users']}\nTugas aktif: {s['tasks']}\nDeposit pending: {s['deposits']}\nWithdraw pending: {s['withdraws']}\nProfit fee: {rupiah(s['profit'])}")

async def buatkode_cmd(update, context):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 4:
        await update.message.reply_text("/buatkode KODE NOMINAL MAX_PAKAI EXPIRED_ISO\nContoh: /buatkode MINGGUAN50 5000 100 2027-12-31T23:59:00+07:00")
        return
    try:
        await db.create_reward_code(context.args[0], int(context.args[1]), int(context.args[2]), context.args[3], update.effective_user.id)
        await update.message.reply_text("Kode penukaran mingguan berhasil dibuat.")
    except Exception as e:
        await update.message.reply_text(f"Gagal membuat kode: {str(e)[:160]}")


async def tugastetap_cmd(update, context):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 1 or context.args[0].lower() not in ("on", "off"):
        enabled = await db.get_fixed_tasks_enabled()
        status = "AKTIF" if enabled else "NONAKTIF"
        await update.message.reply_text(
            f"Tugas promosi saat ini: {status}\nGunakan /tugastetap on atau /tugastetap off."
        )
        return
    enabled = context.args[0].lower() == "on"
    await db.set_fixed_tasks_enabled(enabled)
    await update.message.reply_text(
        "✅ Tugas promosi berhasil diaktifkan." if enabled
        else "⏸️ Tugas promosi dijeda. Pengguna tidak akan menerima tugas baru dari daftar ini."
    )


async def voucher_start(update, context):
    if not await ensure_access(update, context):
        return
    await update.message.reply_text(
        f"{decor('🎟️ KODE REDEEM')}\n\n"
        "✦ Kode redeem belum tersedia.\n"
        "✦ Coba lagi nanti.\n\n"
        "Terima kasih sudah menunggu informasi dari RyzzCuan."
    )


async def voucher_handler(update, context):
    if not context.user_data.pop("redeem_wait", False):
        return
    try:
        amount = await db.claim_reward_code(update.effective_user.id, update.message.text.strip())
        await update.message.reply_text(f"Kode berhasil ditukarkan! Bonus {rupiah(amount)} sudah masuk ke saldo kamu.")
    except Exception as e:
        await update.message.reply_text(f"Kode tidak dapat digunakan: {str(e)[:150]}")


async def expired_deposit_cleanup(context):
    """Batalkan deposit QRIS yang belum dibayar dalam 15 menit."""
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        expired = await db.get_expired_unpaid_deposits(cutoff)
        for tx in expired:
            uid = int(tx["user_id"])
            if tx.get("qris_message_id"):
                try:
                    await context.bot.delete_message(uid, int(tx["qris_message_id"]))
                except TelegramError:
                    pass
            await db.delete_transaction(tx["id"])
            try:
                await context.bot.send_message(uid, "⏰ Deposit otomatis dibatalkan karena tidak dibayar dalam 15 menit. QRIS dan catatan deposit yang belum dibayar telah dihapus. Silakan buat deposit baru.")
            except TelegramError:
                pass
    except Exception:
        log.exception("expired deposit cleanup")


async def promo_fixed_task(context):
    """Promosikan salah satu tugas setiap 30 menit ke channel info."""
    try:
        if not await db.get_fixed_tasks_enabled():
            return
        task = random.choice(FIXED_TASKS)
        message = (
            "✦ TUGAS TERSEDIA\n"
            "Kerjakan tugas berikut dan dapatkan saldo setelah bukti disetujui.\n\n"
            f"📌 {task['title']}\n"
            "💰 Reward: Rp100–Rp300 per bukti yang disetujui\n"
            "✦ Slot: UNLIMITED\n"
            f"🔗 Link tugas: {task['link']}\n\n"
            "📸 Kerjakan, screenshot bukti, lalu kirim melalui bot.\n"
            "Saldo masuk setelah admin menyetujui bukti.\n"
            "👇 Tekan tombol di bawah untuk mulai!"
        )
        await context.bot.send_message(
            config.PROMO_CHANNEL_ID, message,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("⚡ KERJAKAN TUGAS SEKARANG", url=f"https://t.me/{config.BOT_USERNAME}?start=promo")
            ]])
        )
    except Exception:
        log.exception("fixed task channel promo")


async def daily_referral_reward(context):
    """Berikan bonus Rp5.000 untuk peringkat 1-3 pada hari sebelumnya."""
    try:
        yesterday = (datetime.now(ZoneInfo(config.TIMEZONE)).date() - timedelta(days=1)).isoformat()
        awarded = await db.award_daily_referral_leaderboard(yesterday)
        log.info("Daily referral leaderboard %s: %s users rewarded", yesterday, awarded)
    except Exception:
        log.exception("daily referral leaderboard reward")

async def daily_join_check(context):
    try:
        users=await db._run(lambda: db._db.table("users").select("id,username,is_verified_join").eq("is_verified_join",True).execute().data or [])
        for u in users:
            ok,_=await cek_join(context,u["id"])
            if not ok:
                await db.update_join_status(u["id"],False)
                await db.revoke_referral_commission(u["id"])
                await context.bot.send_message(u["id"],"⚠️ Kamu keluar dari grup/channel. Akun dikunci sampai bergabung kembali.",reply_markup=join_markup())
    except Exception: log.exception("daily join check")

async def private_callback_guard(update, context):
    q = update.callback_query
    if q and q.message and q.message.chat.type != "private":
        await q.answer("Silakan gunakan tombol bot melalui chat pribadi.", show_alert=True)
        raise ApplicationHandlerStop


async def error_handler(update,context):
    log.exception("Unhandled bot error",exc_info=context.error)

def main():
    app=Application.builder().token(config.BOT_TOKEN).build()
    app.add_handler(CommandHandler("start",start, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("admin",admin_cmd, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("buatkode",buatkode_cmd, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("tugastetap",tugastetap_cmd, filters=filters.ChatType.PRIVATE))
    app.add_handler(CallbackQueryHandler(private_callback_guard), group=-1)
    app.add_handler(CallbackQueryHandler(check_join_cb,pattern="^check_join$"))
    app.add_handler(CallbackQueryHandler(dice_game_cb,pattern="^dice:(big|small|stats|top)$"))
    app.add_handler(CallbackQueryHandler(take_task,pattern="^take:"))
    app.add_handler(CallbackQueryHandler(my_tasks_cb,pattern="^my_tasks$"))
    app.add_handler(CallbackQueryHandler(fixed_task_take_cb,pattern="^fixedtake:"))
    app.add_handler(CallbackQueryHandler(worktask_cb,pattern="^worktask:(done|cancel)$"))
    app.add_handler(CallbackQueryHandler(fixed_task_review_cb,pattern="^fixedreview:"))
    app.add_handler(CallbackQueryHandler(platform_cb,pattern="^plat:"))
    app.add_handler(CallbackQueryHandler(type_cb,pattern="^type:"))
    app.add_handler(CallbackQueryHandler(task_confirm_cb,pattern="^task:"))
    app.add_handler(CallbackQueryHandler(deposit_cb,pattern="^dep:"))
    app.add_handler(CallbackQueryHandler(wd_cb,pattern="^wd:(start|[0-9]+|all|other)$"))
    app.add_handler(CallbackQueryHandler(wd_method_cb,pattern="^wdmethod:(DANA|GoPay|OVO|SeaBank)$"))
    app.add_handler(CallbackQueryHandler(wd_confirm_cb,pattern="^wd:(confirm|cancel)$"))
    app.add_handler(CallbackQueryHandler(review_cb,pattern="^review:"))
    app.add_handler(CallbackQueryHandler(subs_cb,pattern="^subs:"))
    app.add_handler(CallbackQueryHandler(transaction_cb,pattern="^(deposit|withdraw):"))
    app.add_handler(CommandHandler("kode",voucher_start, filters=filters.ChatType.PRIVATE))
    # Separate handler groups let a handler decline an unrelated message without
    # preventing the next workflow/menu handler from seeing the same update.
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.PHOTO & ~filters.COMMAND,deposit_photo_handler), group=1)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.PHOTO & ~filters.COMMAND,proof_handler), group=2)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND & ~filters.Regex(r"^(⚡ AMBIL TUGAS|💎 BUAT TUGAS|🎟️ KODE PENUKARAN|💰 DOMPET|💳 DEPOSIT|🌟 REFERRAL|📥 RIWAYAT DEPOSIT|📤 RIWAYAT PENARIKAN|ℹ️ TENTANG|🏆 LEADERBOARD|🎲 MINI GAME)$"),deposit_text_handler), group=1)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND & ~filters.Regex(r"^(⚡ AMBIL TUGAS|💎 BUAT TUGAS|🎟️ KODE PENUKARAN|💰 DOMPET|💳 DEPOSIT|🌟 REFERRAL|📥 RIWAYAT DEPOSIT|📤 RIWAYAT PENARIKAN|ℹ️ TENTANG|🏆 LEADERBOARD|🎲 MINI GAME)$"),wd_text_handler), group=2)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND & ~filters.Regex(r"^(⚡ AMBIL TUGAS|💎 BUAT TUGAS|🎟️ KODE PENUKARAN|💰 DOMPET|💳 DEPOSIT|🌟 REFERRAL|📥 RIWAYAT DEPOSIT|📤 RIWAYAT PENARIKAN|ℹ️ TENTANG|🏆 LEADERBOARD|🎲 MINI GAME)$"),task_text_handler), group=3)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND & ~filters.Regex(r"^(⚡ AMBIL TUGAS|💎 BUAT TUGAS|🎟️ KODE PENUKARAN|💰 DOMPET|💳 DEPOSIT|🌟 REFERRAL|📥 RIWAYAT DEPOSIT|📤 RIWAYAT PENARIKAN|ℹ️ TENTANG|🏆 LEADERBOARD|🎲 MINI GAME)$"),voucher_handler), group=4)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND & ~filters.Regex(r"^(⚡ AMBIL TUGAS|💎 BUAT TUGAS|🎟️ KODE PENUKARAN|💰 DOMPET|💳 DEPOSIT|🌟 REFERRAL|📥 RIWAYAT DEPOSIT|📤 RIWAYAT PENARIKAN|ℹ️ TENTANG|🏆 LEADERBOARD|🎲 MINI GAME)$"),reject_reason_handler), group=5)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Regex(r"^(🎟️ KODE PENUKARAN|📥 RIWAYAT DEPOSIT|📤 RIWAYAT PENARIKAN)$"), history_redeem_router), group=0)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.Regex(r"^(⚡ AMBIL TUGAS|💎 BUAT TUGAS|💰 DOMPET|💳 DEPOSIT|🌟 REFERRAL|ℹ️ TENTANG|🏆 LEADERBOARD|🎲 MINI GAME)$"), menu_router), group=6)
    app.job_queue.run_repeating(daily_join_check,interval=86400,first=60)
    app.job_queue.run_repeating(expired_deposit_cleanup,interval=60,first=60)
    app.job_queue.run_repeating(promo_fixed_task,interval=1800,first=20)
    app.job_queue.run_daily(daily_referral_reward,time=dt_time(hour=0,minute=5,tzinfo=ZoneInfo(config.TIMEZONE)))
    app.add_error_handler(error_handler)
    log.info("RyzzCuan Bot starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__=="__main__": main()

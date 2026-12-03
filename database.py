import asyncio
import logging
from datetime import datetime, timezone
from supabase import create_client
from config import SUPABASE_URL, SUPABASE_KEY

_db = create_client(SUPABASE_URL, SUPABASE_KEY)

def _run(fn):
    return asyncio.to_thread(fn)

async def rows(table, **filters):
    def call():
        q = _db.table(table).select("*")
        for k, v in filters.items():
            q = q.eq(k, v)
        return q.execute().data or []
    return await _run(call)

async def get_user(user_id):
    data = await rows("users", id=int(user_id))
    return data[0] if data else None

async def create_user(user_id, username=None, first_name=None, referral_by=None):
    def call():
        uid = int(user_id)
        referrer_id = int(referral_by) if referral_by and int(referral_by) != uid else None
        existing = _db.table("users").select("*").eq("id", uid).limit(1).execute().data
        if existing:
            current = existing[0]
            updates = {}
            if username is not None and current.get("username") != username:
                updates["username"] = username
            if first_name is not None and current.get("first_name") != first_name:
                updates["first_name"] = first_name
            # Referral hanya boleh dipasang sekali dan tidak menimpa pengundang lama.
            if referrer_id and not current.get("referral_by"):
                valid_referrer = (_db.table("users").select("id")
                                  .eq("id", referrer_id).limit(1).execute().data or [])
                if valid_referrer:
                    updates["referral_by"] = referrer_id
            if updates:
                changed = (_db.table("users").update(updates)
                           .eq("id", uid).execute().data or [])
                return changed[0] if changed else {**current, **updates}
            return current
        payload = {"id": uid, "username": username, "first_name": first_name,
                   "referral_by": referrer_id}
        return _db.table("users").insert(payload).execute().data[0]
    return await _run(call)

async def get_saldo(user_id):
    u = await get_user(user_id)
    return int((u or {}).get("saldo", 0))

async def add_saldo(user_id, amount, earning=False):
    def call():
        return _db.rpc("wallet_add", {"p_user_id": int(user_id), "p_amount": int(amount),
                                      "p_earning": bool(earning)}).execute().data
    return await _run(call)

async def kurang_saldo(user_id, amount):
    def call():
        return _db.rpc("wallet_subtract", {"p_user_id": int(user_id), "p_amount": int(amount)}).execute().data
    return await _run(call)

async def update_join_status(user_id, verified):
    def call():
        return _db.table("users").update({"is_verified_join": bool(verified)}).eq("id", int(user_id)).execute().data
    return await _run(call)

async def cek_join_status(user_id):
    u = await get_user(user_id)
    return bool((u or {}).get("is_verified_join", False))

async def create_task(data):
    return await _run(lambda: _db.table("tasks").insert(data).execute().data[0])

async def get_active_tasks():
    def call():
        return _db.table("tasks").select("*").eq("status", "active").gt("sisa_kuota", 0).order("created_at", desc=True).execute().data or []
    return await _run(call)

async def get_task(task_id):
    data = await rows("tasks", id=task_id)
    return data[0] if data else None

async def create_submission(task_id, user_id, photo_id, proof_text):
    def call():
        return _db.rpc("submit_task", {"p_task_id": str(task_id), "p_user_id": int(user_id),
                                      "p_photo": photo_id, "p_text": proof_text}).execute().data
    return await _run(call)

async def get_submission(submission_id):
    data = await rows("submissions", id=submission_id)
    return data[0] if data else None

async def update_submission_status(submission_id, status, reason=None):
    return await _run(lambda: _db.rpc("review_submission", {
        "p_submission_id": str(submission_id), "p_status": status, "p_reason": reason
    }).execute().data)

async def create_transaction(user_id, jenis, jumlah, status="pending", keterangan=None, nomor_dana=None, bukti_foto=None):
    payload = {"user_id": int(user_id), "jenis": jenis, "jumlah": int(jumlah), "status": status,
               "keterangan": keterangan, "nomor_dana": nomor_dana, "bukti_foto": bukti_foto}
    return await _run(lambda: _db.table("transactions").insert(payload).execute().data[0])

async def get_transaction(tx_id):
    data = await rows("transactions", id=tx_id)
    return data[0] if data else None

async def get_pending_deposits():
    # Hanya bukti yang sudah dikirim dan menunggu keputusan admin yang memblokir deposit baru.
    def call():
        return _db.table("transactions").select("*").eq("jenis", "deposit").eq("status", "pending").execute().data or []
    return await _run(call)


async def get_unpaid_deposits_for_user(user_id):
    # QRIS yang belum dibayar aman dibersihkan saat pengguna memulai deposit baru.
    def call():
        return (_db.table("transactions").select("*")
                .eq("user_id", int(user_id)).eq("jenis", "deposit")
                .eq("status", "menunggu_bukti").execute().data or [])
    return await _run(call)

async def update_transaction_status(tx_id, status):
    return await _run(lambda: _db.rpc("set_transaction_status", {"p_tx_id": str(tx_id), "p_status": status}).execute().data)

async def get_referral(user_id):
    data = await rows("referrals", referred_id=int(user_id))
    return data[0] if data else None

async def create_referral(referrer_id, referred_id, komisi=800, status="pending"):
    return await _run(lambda: _db.table("referrals").insert({
        "referrer_id": int(referrer_id), "referred_id": int(referred_id),
        "komisi": int(komisi), "status": status
    }).execute().data[0])

async def ensure_referral_record(referred_id, komisi):
    """Buat/backfill catatan referral dari users.referral_by, tanpa mengganti pengundang."""
    def call():
        referred_rows = (_db.table("users").select("id,referral_by")
                         .eq("id", int(referred_id)).limit(1).execute().data or [])
        if not referred_rows:
            return None
        referrer_id = referred_rows[0].get("referral_by")
        if not referrer_id or int(referrer_id) == int(referred_id):
            return None
        referrer_rows = (_db.table("users").select("id")
                         .eq("id", int(referrer_id)).limit(1).execute().data or [])
        if not referrer_rows:
            return None
        existing = (_db.table("referrals").select("*")
                    .eq("referred_id", int(referred_id)).limit(1).execute().data or [])
        if existing:
            return existing[0]
        try:
            return (_db.table("referrals").insert({
                "referrer_id": int(referrer_id),
                "referred_id": int(referred_id),
                "komisi": int(komisi),
                "status": "pending"
            }).execute().data or [None])[0]
        except Exception:
            # Aman terhadap dua update /start yang datang hampir bersamaan.
            existing = (_db.table("referrals").select("*")
                        .eq("referred_id", int(referred_id)).limit(1).execute().data or [])
            if existing:
                return existing[0]
            raise
    return await _run(call)

async def create_withdraw(user_id, amount, nomor_dana, method="DANA"):
    return await _run(lambda: _db.rpc("create_withdraw_v2", {
        "p_user_id": int(user_id), "p_amount": int(amount),
        "p_nomor": nomor_dana, "p_method": method
    }).execute().data)

async def get_pending_withdraws():
    def call():
        return _db.table("transactions").select("*").eq("jenis", "withdraw").eq("status", "pending").execute().data or []
    return await _run(call)

async def approve_withdraw(tx_id):
    return await _run(lambda: _db.rpc("approve_withdraw", {"p_tx_id": str(tx_id)}).execute().data)

async def reject_withdraw(tx_id, reason):
    return await _run(lambda: _db.rpc("reject_withdraw", {"p_tx_id": str(tx_id), "p_reason": reason}).execute().data)

async def get_user_tasks(user_id):
    return await rows("tasks", owner_id=int(user_id))

async def get_task_submissions(task_id):
    def call():
        return _db.table("submissions").select("*").eq("task_id", str(task_id)).eq("status", "pending").order("created_at").execute().data or []
    return await _run(call)

async def get_user_transactions(user_id, limit=15):
    def call():
        return _db.table("transactions").select("*").eq("user_id", int(user_id)).order("created_at", desc=True).limit(limit).execute().data or []
    return await _run(call)

async def get_voucher(code):
    data = await rows("vouchers", kode=code.upper())
    return data[0] if data else None

async def claim_voucher(user_id, code):
    return await _run(lambda: _db.rpc("claim_voucher", {"p_user_id": int(user_id), "p_code": code.upper()}).execute().data)

async def create_reward_code(code, nominal, max_pakai, expired_at, admin_id):
    payload = {
        "kode": code.upper(), "nominal": int(nominal),
        "max_pakai": int(max_pakai), "expired_at": expired_at,
        "dibuat_oleh": int(admin_id)
    }
    return await _run(lambda: _db.table("reward_codes").insert(payload).execute().data[0])


async def claim_reward_code(user_id, code):
    return await _run(lambda: _db.rpc("claim_reward_code", {
        "p_user_id": int(user_id), "p_code": code.upper()
    }).execute().data)


async def get_user_vouchers(user_id):
    return await rows("user_vouchers", user_id=int(user_id), status="aktif")

async def create_voucher(code, nominal, max_pakai, expired_at, admin_id):
    return await _run(lambda: _db.table("vouchers").insert({
        "kode": code.upper(), "nominal_diskon": int(nominal), "tipe": "potongan",
        "max_pakai": int(max_pakai), "expired_at": expired_at, "dibuat_oleh": int(admin_id)
    }).execute().data[0])

async def referral_stats(user_id):
    def call():
        all_rows = _db.table("referrals").select("*").eq("referrer_id", int(user_id)).execute().data or []
        return {"total": len(all_rows), "valid": sum(r["status"] == "paid" for r in all_rows),
                "pending": sum(r["status"] == "pending" for r in all_rows),
                "komisi": sum(int(r.get("komisi", 0)) for r in all_rows if r["status"] == "paid")}
    return await _run(call)

async def admin_stats():
    def call():
        users = _db.table("users").select("id", count="exact").execute()
        tasks = _db.table("tasks").select("id", count="exact").eq("status", "active").execute()
        deps = _db.table("transactions").select("id", count="exact").eq("jenis", "deposit").eq("status", "pending").execute()
        wds = _db.table("transactions").select("id", count="exact").eq("jenis", "withdraw").eq("status", "pending").execute()
        tx = _db.table("transactions").select("jumlah").eq("jenis", "fee").execute().data or []
        return {"users": users.count or 0, "tasks": tasks.count or 0, "deposits": deps.count or 0,
                "withdraws": wds.count or 0, "profit": sum(int(x["jumlah"]) for x in tx)}
    return await _run(call)

async def approve_deposit(tx_id):
    return await _run(lambda: _db.rpc("approve_deposit", {"p_tx_id": str(tx_id)}).execute().data)

async def reject_deposit(tx_id, reason="Bukti tidak sesuai"):
    return await _run(lambda: _db.rpc("reject_deposit", {"p_tx_id": str(tx_id), "p_reason": reason}).execute().data)

async def set_pending_referral_commission(user_id, amount):
    """Atur nominal komisi sebelum RPC membayar referral yang memenuhi syarat."""
    return await _run(lambda: _db.table("referrals").update({
        "komisi": int(amount)
    }).eq("referred_id", int(user_id)).eq("status", "pending").execute().data)


async def complete_referral_if_eligible(user_id):
    return await _run(lambda: _db.rpc("pay_referral_if_eligible", {"p_user_id": int(user_id)}).execute().data)

async def set_task_status(task_id, status):
    return await _run(lambda: _db.table("tasks").update({"status": status}).eq("id", str(task_id)).execute().data)


# Tugas tetap RyzzCuan
async def revoke_referral_commission(user_id):
    """Cabut komisi referral jika pengguna yang diundang tidak lagi memenuhi syarat join."""
    def call():
        return _db.rpc("revoke_referral_commission", {
            "p_user_id": int(user_id)
        }).execute().data
    try:
        return await _run(call)
    except Exception:
        logging.exception("gagal mencabut komisi referral untuk user %s", user_id)
        return 0


async def get_fixed_task_history(user_id):
    def call():
        return _db.table("fixed_task_submissions").select("task_key,status").eq("user_id", int(user_id)).execute().data or []
    return await _run(call)


async def get_fixed_tasks_enabled():
    def call():
        rows_ = (_db.table("bot_settings").select("value")
                 .eq("key", "fixed_tasks_enabled").limit(1).execute().data or [])
        return rows_[0]["value"].lower() == "true" if rows_ else True
    return await _run(call)


async def set_fixed_tasks_enabled(enabled):
    value = "true" if enabled else "false"
    return await _run(lambda: _db.table("bot_settings").upsert({
        "key": "fixed_tasks_enabled", "value": value
    }, on_conflict="key").execute().data)


async def submit_fixed_task(task_key, user_id, reward, photo_id, proof_text):
    def call():
        return _db.rpc("submit_fixed_task", {
            "p_task_key": str(task_key), "p_user_id": int(user_id),
            "p_reward": int(reward), "p_photo": str(photo_id),
            "p_text": str(proof_text or "")
        }).execute().data
    return await _run(call)


async def get_fixed_task_submission(submission_id):
    data = await rows("fixed_task_submissions", id=str(submission_id))
    return data[0] if data else None


async def review_fixed_task_submission(submission_id, status, reviewer_id, reason=None):
    def call():
        return _db.rpc("review_fixed_task_submission", {
            "p_submission_id": str(submission_id), "p_status": str(status),
            "p_reviewer_id": int(reviewer_id), "p_reason": reason
        }).execute().data
    return await _run(call)


# Deposit QRIS kedaluwarsa dan penghapusan riwayat yang belum dibayar
async def set_qris_message_id(tx_id, message_id):
    return await _run(lambda: _db.table("transactions").update({
        "qris_message_id": int(message_id)
    }).eq("id", str(tx_id)).execute().data)


async def get_expired_unpaid_deposits(cutoff_iso):
    def call():
        return (_db.table("transactions").select("*")
                .eq("jenis", "deposit").eq("status", "menunggu_bukti")
                .lt("created_at", cutoff_iso).execute().data or [])
    return await _run(call)


async def delete_transaction(tx_id):
    return await _run(lambda: _db.table("transactions").delete().eq("id", str(tx_id)).execute().data)

async def delete_user_unpaid_deposit(tx_id, user_id):
    def call():
        return (_db.table("transactions").delete()
                .eq("id", str(tx_id)).eq("user_id", int(user_id))
                .eq("jenis", "deposit").eq("status", "menunggu_bukti")
                .execute().data or [])
    return await _run(call)


async def delete_all_user_unpaid_deposits(user_id):
    """Hapus seluruh QRIS belum dibayar milik user saat user memulai ulang deposit."""
    def call():
        return (_db.table("transactions").delete()
                .eq("user_id", int(user_id)).eq("jenis", "deposit")
                .eq("status", "menunggu_bukti").execute().data or [])
    return await _run(call)


async def cancel_deposit(tx_id, user_id):
    # Tandai dibatalkan agar sesi yang hilang setelah restart tidak mengunci deposit baru.
    def call():
        return (_db.table("transactions").update({"status": "dibatalkan"})
                .eq("id", str(tx_id)).eq("user_id", int(user_id))
                .eq("jenis", "deposit").eq("status", "menunggu_bukti")
                .execute().data)
    return await _run(call)



async def get_user_deposit_history(user_id, limit=20):
    def call():
        return (_db.table("transactions").select("id,jumlah,status,created_at,keterangan")
                .eq("user_id", int(user_id)).eq("jenis", "deposit")
                .order("created_at", desc=True).limit(limit).execute().data or [])
    return await _run(call)

async def get_user_withdraw_history(user_id, limit=20):
    def call():
        return (_db.table("transactions").select("id,jumlah,status,created_at,keterangan")
                .eq("user_id", int(user_id)).eq("jenis", "withdraw")
                .order("created_at", desc=True).limit(limit).execute().data or [])
    return await _run(call)



async def get_user_submission_history(user_id, limit=30):
    def call():
        regular = (_db.table("submissions").select("id,task_id,status,created_at")
                   .eq("user_id", int(user_id)).execute().data or [])
        fixed = (_db.table("fixed_task_submissions").select("id,task_key,status,created_at")
                 .eq("user_id", int(user_id)).execute().data or [])
        for row in fixed:
            row["fixed_task"] = True
        combined = regular + fixed
        combined.sort(key=lambda row: row.get("created_at") or "", reverse=True)
        return combined[:limit]
    return await _run(call)


async def get_daily_referral_leaderboard(day_start_iso, day_end_iso, limit=50):
    def call():
        rows_ = (_db.table("referrals").select("referrer_id,referred_id")
                 .gte("created_at", day_start_iso).lt("created_at", day_end_iso)
                 .execute().data or [])
        counts = {}
        for row in rows_:
            uid = int(row["referrer_id"])
            counts[uid] = counts.get(uid, 0) + 1
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        qualified = [(uid, count) for uid, count in ordered if count >= 10]
        prizes = {uid: (5000 if rank == 1 else 3000 if rank == 2 else 1500)
                  for rank, (uid, _) in enumerate(qualified[:3], 1)}
        return [
            {"user_id": uid, "count": count, "qualified": count >= 10,
             "eligible_rank": next((rank for rank, (q_uid, _) in enumerate(qualified, 1) if q_uid == uid), None),
             "prize": prizes.get(uid, 0)}
            for uid, count in ordered[:limit]
        ]
    return await _run(call)


async def award_daily_referral_leaderboard(day_iso):
    return await _run(lambda: _db.rpc("award_daily_referral_leaderboard", {
        "p_day": day_iso
    }).execute().data)



async def get_user_activity_stats(user_id):
    def call():
        refs = (_db.table("referrals").select("referred_id")
                .eq("referrer_id", int(user_id)).execute().data or [])
        regular = (_db.table("submissions").select("id")
                   .eq("user_id", int(user_id)).eq("status", "approved")
                   .execute().data or [])
        fixed = (_db.table("fixed_task_submissions").select("id")
                 .eq("user_id", int(user_id)).eq("status", "approved")
                 .execute().data or [])
        return {"referrals": len(refs), "completed_tasks": len(regular) + len(fixed)}
    return await _run(call)

# Mini game dadu gratis: poin hiburan terpisah dari saldo dompet.
async def record_dice_game(user_id, won):
    return await _run(lambda: _db.rpc("record_dice_game", {
        "p_user_id": int(user_id), "p_won": bool(won)
    }).execute().data)

async def get_dice_game_stats(user_id):
    def call():
        data = (_db.table("dice_game_stats").select("points,wins,losses,plays")
                .eq("user_id", int(user_id)).limit(1).execute().data or [])
        return data[0] if data else {"points": 0, "wins": 0, "losses": 0, "plays": 0}
    return await _run(call)

async def get_dice_game_leaderboard(limit=10):
    def call():
        return (_db.table("dice_game_stats").select("user_id,points,wins,plays")
                .order("points", desc=True).order("wins", desc=True)
                .limit(int(limit)).execute().data or [])
    return await _run(call)


# Saldo kredit virtual mini game; terpisah dari saldo dompet.
async def get_dice_credit(user_id):
    def call():
        return _db.rpc("dice_credit_get", {"p_user_id": int(user_id)}).execute().data
    return await _run(call)

async def play_dice_credit(user_id, stake, won):
    def call():
        return _db.rpc("dice_credit_play", {
            "p_user_id": int(user_id), "p_stake": int(stake), "p_won": bool(won)
        }).execute().data
    return await _run(call)

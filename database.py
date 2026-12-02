# -*- coding: utf-8 -*-
"""
database.py — SEMUA akses Supabase ada di sini (supabase-py v2).
Client Supabase itu sinkron, jadi setiap query dijalankan lewat asyncio.to_thread
supaya event loop bot tidak ngeblok.
"""
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from supabase import Client, create_client

import config

log = logging.getLogger("db")
_client: Optional[Client] = None


def client() -> Client:
    global _client
    if _client is None:
        _client = create_client(config.SUPABASE_URL, config.SUPABASE_KEY)
    return _client


def _t(name: str):
    return client().table(name)


def _first(res) -> Optional[Dict[str, Any]]:
    return res.data[0] if res.data else None


async def _run(fn, *args, **kwargs):
    return await asyncio.to_thread(fn, *args, **kwargs)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_ts(value) -> Optional[datetime]:
    """Parse timestamptz dari Supabase ke datetime aware (UTC)."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    s = str(value).replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        m = re.match(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(?:\.(\d+))?(.*)$", s)
        if not m:
            return None
        frac = (m.group(2) or "0")[:6].ljust(6, "0")
        try:
            d = datetime.fromisoformat(f"{m.group(1)}.{frac}{m.group(3) or '+00:00'}")
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# =====================================================================
#  USERS
# =====================================================================
async def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("users").select("*").eq("id", user_id).limit(1).execute()))


async def create_user(user_id: int, username: Optional[str], first_name: Optional[str],
                      referral_by: Optional[int] = None) -> Optional[Dict[str, Any]]:
    row = {
        "id": user_id,
        "username": username,
        "first_name": first_name,
        "saldo": 0,
        "total_earning": 0,
        "referral_by": referral_by,
        "is_banned": False,
        "is_verified_join": False,
    }

    def q():
        try:
            return _first(_t("users").insert(row).execute())
        except Exception as e:  # kemungkinan duplikat (race), ambil yang sudah ada
            log.warning("create_user gagal/duplikat: %s", e)
            return _first(_t("users").select("*").eq("id", user_id).limit(1).execute())

    return await _run(q)


async def update_user(user_id: int, **fields) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("users").update(fields).eq("id", user_id).execute()))


async def get_saldo(user_id: int) -> int:
    u = await get_user(user_id)
    return int(u["saldo"]) if u else 0


async def add_saldo(user_id: int, amount: int, kind: str = "none") -> Optional[int]:
    """Tambah saldo (amount boleh negatif = tarik paksa). kind: earning | referral | none.
    Return saldo baru."""
    def q():
        res = client().rpc("inc_saldo", {"p_user": int(user_id), "p_amount": int(amount), "p_kind": kind}).execute()
        return res.data

    val = await _run(q)
    return int(val) if val is not None else None


async def kurang_saldo(user_id: int, amount: int) -> Optional[int]:
    """Kurangi saldo hanya jika cukup (atomik). Return saldo baru, atau None kalau saldo tidak cukup."""
    def q():
        res = client().rpc("dec_saldo_safe", {"p_user": int(user_id), "p_amount": int(amount)}).execute()
        return res.data

    val = await _run(q)
    if val is None or int(val) < 0:
        return None
    return int(val)


async def force_kurang_saldo(user_id: int, amount: int, kind: str = "none") -> Optional[int]:
    """Tarik saldo paksa (boleh jadi minus) — dipakai untuk clawback."""
    return await add_saldo(user_id, -abs(int(amount)), kind)


async def set_banned(user_id: int, banned: bool) -> Optional[Dict[str, Any]]:
    return await update_user(user_id, is_banned=banned)


async def cek_join_status(user_id: int) -> bool:
    u = await get_user(user_id)
    return bool(u and u.get("is_verified_join"))


async def update_join_status(user_id: int, status: bool) -> None:
    await update_user(user_id, is_verified_join=status)


async def get_verified_user_ids() -> List[int]:
    def q():
        ids: List[int] = []
        start = 0
        while True:
            res = (_t("users").select("id").eq("is_verified_join", True).eq("is_banned", False)
                   .order("id").range(start, start + 999).execute())
            rows = res.data or []
            ids.extend(r["id"] for r in rows)
            if len(rows) < 1000:
                break
            start += 1000
        return ids

    return await _run(q)


async def get_all_user_ids() -> List[int]:
    def q():
        ids: List[int] = []
        start = 0
        while True:
            res = _t("users").select("id").eq("is_banned", False).order("id").range(start, start + 999).execute()
            rows = res.data or []
            ids.extend(r["id"] for r in rows)
            if len(rows) < 1000:
                break
            start += 1000
        return ids

    return await _run(q)


# =====================================================================
#  TASKS
# =====================================================================
async def create_task(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("tasks").insert(row).execute()))


async def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("tasks").select("*").eq("id", task_id).limit(1).execute()))


async def get_active_tasks(limit: int = 200) -> List[Dict[str, Any]]:
    def q():
        res = (_t("tasks").select("*").eq("status", "active").gt("sisa_kuota", 0)
               .order("created_at", desc=True).limit(limit).execute())
        return res.data or []

    return await _run(q)


async def get_tasks_by_owner(owner_id: int, limit: int = 15) -> List[Dict[str, Any]]:
    def q():
        res = _t("tasks").select("*").eq("owner_id", owner_id).order("created_at", desc=True).limit(limit).execute()
        return res.data or []

    return await _run(q)


async def dec_kuota(task_id: str) -> Optional[int]:
    """Kurangi sisa kuota 1. Return sisa baru, None kalau kuota habis / tugas tidak aktif."""
    def q():
        return client().rpc("dec_kuota", {"p_task": task_id}).execute().data

    val = await _run(q)
    if val is None or int(val) < 0:
        return None
    return int(val)


async def close_task_row(task_id: str) -> Optional[Dict[str, Any]]:
    """Tutup tugas aktif (atomik). Return row (sebelum ditutup tidak tersedia, jadi baca dulu di pemanggil)."""
    def q():
        return _first(_t("tasks").update({"status": "ditutup", "sisa_kuota": 0})
                      .eq("id", task_id).eq("status", "active").execute())

    return await _run(q)


# =====================================================================
#  SUBMISSIONS
# =====================================================================
async def create_submission(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("submissions").insert(row).execute()))


async def get_submission(sub_id: str) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("submissions").select("*").eq("id", sub_id).limit(1).execute()))


async def update_submission(sub_id: str, **fields) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("submissions").update(fields).eq("id", sub_id).execute()))


async def update_submission_status(sub_id: str, status: str, only_if: Optional[str] = None,
                                   **extra) -> Optional[Dict[str, Any]]:
    """Ubah status submission. Kalau only_if diisi, hanya berhasil bila status sekarang == only_if
    (atomik, mencegah double approve). Return row baru atau None kalau tidak ada yang berubah."""
    def q():
        qb = _t("submissions").update({"status": status, **extra}).eq("id", sub_id)
        if only_if:
            qb = qb.eq("status", only_if)
        return _first(qb.execute())

    return await _run(q)


async def get_user_task_submissions(task_id: str, user_id: int) -> List[Dict[str, Any]]:
    def q():
        res = (_t("submissions").select("id,status,attempt").eq("task_id", task_id)
               .eq("user_id", user_id).execute())
        return res.data or []

    return await _run(q)


async def get_blocked_task_ids(user_id: int) -> set:
    """Tugas yang tidak boleh diambil lagi oleh user (sudah pending/approved, atau ditolak 2x)."""
    def q():
        res = _t("submissions").select("task_id,status").eq("user_id", user_id).limit(1000).execute()
        return res.data or []

    rows = await _run(q)
    by_task: Dict[str, List[str]] = {}
    for r in rows:
        by_task.setdefault(r["task_id"], []).append(r["status"])
    blocked = set()
    for tid, sts in by_task.items():
        if any(s in ("pending", "approved", "ditarik") for s in sts) or sts.count("rejected") >= 2:
            blocked.add(tid)
    return blocked


async def count_pending_submissions(task_id: str) -> int:
    def q():
        res = _t("submissions").select("id", count="exact").eq("task_id", task_id).eq("status", "pending").execute()
        return res.count or 0

    return await _run(q)


async def get_pending_submissions(task_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    def q():
        res = (_t("submissions").select("*").eq("task_id", task_id).eq("status", "pending")
               .order("created_at").limit(limit).execute())
        return res.data or []

    return await _run(q)


async def has_approved_submission(user_id: int) -> bool:
    def q():
        res = _t("submissions").select("id").eq("user_id", user_id).eq("status", "approved").limit(1).execute()
        return bool(res.data)

    return await _run(q)


async def find_submission_by_unique(unique_id: str) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("submissions").select("id").eq("bukti_unique_id", unique_id).limit(1).execute()))


async def get_stay_candidates(limit: int = 1000) -> List[Dict[str, Any]]:
    """Submission approved yang tugasnya join grup Telegram & belum lewat masa stay-check."""
    def q():
        res = (_t("submissions").select("*").eq("status", "approved").eq("stay_checked", False)
               .neq("target_chat", "").order("approved_at").limit(limit).execute())
        return res.data or []

    return await _run(q)


# =====================================================================
#  TRANSACTIONS (deposit, withdraw, earning, referral, dll)
# =====================================================================
async def create_transaction(user_id: int, jenis: str, jumlah: int, keterangan: Optional[str] = None,
                             status: str = "pending", **extra) -> Optional[Dict[str, Any]]:
    row = {"user_id": user_id, "jenis": jenis, "jumlah": int(jumlah), "keterangan": keterangan, "status": status}
    row.update(extra)
    return await _run(lambda: _first(_t("transactions").insert(row).execute()))


async def get_transaction(tx_id: str) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("transactions").select("*").eq("id", tx_id).limit(1).execute()))


async def update_transaction(tx_id: str, **fields) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("transactions").update(fields).eq("id", tx_id).execute()))


async def update_transaction_status(tx_id: str, status: str, only_if: Optional[str] = None,
                                    **extra) -> Optional[Dict[str, Any]]:
    """Ubah status transaksi secara atomik (only_if = status yang diharapkan sekarang)."""
    payload = {"status": status, **extra}
    if status in ("approved", "rejected"):
        payload["processed_at"] = now_iso()

    def q():
        qb = _t("transactions").update(payload).eq("id", tx_id)
        if only_if:
            qb = qb.eq("status", only_if)
        return _first(qb.execute())

    return await _run(q)


async def update_transaction_by_ref(ref_id: str, jenis: str, status: str) -> None:
    payload = {"status": status}
    if status in ("approved", "rejected"):
        payload["processed_at"] = now_iso()
    await _run(lambda: _t("transactions").update(payload).eq("ref_id", ref_id).eq("jenis", jenis).execute())


async def get_user_transactions(user_id: int, limit: int = 15) -> List[Dict[str, Any]]:
    def q():
        res = (_t("transactions").select("*").eq("user_id", user_id).neq("jenis", "fee")
               .order("created_at", desc=True).limit(limit).execute())
        return res.data or []

    return await _run(q)


async def get_open_deposit(user_id: int) -> Optional[Dict[str, Any]]:
    """Deposit user yang masih menunggu_bukti / pending (terbaru)."""
    def q():
        res = (_t("transactions").select("*").eq("user_id", user_id).eq("jenis", "deposit")
               .in_("status", ["menunggu_bukti", "pending"]).order("created_at", desc=True).limit(1).execute())
        return _first(res)

    return await _run(q)


async def get_pending_deposits(limit: int = 50) -> List[Dict[str, Any]]:
    def q():
        res = (_t("transactions").select("*").eq("jenis", "deposit").eq("status", "pending")
               .order("created_at").limit(limit).execute())
        return res.data or []

    return await _run(q)


async def get_pending_withdraws(limit: int = 50) -> List[Dict[str, Any]]:
    def q():
        res = (_t("transactions").select("*").eq("jenis", "withdraw").eq("status", "pending")
               .order("created_at").limit(limit).execute())
        return res.data or []

    return await _run(q)


async def get_user_pending_withdraw(user_id: int) -> Optional[Dict[str, Any]]:
    def q():
        res = (_t("transactions").select("*").eq("user_id", user_id).eq("jenis", "withdraw")
               .eq("status", "pending").limit(1).execute())
        return _first(res)

    return await _run(q)


async def create_withdraw(user_id: int, jumlah: int, nomor_dana: str) -> Optional[Dict[str, Any]]:
    """Catat penarikan (saldo SUDAH dipotong oleh pemanggil lewat kurang_saldo)."""
    return await create_transaction(user_id, "withdraw", jumlah, "Penarikan ke DANA",
                                    status="pending", nomor_dana=nomor_dana)


async def approve_withdraw(tx_id: str) -> Optional[Dict[str, Any]]:
    """Owner sudah transfer. Return tx kalau berhasil, None kalau sudah diproses / bukan withdraw."""
    tx = await get_transaction(tx_id)
    if not tx or tx.get("jenis") != "withdraw":
        return None
    return await update_transaction_status(tx_id, "approved", only_if="pending")


async def reject_withdraw(tx_id: str, alasan: str) -> Optional[Dict[str, Any]]:
    """Tolak penarikan + kembalikan saldo (atomik: refund hanya jika status berhasil berubah)."""
    tx = await get_transaction(tx_id)
    if not tx or tx.get("jenis") != "withdraw":
        return None
    done = await update_transaction_status(tx_id, "rejected", only_if="pending", reject_reason=alasan)
    if not done:
        return None
    await add_saldo(done["user_id"], done["jumlah"])
    return done


# =====================================================================
#  REFERRALS
# =====================================================================
async def get_referral(referred_id: int) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("referrals").select("*").eq("referred_id", referred_id).limit(1).execute()))


async def create_referral(referrer_id: int, referred_id: int) -> Optional[Dict[str, Any]]:
    row = {"referrer_id": referrer_id, "referred_id": referred_id, "komisi": config.KOMISI_REFERRAL,
           "status": "pending", "group_joined": False, "channel_joined": False}

    def q():
        try:
            return _first(_t("referrals").insert(row).execute())
        except Exception as e:  # unique(referred_id) -> sudah ada
            log.warning("create_referral duplikat/gagal: %s", e)
            return None

    return await _run(q)


async def mark_referral_paid(referred_id: int) -> Optional[Dict[str, Any]]:
    """pending -> paid (atomik). Return row kalau berhasil, None kalau sudah dibayar / tidak ada."""
    def q():
        return _first(_t("referrals").update({
            "status": "paid", "paid_at": now_iso(), "group_joined": True, "channel_joined": True,
            "komisi": config.KOMISI_REFERRAL,
        }).eq("referred_id", referred_id).eq("status", "pending").execute())

    return await _run(q)


async def update_referral_status(referred_id: int, status: str, only_if: Optional[str] = None):
    def q():
        qb = _t("referrals").update({"status": status}).eq("referred_id", referred_id)
        if only_if:
            qb = qb.eq("status", only_if)
        return _first(qb.execute())

    return await _run(q)


async def get_referrals_by_referrer(referrer_id: int) -> List[Dict[str, Any]]:
    def q():
        res = _t("referrals").select("*").eq("referrer_id", referrer_id).limit(1000).execute()
        return res.data or []

    return await _run(q)


async def get_recent_paid_referrals(days: int) -> List[Dict[str, Any]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    def q():
        res = (_t("referrals").select("*").eq("status", "paid").gte("paid_at", since).limit(1000).execute())
        return res.data or []

    return await _run(q)


# =====================================================================
#  VOUCHERS
# =====================================================================
async def create_voucher(kode: str, nominal: int, tipe: str, max_pakai: int,
                         expired_at: Optional[str], dibuat_oleh: int) -> Optional[Dict[str, Any]]:
    row = {"kode": kode, "nominal_diskon": nominal, "tipe": tipe, "max_pakai": max_pakai,
           "terpakai": 0, "expired_at": expired_at, "dibuat_oleh": dibuat_oleh}
    return await _run(lambda: _first(_t("vouchers").insert(row).execute()))


async def get_voucher(kode: str) -> Optional[Dict[str, Any]]:
    return await _run(lambda: _first(_t("vouchers").select("*").eq("kode", kode).limit(1).execute()))


async def claim_voucher(user_id: int, kode: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Klaim voucher ke dompet user. Return (kode_status, voucher):
    ok | notfound | expired | habis | sudah"""
    kode = kode.strip().upper()
    v = await get_voucher(kode)
    if not v:
        return "notfound", None
    exp = parse_ts(v.get("expired_at"))
    if exp and exp < datetime.now(timezone.utc):
        return "expired", v
    if int(v.get("terpakai", 0)) >= int(v.get("max_pakai", 1)):
        return "habis", v

    def check_dup():
        res = _t("user_vouchers").select("id").eq("user_id", user_id).eq("kode_voucher", kode).limit(1).execute()
        return bool(res.data)

    if await _run(check_dup):
        return "sudah", v

    def inc():
        return client().rpc("inc_voucher_pakai", {"p_kode": kode}).execute().data

    val = await _run(inc)
    if val is None or int(val) < 0:
        return "habis", v

    def ins():
        return _first(_t("user_vouchers").insert({"user_id": user_id, "kode_voucher": kode, "status": "aktif"}).execute())

    try:
        await _run(ins)
    except Exception as e:
        log.error("insert user_vouchers gagal: %s", e)
        return "sudah", v
    return "ok", v


async def get_active_vouchers(user_id: int) -> List[Dict[str, Any]]:
    """Voucher aktif milik user (gabungan user_vouchers + vouchers), yang belum expired."""
    def q():
        uvs = _t("user_vouchers").select("*").eq("user_id", user_id).eq("status", "aktif").execute().data or []
        if not uvs:
            return []
        kodes = list({u["kode_voucher"] for u in uvs})
        vs = _t("vouchers").select("*").in_("kode", kodes).execute().data or []
        vmap = {v["kode"]: v for v in vs}
        out = []
        now = datetime.now(timezone.utc)
        for u in uvs:
            v = vmap.get(u["kode_voucher"])
            if not v:
                continue
            exp = parse_ts(v.get("expired_at"))
            if exp and exp < now:
                continue
            out.append({"uv_id": u["id"], "kode": v["kode"], "nominal_diskon": v["nominal_diskon"],
                        "tipe": v.get("tipe", "nominal"), "expired_at": v.get("expired_at")})
        return out

    return await _run(q)


async def use_user_voucher(uv_id: str) -> bool:
    def q():
        return bool(_first(_t("user_vouchers").update({"status": "terpakai"})
                           .eq("id", uv_id).eq("status", "aktif").execute()))

    return await _run(q)


# =====================================================================
#  ADMIN / STATISTIK
# =====================================================================
async def get_admin_stats() -> Dict[str, Any]:
    def q():
        return client().rpc("admin_stats", {}).execute().data

    return await _run(q) or {}


async def get_leaderboard_week() -> List[Dict[str, Any]]:
    def q():
        return client().rpc("leaderboard_week", {}).execute().data or []

    return await _run(q)

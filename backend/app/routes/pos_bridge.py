import os
from typing import Optional
from urllib.parse import urlencode, urlparse, parse_qsl, urlunparse

from fastapi import APIRouter, Header, HTTPException

try:
    from backend.app.models.schemas import (
        AuthCheckEmailRequest,
        AuthLoginRequest,
        AuthOAuthSyncRequest,
        AuthRegisterRequest,
        AuthUpdateNicknameRequest,
        CheckinRequest,
        CheckinResponse,
        PosEventRequest,
        PosEventResponse,
        PosVerifyRequest,
        PosVerifyResponse,
        VisitorCreateRequest,
        VisitorResponse,
    )
    from backend.app.services.rag import haversine_distance_meters
    from backend.app.services.supabase_service import supabase_service
except ImportError:
    from app.models.schemas import (
        AuthCheckEmailRequest,
        AuthLoginRequest,
        AuthOAuthSyncRequest,
        AuthRegisterRequest,
        AuthUpdateNicknameRequest,
        CheckinRequest,
        CheckinResponse,
        PosEventRequest,
        PosEventResponse,
        PosVerifyRequest,
        PosVerifyResponse,
        VisitorCreateRequest,
        VisitorResponse,
    )
    from app.services.rag import haversine_distance_meters
    from app.services.supabase_service import supabase_service

router = APIRouter(prefix="/api", tags=["Pos Bridge"])


def _require_supabase():
    if not supabase_service.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Supabase belum dikonfigurasi (SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY).",
        )


def _authenticate_pos(x_pos_key: Optional[str]) -> int:
    _require_supabase()
    if not x_pos_key:
        raise HTTPException(status_code=401, detail="Header x-pos-key wajib disertakan.")

    key_hash = supabase_service.hash_api_key(x_pos_key)
    secret = supabase_service.get_post_secret_by_key_hash(key_hash)
    if not secret:
        raise HTTPException(status_code=401, detail="API key pos tidak valid.")
    return int(secret["post_id"])


def _append_token_query(external_url: Optional[str], token: str) -> Optional[str]:
    if not external_url:
        return None
    clean_url = external_url.strip()
    if not clean_url.lower().startswith(("http://", "https://")):
        clean_url = "https://" + clean_url.lstrip("/")
    parsed = urlparse(clean_url)
    query = dict(parse_qsl(parsed.query))
    query["t"] = token
    return urlunparse(parsed._replace(query=urlencode(query)))


@router.get("/config/public")
def get_public_config():
    """Mengembalikan konfigurasi publik Supabase (URL & Anon Key) untuk frontend."""
    return {
        "supabase_url": os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        "supabase_anon_key": os.getenv("SUPABASE_ANON_KEY", "").strip(),
    }


@router.post("/auth/check-email")
def check_auth_email(req: AuthCheckEmailRequest):
    """Periksa apakah email sudah terdaftar di Supabase Auth."""
    _require_supabase()
    clean_email = req.email.strip().lower()
    user = supabase_service.find_auth_user_by_email(clean_email)
    return {"email": clean_email, "registered": user is not None}


@router.post("/auth/register")
def register_auth_account(req: AuthRegisterRequest):
    """Daftarkan akun pengunjung baru memakai Gmail, nama panggilan, dan password."""
    _require_supabase()
    clean_email = req.email.strip().lower()
    if not clean_email.endswith("@gmail.com"):
        raise HTTPException(status_code=400, detail="Pendaftaran wajib menggunakan alamat Gmail (@gmail.com).")

    existing = supabase_service.find_auth_user_by_email(clean_email)
    if existing:
        raise HTTPException(status_code=409, detail="Email sudah terdaftar. Silakan langsung login.")

    clean_nick = req.nickname.strip()
    visitor = supabase_service.create_visitor(clean_nick)
    visitor_id = int(visitor["id"])
    user = supabase_service.create_auth_user(clean_email, req.password, clean_nick, visitor_id=visitor_id)
    return {
        "success": True,
        "user_id": user.get("id"),
        "email": clean_email,
        "nickname": clean_nick,
        "visitor_id": visitor_id,
    }


@router.post("/auth/login")
def login_auth_account(req: AuthLoginRequest):
    """Login via backend memakai SUPABASE_SERVICE_ROLE_KEY dan mengembalikan visitor_id tetap milik akun."""
    _require_supabase()
    clean_email = req.email.strip().lower()
    existing = supabase_service.find_auth_user_by_email(clean_email)
    if not existing:
        raise HTTPException(status_code=404, detail="Akun belum terdaftar.")

    try:
        session = supabase_service.sign_in_auth_user(clean_email, req.password)
    except ValueError as err:
        raise HTTPException(status_code=401, detail=str(err)) from err

    user = session.get("user") or existing
    meta = dict(user.get("user_metadata") or {})
    nickname = (meta.get("nickname") or meta.get("full_name") or clean_email.split("@")[0]).strip()[:25]

    visitor_id: Optional[int] = None
    raw_vid = meta.get("visitor_id")
    if raw_vid is not None:
        try:
            existing_visitor = supabase_service.get_visitor(int(raw_vid))
            if existing_visitor:
                visitor_id = int(existing_visitor["id"])
        except Exception:
            visitor_id = None

    if visitor_id is None:
        visitor = supabase_service.create_visitor(nickname)
        visitor_id = int(visitor["id"])
        if user.get("id"):
            try:
                meta["visitor_id"] = visitor_id
                meta.setdefault("nickname", nickname)
                supabase_service.update_auth_user_metadata(str(user["id"]), meta)
            except Exception as err:
                print(f"[Auth] Gagal menyimpan visitor_id ke user_metadata: {err}", flush=True)

    return {
        "success": True,
        "user_id": user.get("id"),
        "email": clean_email,
        "nickname": nickname,
        "visitor_id": visitor_id,
        "access_token": session.get("access_token"),
    }


@router.post("/auth/oauth-sync")
def sync_oauth_account(req: AuthOAuthSyncRequest):
    """Sinkronkan akun Google OAuth dengan tabel visitors & cek apakah display_name sudah di-custom."""
    _require_supabase()
    try:
        user = supabase_service.get_auth_user_by_access_token(req.access_token)
        if not user or not user.get("id"):
            raise HTTPException(status_code=401, detail="Sesi Google OAuth tidak valid atau kedaluwarsa.")

        clean_email = (user.get("email") or "").strip().lower()
        meta = dict(user.get("user_metadata") or {})
        raw_name = (meta.get("nickname") or meta.get("full_name") or meta.get("name") or clean_email.split("@")[0] or "Teman").strip()
        suggested_nick = raw_name.split()[0][:25] if not meta.get("nickname") and " " in raw_name else raw_name[:25]
        if not suggested_nick:
            suggested_nick = "Teman"

        visitor_id: Optional[int] = None
        raw_vid = meta.get("visitor_id")
        if raw_vid is not None:
            try:
                existing_visitor = supabase_service.get_visitor(int(raw_vid))
                if existing_visitor:
                    visitor_id = int(existing_visitor["id"])
            except Exception:
                visitor_id = None

        meta_changed = False
        if visitor_id is None:
            visitor = supabase_service.create_visitor(suggested_nick)
            visitor_id = int(visitor["id"])
            meta["visitor_id"] = visitor_id
            meta_changed = True

        if not meta.get("nickname"):
            meta["nickname"] = suggested_nick
            meta_changed = True

        if meta_changed:
            try:
                supabase_service.update_auth_user_metadata(str(user["id"]), meta)
            except Exception as err:
                print(f"[Auth OAuth] Gagal memperbarui user_metadata: {err}", flush=True)

        needs_nickname = not bool(meta.get("nickname_customized"))
        return {
            "success": True,
            "user_id": user.get("id"),
            "email": clean_email,
            "nickname": str(meta.get("nickname") or suggested_nick)[:25],
            "visitor_id": visitor_id,
            "needs_nickname": needs_nickname,
            "access_token": req.access_token,
        }
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal sinkronisasi akun Google: {err}") from err


@router.post("/auth/nickname")
def update_auth_nickname(req: AuthUpdateNicknameRequest):
    """Simpan nama panggilan pilihan pengunjung ke user_metadata & tabel visitors.display_name."""
    _require_supabase()
    clean_nick = req.nickname.strip()[:25]
    if not clean_nick:
        raise HTTPException(status_code=400, detail="Nama panggilan tidak boleh kosong.")

    user = None
    if req.access_token:
        user = supabase_service.get_auth_user_by_access_token(req.access_token)
    elif req.user_id:
        candidate = supabase_service.get_auth_user_by_id(req.user_id.strip())
        if candidate:
            c_vid = (candidate.get("user_metadata") or {}).get("visitor_id")
            if req.visitor_id is None or (c_vid is not None and int(c_vid) == int(req.visitor_id)):
                user = candidate

    if not user or not user.get("id"):
        raise HTTPException(status_code=401, detail="Sesi akun tidak valid. Silakan login ulang.")

    meta = dict(user.get("user_metadata") or {})
    visitor_id = meta.get("visitor_id") or req.visitor_id
    if visitor_id is not None:
        visitor_id = int(visitor_id)
        supabase_service.update_visitor_display_name(visitor_id, clean_nick)
    else:
        visitor = supabase_service.create_visitor(clean_nick)
        visitor_id = int(visitor["id"])

    meta["nickname"] = clean_nick
    meta["visitor_id"] = visitor_id
    meta["nickname_customized"] = True
    supabase_service.update_auth_user_metadata(str(user["id"]), meta)

    return {
        "success": True,
        "nickname": clean_nick,
        "visitor_id": visitor_id,
    }


@router.get("/visitors/{visitor_id}/progress")
def get_visitor_progress(visitor_id: int):
    """Mengambil riwayat check-in dan penyelesaian pos pengunjung dari Supabase."""
    _require_supabase()
    return supabase_service.get_visitor_progress(visitor_id)


@router.post("/visitors", response_model=VisitorResponse)
def create_visitor(req: VisitorCreateRequest):
    """Daftarkan pengunjung baru tanpa login dan kembalikan visitor_id."""
    _require_supabase()
    clean_name = (req.display_name or "").strip() or None
    row = supabase_service.create_visitor(clean_name)
    return VisitorResponse(
        visitor_id=int(row["id"]),
        display_name=row.get("display_name"),
        created_at=str(row["created_at"]),
    )


@router.post("/checkins", response_model=CheckinResponse)
def checkin_at_post(req: CheckinRequest):
    """
    Validasi kedatangan pengunjung (GPS atau QR) -> simpan check-in ->
    terbitkan token JWT berumur 5 menit dan redirect_url (?t=<token>).
    """
    _require_supabase()
    if not supabase_service.is_jwt_configured():
        raise HTTPException(status_code=503, detail="POS_JWT_SECRET belum dikonfigurasi.")

    visitor = supabase_service.get_visitor(req.visitor_id)
    if not visitor:
        raise HTTPException(status_code=404, detail="Pengunjung tidak ditemukan.")

    post = supabase_service.get_post(req.post_id)
    if not post:
        raise HTTPException(status_code=404, detail=f"Pos {req.post_id} tidak ditemukan di database.")

    if req.method == "gps":
        if req.lat is None or req.lng is None:
            raise HTTPException(status_code=400, detail="Koordinat lat dan lng wajib untuk metode GPS.")
        dist_m = haversine_distance_meters(req.lat, req.lng, float(post["lat"]), float(post["lng"]))
        radius_m = int(post.get("arrive_radius_m") or 30)
        if dist_m > radius_m:
            raise HTTPException(
                status_code=403,
                detail=f"Jarakmu masih {round(dist_m)}m dari pos (maksimal {radius_m}m).",
            )
    elif req.method == "qr":
        if not req.qr_token:
            raise HTTPException(status_code=400, detail="qr_token wajib untuk metode QR.")
        secret = supabase_service.get_post_secret(req.post_id)
        if not secret or req.qr_token.strip() != secret.get("qr_token"):
            raise HTTPException(status_code=403, detail="QR token pos tidak valid.")

    supabase_service.upsert_checkin(req.visitor_id, req.post_id, req.method)

    # Pos 4 (BioSphere) & Pos 6 (SmartPark Vision) tidak memiliki gamifikasi/kuis:
    # begitu user check-in / berada di pos tersebut, progres langsung tercatat completed.
    if int(req.post_id) in (4, 6):
        supabase_service.insert_pos_event(
            post_id=int(req.post_id),
            visitor_id=int(req.visitor_id),
            event_id=f"auto-visit-{int(req.post_id)}-{int(req.visitor_id)}",
            event_type="completed",
            score=100,
            payload={"source": "auto_visit", "method": req.method},
        )

    token = supabase_service.create_pos_token(
        req.visitor_id, req.post_id, ttl_seconds=300, email=req.email
    )
    redirect_url = _append_token_query(post.get("external_url"), token)

    return CheckinResponse(
        success=True,
        visitor_id=req.visitor_id,
        post_id=req.post_id,
        method=req.method,
        token=token,
        expires_in_seconds=300,
        redirect_url=redirect_url,
    )


@router.post("/pos/verify", response_model=PosVerifyResponse)
def verify_pos_token(req: PosVerifyRequest, x_pos_key: Optional[str] = Header(default=None)):
    """
    Dipanggil backend pos untuk memverifikasi tiket sementara (?t=<token>).
    Memeriksa header x-pos-key, tanda tangan JWT, masa berlaku, kecocokan post_id, dan check-in.
    """
    pos_id = _authenticate_pos(x_pos_key)

    try:
        claims = supabase_service.verify_pos_token(req.token)
    except ValueError as err:
        raise HTTPException(status_code=401, detail=str(err)) from err

    token_post_id = int(claims.get("post_id", -1))
    visitor_id = int(claims.get("visitor_id", -1))
    if token_post_id != pos_id:
        raise HTTPException(status_code=403, detail="Token bukan untuk pos ini.")

    checkin = supabase_service.get_checkin(visitor_id, pos_id)
    if not checkin:
        raise HTTPException(status_code=403, detail="Pengunjung belum melakukan check-in di pos ini.")

    visitor = supabase_service.get_visitor(visitor_id)
    if not visitor:
        raise HTTPException(status_code=404, detail="Data pengunjung tidak ditemukan.")

    quest_status = supabase_service.get_visitor_pos_quest_status(visitor_id, pos_id)
    return PosVerifyResponse(
        valid=True,
        visitor_id=visitor_id,
        post_id=pos_id,
        display_name=visitor.get("display_name"),
        email=claims.get("email"),
        has_started=quest_status["has_started"],
        has_completed=quest_status["has_completed"],
        started_at=quest_status["started_at"],
        session_id=quest_status["session_id"],
        started_session_id=quest_status["started_session_id"],
        started_payload=quest_status["started_payload"],
        completed_at=quest_status["completed_at"],
        completed_score=quest_status["completed_score"],
        completed_duration_s=quest_status["completed_duration_s"],
    )


@router.get("/pos/status")
def get_pos_visitor_status(visitor_id: int, x_pos_key: Optional[str] = Header(default=None)):
    """
    Dipanggil backend pos (misal ANIMORA) untuk memeriksa status Quest visitor pada pos tersebut
    tanpa memerlukan token JWT baru (mencegah percobaan ulang lintas perangkat / hapus LocalStorage).
    """
    pos_id = _authenticate_pos(x_pos_key)
    visitor = supabase_service.get_visitor(visitor_id)
    if not visitor:
        raise HTTPException(status_code=404, detail="Pengunjung tidak ditemukan.")

    quest_status = supabase_service.get_visitor_pos_quest_status(visitor_id, pos_id)
    return {
        "visitor_id": int(visitor_id),
        "post_id": pos_id,
        "display_name": visitor.get("display_name"),
        **quest_status,
    }


@router.post("/pos/event", response_model=PosEventResponse)
def ingest_pos_event(req: PosEventRequest, x_pos_key: Optional[str] = Header(default=None)):
    """
    Dipanggil backend pos untuk melaporkan event (started, completed, dll) ke pos_events.
    Idempoten berdasarkan pasangan unik (post_id, event_id).
    Untuk Pos 5 (ANIMORA), 1 visitor hanya boleh menyelesaikan Quest 1 kali kecuali di-reset panitia.
    """
    pos_id = _authenticate_pos(x_pos_key)

    visitor = supabase_service.get_visitor(req.visitor_id)
    if not visitor:
        raise HTTPException(status_code=404, detail="Pengunjung tidak ditemukan.")

    clean_event_id = req.event_id.strip()
    clean_event_type = req.event_type.strip()

    if pos_id == 5 and clean_event_type in ("started", "completed"):
        quest_status = supabase_service.get_visitor_pos_quest_status(req.visitor_id, pos_id)
        if quest_status["has_completed"]:
            return PosEventResponse(
                success=False,
                post_id=pos_id,
                visitor_id=req.visitor_id,
                event_id=clean_event_id,
                event_type=clean_event_type,
                duplicate=True,
                already_completed=True,
            )

    res = supabase_service.insert_pos_event(
        post_id=pos_id,
        visitor_id=req.visitor_id,
        event_id=clean_event_id,
        event_type=clean_event_type,
        score=req.score,
        duration_s=req.duration_s,
        payload=req.payload,
    )
    return PosEventResponse(
        success=True,
        post_id=pos_id,
        visitor_id=req.visitor_id,
        event_id=clean_event_id,
        event_type=clean_event_type,
        duplicate=not res["inserted"],
        already_completed=False,
    )


@router.get("/posts/occupancy")
def get_posts_occupancy(window_minutes: int = 20):
    """
    Statistik pengunjung aktif yang sedang bermain di tiap pos sekarang
    & total kunjungan hari ini (sejak 00:00 WIB) untuk NesaMate & Admin Dashboard.
    """
    _require_supabase()
    try:
        return supabase_service.get_park_and_posts_occupancy(active_window_minutes=window_minutes)
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal memuat statistik keramaian pos: {err}") from err


@router.get("/pos/bootstrap")
def get_pos_bootstrap(x_pos_key: Optional[str] = Header(default=None)):
    """
    Remote Config terpusat untuk web pos (wajib header x-pos-key).
    Mengembalikan info pos & konfigurasi Supabase publik dari server NesaMate
    agar saat client mengganti database di setup.html, web pos otomatis ikut menyesuaikan.
    """
    pos_id = _authenticate_pos(x_pos_key)
    post = supabase_service.get_post(pos_id)
    return {
        "post_id": pos_id,
        "post_name": post.get("name") if post else f"Pos {pos_id}",
        "supabase_url": os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        "supabase_anon_key": os.getenv("SUPABASE_ANON_KEY", "").strip(),
        "ussc_supabase_url": os.getenv("USSC_SUPABASE_URL", "").strip().rstrip("/"),
        "ussc_supabase_key": os.getenv("USSC_SUPABASE_KEY", "").strip(),
        "config": (post.get("config") if post else None) or {},
    }


@router.get("/pos/leaderboard")
def get_pos_leaderboard(
    aggregate: str = "best",
    limit: int = 50,
    x_pos_key: Optional[str] = Header(default=None),
):
    """
    Mengembalikan papan peringkat (leaderboard) khusus untuk pos pemilik x-pos-key
    dari tabel pos_events (event_type='completed').
    - aggregate='best' (default): skor tertinggi per visitor_id
    - aggregate='sum': total penjumlahan skor semua event completed per visitor_id
    """
    pos_id = _authenticate_pos(x_pos_key)
    agg = (aggregate or "best").strip().lower()
    if agg not in ("best", "sum"):
        agg = "best"
    safe_limit = max(1, min(int(limit or 50), 200))

    events = supabase_service._request(
        "GET",
        "pos_events",
        params={
            "post_id": f"eq.{pos_id}",
            "event_type": "eq.completed",
            "select": "visitor_id,score,duration_s,payload,created_at",
            "order": "created_at.asc",
            "limit": "1000",
        },
    ) or []

    if not events:
        return {"post_id": pos_id, "scope": "post", "aggregate": agg, "leaderboard": []}

    visitor_ids = sorted({int(ev["visitor_id"]) for ev in events if ev.get("visitor_id") is not None})
    visitors_map = {}
    if visitor_ids:
        v_rows = supabase_service._request(
            "GET",
            "visitors",
            params={
                "id": f"in.({','.join(str(v) for v in visitor_ids)})",
                "select": "id,display_name",
            },
        ) or []
        visitors_map = {int(v["id"]): (v.get("display_name") or f"Pengunjung #{v['id']}") for v in v_rows}

    grouped = {}
    for ev in events:
        vid = int(ev["visitor_id"])
        sc = float(ev["score"]) if ev.get("score") is not None else 0.0
        dur = int(ev["duration_s"]) if ev.get("duration_s") is not None else None
        payload = ev.get("payload")
        created_at = ev.get("created_at") or ""

        if vid not in grouped:
            grouped[vid] = {
                "visitor_id": vid,
                "display_name": visitors_map.get(vid, f"Pengunjung #{vid}"),
                "score": sc,
                "duration_s": dur,
                "attempts": 1,
                "payload": payload,
                "achieved_at": created_at,
            }
            continue

        cur = grouped[vid]
        cur["attempts"] += 1
        if agg == "sum":
            cur["score"] += sc
            if dur is not None:
                cur["duration_s"] = (cur["duration_s"] or 0) + dur
            cur["payload"] = payload
            cur["achieved_at"] = created_at
        else:
            cur_dur = cur["duration_s"] if cur["duration_s"] is not None else 10**9
            new_dur = dur if dur is not None else 10**9
            if sc > cur["score"] or (sc == cur["score"] and new_dur < cur_dur):
                cur["score"] = sc
                cur["duration_s"] = dur
                cur["payload"] = payload
                cur["achieved_at"] = created_at

    ranked = sorted(
        grouped.values(),
        key=lambda item: (
            -float(item["score"]),
            item["duration_s"] if item["duration_s"] is not None else 10**9,
            item["achieved_at"],
        ),
    )[:safe_limit]

    leaderboard = [{"rank": idx + 1, **row} for idx, row in enumerate(ranked)]
    return {
        "post_id": pos_id,
        "scope": "post",
        "aggregate": agg,
        "leaderboard": leaderboard,
    }

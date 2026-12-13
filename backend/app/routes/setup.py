import hmac
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/setup", tags=["Setup"])

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE_PATH = BASE_DIR / ".env"

ALLOWED_ENV_KEYS = [
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "ADMIN_PIN",
    "HOST",
    "PORT",
    "ENVIRONMENT",
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "POS_JWT_SECRET",
    "USSC_SUPABASE_URL",
    "USSC_SUPABASE_KEY",
]


class SetupEnvPayload(BaseModel):
    values: Dict[str, str]


class PushVercelPayload(BaseModel):
    vercel_token: str
    project_id: str
    team_id: Optional[str] = None
    values: Dict[str, str]


def _is_vercel_runtime() -> bool:
    return bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))


def _require_admin_pin(x_admin_pin: Optional[str] = None, body_pin: Optional[str] = None) -> None:
    expected = os.getenv("ADMIN_PIN", "").strip() or "1234"
    provided = (x_admin_pin or body_pin or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="PIN Admin tidak valid. Silakan login ulang.")


class AdminLoginPayload(BaseModel):
    admin_pin: str


@router.post("/admin-login")
def admin_login(payload: AdminLoginPayload):
    """Memverifikasi PIN Admin untuk membuka halaman Setup Wizard."""
    _require_admin_pin(body_pin=payload.admin_pin)
    return {"ok": True, "message": "Login admin berhasil."}


@router.get("/status")
def get_setup_status():
    """Mengembalikan status apakah variabel env sudah terisi (tanpa membocorkan nilainya)."""
    status_map = {key: bool(os.getenv(key, "").strip()) for key in ALLOWED_ENV_KEYS}
    sb_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    sb_ref = ""
    if sb_url:
        try:
            host = sb_url.split("://", 1)[-1].split("/", 1)[0]
            sb_ref = host.split(".")[0] if host else ""
        except Exception:
            sb_ref = ""
    return {
        "is_vercel": _is_vercel_runtime(),
        "can_save_local": not _is_vercel_runtime(),
        "configured": status_map,
        "active_supabase_url": sb_url,
        "active_supabase_ref": sb_ref,
        "active_ussc_url": os.getenv("USSC_SUPABASE_URL", "").strip().rstrip("/"),
    }


@router.post("/test-connections")
def test_connections(payload: SetupEnvPayload):
    """Menguji koneksi Gemini API, Supabase Utama, dan Supabase USSC (opsional)."""
    vals = payload.values or {}
    results: Dict[str, Dict[str, Any]] = {}

    # 1. Test Gemini API Key
    gemini_key = (vals.get("GEMINI_API_KEY") or "").strip()
    if not gemini_key:
        results["gemini"] = {"ok": False, "message": "GEMINI_API_KEY belum diisi."}
    else:
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    params={"key": gemini_key, "pageSize": "1"},
                )
            if r.status_code == 200:
                results["gemini"] = {"ok": True, "message": "Gemini API Key valid dan aktif."}
            else:
                results["gemini"] = {
                    "ok": False,
                    "message": f"Gemini menolak key (HTTP {r.status_code}).",
                }
        except Exception as err:
            results["gemini"] = {"ok": False, "message": f"Gagal terhubung ke Gemini: {err}"}

    # 2. Test Supabase Utama
    sb_url = (vals.get("SUPABASE_URL") or "").strip().rstrip("/")
    sb_service = (vals.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not sb_url or not sb_service:
        results["supabase"] = {
            "ok": False,
            "message": "SUPABASE_URL dan SUPABASE_SERVICE_ROLE_KEY wajib diisi.",
        }
    else:
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{sb_url}/rest/v1/posts",
                    params={"select": "id", "limit": "1"},
                    headers={
                        "apikey": sb_service,
                        "Authorization": f"Bearer {sb_service}",
                    },
                )
            if r.status_code == 200:
                results["supabase"] = {"ok": True, "message": "Supabase utama terhubung (tabel posts terbaca)."}
            else:
                results["supabase"] = {
                    "ok": False,
                    "message": f"Supabase merespons HTTP {r.status_code}: {r.text[:140]}",
                }
        except Exception as err:
            results["supabase"] = {"ok": False, "message": f"Gagal terhubung ke Supabase: {err}"}

    # 3. Test Supabase USSC (Opsional)
    ussc_url = (vals.get("USSC_SUPABASE_URL") or "").strip().rstrip("/")
    ussc_key = (vals.get("USSC_SUPABASE_KEY") or "").strip()
    if ussc_url and ussc_key:
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{ussc_url}/rest/v1/ussc_flood_data",
                    params={"select": "id", "limit": "1"},
                    headers={"apikey": ussc_key},
                )
            if r.status_code == 200:
                results["ussc"] = {"ok": True, "message": "Sensor USSC Supabase terhubung."}
            else:
                results["ussc"] = {
                    "ok": False,
                    "message": f"USSC merespons HTTP {r.status_code}.",
                }
        except Exception as err:
            results["ussc"] = {"ok": False, "message": f"Gagal terhubung ke USSC: {err}"}
    else:
        results["ussc"] = {"ok": True, "message": "Opsional — tidak diisi (memakai Open-Meteo & BMKG)."}

    return {"results": results}


@router.post("/save-local")
def save_local_env(
    payload: SetupEnvPayload,
    request: Request,
    x_admin_pin: Optional[str] = Header(default=None),
):
    """Menulis file backend/.env saat dijalankan secara lokal (diblokir di Vercel / non-localhost)."""
    _require_admin_pin(x_admin_pin)
    if _is_vercel_runtime():
        raise HTTPException(
            status_code=403,
            detail="Penulisan file .env tidak tersedia di Vercel. Gunakan Copy/Download .env atau Push ke Vercel API.",
        )

    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(
            status_code=403,
            detail="Simpan lokal hanya diizinkan dari localhost (127.0.0.1).",
        )

    existing_map: Dict[str, str] = {}
    if ENV_FILE_PATH.exists():
        for line in ENV_FILE_PATH.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            existing_map[k.strip()] = v

    incoming = payload.values or {}
    for key in ALLOWED_ENV_KEYS:
        if key in incoming:
            val = str(incoming[key]).strip()
            if val:
                existing_map[key] = val

    # Pastikan nilai default standar tetap terjaga bila belum ada
    existing_map.setdefault("HOST", "0.0.0.0")
    existing_map.setdefault("PORT", "8000")
    existing_map.setdefault("GEMINI_MODEL", "gemini-flash-lite-latest")
    existing_map.setdefault("ENVIRONMENT", "development")

    ordered_lines: List[str] = []
    seen = set()
    for key in ALLOWED_ENV_KEYS:
        if key in existing_map:
            ordered_lines.append(f"{key}={existing_map[key]}")
            seen.add(key)
    for k, v in existing_map.items():
        if k not in seen:
            ordered_lines.append(f"{k}={v}")

    ENV_FILE_PATH.write_text("\n".join(ordered_lines) + "\n", encoding="utf-8")
    return {
        "success": True,
        "path": str(ENV_FILE_PATH),
        "message": "backend/.env berhasil diperbarui. Restart server uvicorn agar nilai baru aktif.",
    }


@router.post("/push-vercel")
def push_env_to_vercel(
    payload: PushVercelPayload,
    x_admin_pin: Optional[str] = Header(default=None),
):
    """Mengirim Environment Variables langsung ke project Vercel client menggunakan Vercel REST API."""
    _require_admin_pin(x_admin_pin)
    token = (payload.vercel_token or "").strip()
    project_id = (payload.project_id or "").strip()
    team_id = (payload.team_id or "").strip()

    if not token or not project_id:
        raise HTTPException(status_code=400, detail="Vercel API Token dan Project ID/Name wajib diisi.")

    env_items = []
    for key in ALLOWED_ENV_KEYS:
        val = (payload.values.get(key) or "").strip()
        if val:
            env_items.append(
                {
                    "key": key,
                    "value": val,
                    "type": "encrypted",
                    "target": ["production", "preview", "development"],
                }
            )

    if not env_items:
        raise HTTPException(status_code=400, detail="Belum ada variabel environment yang diisi.")

    params = {"upsert": "true"}
    if team_id:
        params["teamId"] = team_id

    try:
        with httpx.Client(timeout=15.0) as client:
            r = client.post(
                f"https://api.vercel.com/v10/projects/{project_id}/env",
                params=params,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json=env_items,
            )
        if r.status_code >= 400:
            raise HTTPException(
                status_code=r.status_code,
                detail=f"Vercel API error ({r.status_code}): {r.text[:250]}",
            )
        return {
            "success": True,
            "count": len(env_items),
            "message": f"{len(env_items)} Environment Variables berhasil dikirim ke Vercel! Silakan klik Redeploy di dashboard Vercel.",
        }
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"Gagal menghubungi Vercel API: {err}") from err


class PostUrlItem(BaseModel):
    id: int
    external_url: str


class UpdatePostsPayload(BaseModel):
    admin_pin: Optional[str] = ""
    posts: List[PostUrlItem]


@router.get("/posts")
def get_setup_posts():
    """Membaca daftar Pos 1-6 dan external_url-nya dari Supabase."""
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            return {"configured": False, "posts": []}

        rows = supabase_service._request(
            "GET",
            "posts",
            params={"select": "id,name,external_url", "order": "id.asc"},
        ) or []
        return {"configured": True, "posts": rows}
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal memuat daftar pos: {err}") from err


@router.post("/posts")
def update_setup_posts(
    payload: UpdatePostsPayload,
    x_admin_pin: Optional[str] = Header(default=None),
):
    """Memperbarui external_url Pos 1-6 di Supabase dari halaman Setup Wizard."""
    _require_admin_pin(x_admin_pin, payload.admin_pin)
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            raise HTTPException(status_code=503, detail="Supabase belum dikonfigurasi.")

        updated = 0
        for item in payload.posts:
            clean_url = (item.external_url or "").strip()
            if not clean_url:
                continue
            if clean_url.lower().startswith("http://") and not (
                clean_url.lower().startswith("http://localhost")
                or clean_url.lower().startswith("http://127.0.0.1")
            ):
                clean_url = "https://" + clean_url[7:]
            elif not clean_url.lower().startswith(("http://", "https://")):
                clean_url = "https://" + clean_url.lstrip("/")
            supabase_service._request(
                "PATCH",
                "posts",
                params={"id": f"eq.{int(item.id)}"},
                json_body={"external_url": clean_url},
            )
            updated += 1

        return {"success": True, "updated": updated, "message": f"{updated} URL Web Pos berhasil disimpan ke Supabase!"}
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal memperbarui URL pos: {err}") from err



class CancelQuestPayload(BaseModel):
    admin_pin: Optional[str] = ""
    visitor_id: int
    post_id: Optional[int] = None


@router.get("/visitors-progress")
def get_admin_visitors_progress(x_admin_pin: Optional[str] = Header(default=None)):
    """Melihat daftar pengunjung terbaru beserta status quest Pos 1-6 (untuk fitur Cancel Quest Admin)."""
    _require_admin_pin(x_admin_pin)
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            return {"configured": False, "visitors": []}
        return {"configured": True, "visitors": supabase_service.list_visitors_with_progress(limit=35)}
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal memuat daftar pengunjung: {err}") from err


@router.post("/quest/cancel")
def cancel_admin_quest(
    payload: CancelQuestPayload,
    x_admin_pin: Optional[str] = Header(default=None),
):
    """Membatalkan / mereset status quest pos tertentu (atau seluruh pos) milik seorang pengunjung."""
    _require_admin_pin(x_admin_pin, payload.admin_pin)
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            raise HTTPException(status_code=503, detail="Supabase belum dikonfigurasi.")

        res = supabase_service.cancel_visitor_quest(payload.visitor_id, payload.post_id)
        msg = (
            f"Status Pos {payload.post_id} untuk Visitor #{payload.visitor_id} berhasil dibatalkan!"
            if payload.post_id
            else f"Seluruh quest Visitor #{payload.visitor_id} berhasil di-reset!"
        )
        return {"success": True, "message": msg, **res}
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal membatalkan quest: {err}") from err


@router.post("/quest/complete")
def complete_admin_quest(
    payload: CancelQuestPayload,
    x_admin_pin: Optional[str] = Header(default=None),
):
    """Menandai pos tertentu sebagai selesai (completed) secara manual oleh admin."""
    _require_admin_pin(x_admin_pin, payload.admin_pin)
    if not payload.post_id or int(payload.post_id) < 1 or int(payload.post_id) > 6:
        raise HTTPException(status_code=400, detail="post_id (1-6) wajib diisi.")

    try:
        import time as _time
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            raise HTTPException(status_code=503, detail="Supabase belum dikonfigurasi.")

        vid = int(payload.visitor_id)
        pid = int(payload.post_id)
        supabase_service.upsert_checkin(vid, pid, "manual")
        supabase_service.insert_pos_event(
            post_id=pid,
            visitor_id=vid,
            event_id=f"admin-{pid}-{vid}-{int(_time.time())}",
            event_type="completed",
            score=100,
            payload={"source": "admin_dashboard"},
        )
        return {
            "success": True,
            "visitor_id": vid,
            "post_id": pid,
            "message": f"Pos {pid} untuk Visitor #{vid} berhasil ditandai selesai!",
        }
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal menandai pos selesai: {err}") from err


class PixoraConfigPayload(BaseModel):
    config: Dict[str, Any]


@router.get("/pixora-config")
def get_pixora_config(x_admin_pin: Optional[str] = Header(default=None)):
    """Membaca konfigurasi AI & Drive Pixora (Pos 1) dari kolom posts.config di Supabase."""
    _require_admin_pin(x_admin_pin)
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            return {"configured": False, "needs_migration": False, "config": {}}

        try:
            rows = supabase_service._request(
                "GET",
                "posts",
                params={"id": "eq.1", "select": "id,config", "limit": "1"},
            ) or []
            cfg = (rows[0].get("config") if rows else None) or {}
            return {"configured": True, "needs_migration": False, "config": cfg}
        except Exception as db_err:
            if "config" in str(db_err).lower():
                return {"configured": True, "needs_migration": True, "config": {}}
            raise
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal memuat konfigurasi Pixora: {err}") from err


@router.post("/pixora-config")
def update_pixora_config(
    payload: PixoraConfigPayload,
    x_admin_pin: Optional[str] = Header(default=None),
):
    """Menyimpan konfigurasi AI & Drive Pixora (Pos 1) ke posts.config agar dibaca via /api/pos/bootstrap."""
    _require_admin_pin(x_admin_pin)
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if not supabase_service.is_configured():
            raise HTTPException(status_code=503, detail="Supabase belum dikonfigurasi.")

        clean_cfg: Dict[str, Any] = {}
        for k, v in (payload.config or {}).items():
            key = str(k).strip()
            if not key:
                continue
            clean_cfg[key] = v.strip() if isinstance(v, str) else v

        try:
            supabase_service._request(
                "PATCH",
                "posts",
                params={"id": "eq.1"},
                json_body={"config": clean_cfg},
            )
        except Exception as db_err:
            if "config" in str(db_err).lower():
                raise HTTPException(
                    status_code=400,
                    detail="Kolom 'config' belum ada di tabel posts. Jalankan di SQL Editor Supabase: ALTER TABLE public.posts ADD COLUMN IF NOT EXISTS config jsonb DEFAULT '{}'::jsonb;",
                ) from db_err
            raise

        return {
            "success": True,
            "message": "Konfigurasi Pixora (Pos 1) berhasil disimpan ke Supabase! Pixora otomatis membacanya lewat /api/pos/bootstrap.",
        }
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Gagal menyimpan konfigurasi Pixora: {err}") from err

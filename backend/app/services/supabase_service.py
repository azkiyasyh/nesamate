import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _parse_iso_utc(ts_str: Optional[str]):
    if not ts_str:
        return None
    from datetime import datetime, timezone
    import re

    s = str(ts_str).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Normalisasi panjang mikrodetik agar kompatibel dengan Python 3.10 fromisoformat
    m = re.match(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})\.(\d+)(.*)$", s)
    if m:
        frac = (m.group(2) + "000000")[:6]
        s = f"{m.group(1)}.{frac}{m.group(3)}"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


class SupabaseService:
    """Klien REST Supabase (service_role) + penandatangan JWT & SHA-256 API key pos."""

    def __init__(self):
        self.url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
        self.service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        self.jwt_secret = os.getenv("POS_JWT_SECRET", "").strip()
        self._client = httpx.Client(timeout=10.0)

    def is_configured(self) -> bool:
        return bool(self.url and self.service_key)

    def is_jwt_configured(self) -> bool:
        return bool(self.jwt_secret)

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        table: str,
        params: Optional[Dict[str, str]] = None,
        json_body: Optional[Any] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")

        endpoint = f"{self.url}/rest/v1/{table}"
        resp = self._client.request(
            method=method,
            url=endpoint,
            params=params,
            json=json_body,
            headers=self._headers(extra_headers),
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Supabase error {resp.status_code}: {resp.text}")
        if not resp.text:
            return None
        return resp.json()

    # ------------------------------------------------------------------
    # Keamanan: SHA-256 API Key & JWT 5 Menit
    # ------------------------------------------------------------------

    @staticmethod
    def hash_api_key(raw_key: str) -> str:
        return hashlib.sha256((raw_key or "").strip().encode("utf-8")).hexdigest()

    def create_pos_token(
        self,
        visitor_id: int,
        post_id: int,
        ttl_seconds: int = 300,
        email: Optional[str] = None,
    ) -> str:
        if not self.jwt_secret:
            raise RuntimeError("POS_JWT_SECRET belum diset.")

        now = int(time.time())
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "visitor_id": int(visitor_id),
            "post_id": int(post_id),
            "iat": now,
            "exp": now + int(ttl_seconds),
        }
        if email:
            payload["email"] = email.strip().lower()
        h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        sig = hmac.new(self.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"

    def verify_pos_token(self, token: str) -> Dict[str, Any]:
        if not self.jwt_secret:
            raise RuntimeError("POS_JWT_SECRET belum diset.")
        parts = (token or "").strip().split(".")
        if len(parts) != 3:
            raise ValueError("Format token tidak valid.")

        h_b64, p_b64, sig_b64 = parts
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        expected_sig = hmac.new(self.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        try:
            actual_sig = _b64url_decode(sig_b64)
        except Exception as err:
            raise ValueError("Tanda tangan token rusak.") from err

        if not hmac.compare_digest(expected_sig, actual_sig):
            raise ValueError("Tanda tangan token tidak cocok.")

        try:
            payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        except Exception as err:
            raise ValueError("Payload token rusak.") from err

        exp = payload.get("exp")
        if not isinstance(exp, (int, float)) or int(time.time()) > int(exp):
            raise ValueError("Token sudah kedaluwarsa.")

        return payload

    # ------------------------------------------------------------------
    # Operasi Tabel Pusat
    # ------------------------------------------------------------------

    def create_visitor(self, display_name: Optional[str] = None) -> Dict[str, Any]:
        rows = self._request(
            "POST",
            "visitors",
            json_body={"display_name": display_name},
            extra_headers={"Prefer": "return=representation"},
        )
        return rows[0]

    def get_visitor(self, visitor_id: int) -> Optional[Dict[str, Any]]:
        rows = self._request(
            "GET",
            "visitors",
            params={"id": f"eq.{int(visitor_id)}", "select": "id,display_name,created_at", "limit": "1"},
        )
        return rows[0] if rows else None

    def update_visitor_display_name(self, visitor_id: int, display_name: str) -> Optional[Dict[str, Any]]:
        rows = self._request(
            "PATCH",
            "visitors",
            params={"id": f"eq.{int(visitor_id)}"},
            json_body={"display_name": display_name.strip()[:60]},
            extra_headers={"Prefer": "return=representation"},
        )
        return rows[0] if rows else None

    def get_post(self, post_id: int) -> Optional[Dict[str, Any]]:
        rows = self._request(
            "GET",
            "posts",
            params={"id": f"eq.{int(post_id)}", "select": "*", "limit": "1"},
        )
        return rows[0] if rows else None

    def get_post_secret(self, post_id: int) -> Optional[Dict[str, Any]]:
        rows = self._request(
            "GET",
            "post_secrets",
            params={"post_id": f"eq.{int(post_id)}", "select": "post_id,api_key_hash,qr_token", "limit": "1"},
        )
        return rows[0] if rows else None

    def get_post_secret_by_key_hash(self, api_key_hash: str) -> Optional[Dict[str, Any]]:
        rows = self._request(
            "GET",
            "post_secrets",
            params={"api_key_hash": f"eq.{api_key_hash}", "select": "post_id,api_key_hash", "limit": "1"},
        )
        return rows[0] if rows else None

    def upsert_checkin(self, visitor_id: int, post_id: int, method: str) -> Dict[str, Any]:
        from datetime import datetime, timezone

        rows = self._request(
            "POST",
            "checkins",
            params={"on_conflict": "visitor_id,post_id"},
            json_body={
                "visitor_id": int(visitor_id),
                "post_id": int(post_id),
                "method": method,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0]

    def get_checkin(self, visitor_id: int, post_id: int) -> Optional[Dict[str, Any]]:
        rows = self._request(
            "GET",
            "checkins",
            params={
                "visitor_id": f"eq.{int(visitor_id)}",
                "post_id": f"eq.{int(post_id)}",
                "select": "id,visitor_id,post_id,method,created_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def insert_pos_event(
        self,
        post_id: int,
        visitor_id: int,
        event_id: str,
        event_type: str,
        score: Optional[float] = None,
        duration_s: Optional[int] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "post_id": int(post_id),
            "visitor_id": int(visitor_id),
            "event_id": event_id,
            "event_type": event_type,
        }
        if score is not None:
            body["score"] = score
        if duration_s is not None:
            body["duration_s"] = int(duration_s)
        if payload is not None:
            body["payload"] = payload

        rows: List[Dict[str, Any]] = self._request(
            "POST",
            "pos_events",
            params={"on_conflict": "post_id,event_id"},
            json_body=body,
            extra_headers={"Prefer": "resolution=ignore-duplicates,return=representation"},
        )
        return {"inserted": len(rows) > 0, "event": rows[0] if rows else None}

    def get_visitor_pos_quest_status(self, visitor_id: int, post_id: int) -> Dict[str, Any]:
        """Mengembalikan status mulai/selesai quest visitor pada satu pos dari pos_events."""
        rows = self._request(
            "GET",
            "pos_events",
            params={
                "visitor_id": f"eq.{int(visitor_id)}",
                "post_id": f"eq.{int(post_id)}",
                "select": "event_id,event_type,score,duration_s,payload,created_at",
                "order": "created_at.asc",
            },
        ) or []

        started_row = next((r for r in rows if r.get("event_type") == "started"), None)
        completed_row = next((r for r in rows if r.get("event_type") == "completed"), None)
        started_payload = started_row.get("payload") if started_row else None
        if not isinstance(started_payload, dict):
            started_payload = {}
        started_session_id = started_payload.get("session_id")
        return {
            "has_started": bool(started_row or completed_row),
            "has_completed": bool(completed_row),
            "started_at": started_row.get("created_at") if started_row else None,
            "session_id": started_session_id,
            "started_session_id": started_session_id,
            "started_payload": started_payload if started_row else None,
            "completed_at": completed_row.get("created_at") if completed_row else None,
            "completed_score": completed_row.get("score") if completed_row else None,
            "completed_duration_s": completed_row.get("duration_s") if completed_row else None,
        }

    def upsert_live_location(self, visitor_id: int, lat: float, lng: float) -> Dict[str, Any]:
        from datetime import datetime, timezone

        rows = self._request(
            "POST",
            "live_locations",
            params={"on_conflict": "visitor_id"},
            json_body={
                "visitor_id": int(visitor_id),
                "lat": float(lat),
                "lng": float(lng),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0]

    def start_jogging_session(self, visitor_id: int) -> Dict[str, Any]:
        rows = self._request(
            "POST",
            "jogging_sessions",
            json_body={"visitor_id": int(visitor_id)},
            extra_headers={"Prefer": "return=representation"},
        )
        return rows[0]

    def finish_jogging_session(
        self, session_id: int, distance_m: float, route: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        from datetime import datetime, timezone

        body: Dict[str, Any] = {
            "ended_at": datetime.now(timezone.utc).isoformat(),
            "distance_m": float(distance_m),
        }
        if route is not None:
            body["route"] = route

        rows = self._request(
            "PATCH",
            "jogging_sessions",
            params={"id": f"eq.{int(session_id)}"},
            json_body=body,
            extra_headers={"Prefer": "return=representation"},
        )
        if not rows:
            raise ValueError("Sesi jogging tidak ditemukan.")
        return rows[0]

    def insert_feedback(
        self, visitor_id: int, post_id: int, rating: int, comment: Optional[str] = None
    ) -> Dict[str, Any]:
        rows = self._request(
            "POST",
            "feedback",
            json_body={
                "visitor_id": int(visitor_id),
                "post_id": int(post_id),
                "rating": int(rating),
                "comment": comment,
            },
            extra_headers={"Prefer": "return=representation"},
        )
        return rows[0]

    # ------------------------------------------------------------------
    # Supabase Auth Admin (Cek Email & Daftar Akun Gmail)
    # ------------------------------------------------------------------

    def find_auth_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")
        clean_email = (email or "").strip().lower()
        resp = self._client.get(
            f"{self.url}/auth/v1/admin/users",
            params={"page": "1", "per_page": "50", "filter": clean_email},
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Supabase Auth error {resp.status_code}: {resp.text}")
        users = (resp.json() or {}).get("users") or []
        for u in users:
            if (u.get("email") or "").strip().lower() == clean_email:
                return u
        return None

    def create_auth_user(
        self,
        email: str,
        password: str,
        nickname: str,
        visitor_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")
        clean_email = (email or "").strip().lower()
        clean_nick = (nickname or "").strip()
        meta: Dict[str, Any] = {
            "nickname": clean_nick,
            "full_name": clean_nick,
            "nickname_customized": True,
        }
        if visitor_id is not None:
            meta["visitor_id"] = int(visitor_id)
        resp = self._client.post(
            f"{self.url}/auth/v1/admin/users",
            json={
                "email": clean_email,
                "password": password,
                "email_confirm": True,
                "user_metadata": meta,
            },
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Gagal mendaftar akun ({resp.status_code}): {resp.text}")
        return resp.json()

    def update_auth_user_metadata(self, user_id: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")
        resp = self._client.put(
            f"{self.url}/auth/v1/admin/users/{user_id}",
            json={"user_metadata": metadata},
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Gagal memperbarui metadata user ({resp.status_code}): {resp.text}")
        return resp.json()

    def get_visitor_progress(self, visitor_id: int) -> Dict[str, Any]:
        vid = int(visitor_id)
        checkins = self._request(
            "GET",
            "checkins",
            params={"visitor_id": f"eq.{vid}", "select": "post_id", "order": "id.desc"},
        ) or []
        events = self._request(
            "GET",
            "pos_events",
            params={"visitor_id": f"eq.{vid}", "event_type": "eq.completed", "select": "post_id"},
        ) or []
        checked_in_posts = sorted({int(r["post_id"]) for r in checkins if r.get("post_id") is not None})
        completed_posts = sorted({int(r["post_id"]) for r in events if r.get("post_id") is not None})
        last_post_id = int(checkins[0]["post_id"]) if checkins and checkins[0].get("post_id") is not None else None
        return {
            "visitor_id": vid,
            "checked_in_posts": checked_in_posts,
            "completed_posts": completed_posts,
            "last_post_id": last_post_id,
        }

    def list_visitors_with_progress(self, limit: int = 35) -> List[Dict[str, Any]]:
        visitors = self._request(
            "GET",
            "visitors",
            params={"select": "id,display_name,created_at", "order": "id.desc", "limit": str(int(limit))},
        ) or []
        if not visitors:
            return []

        vid_list = [int(v["id"]) for v in visitors if v.get("id") is not None]
        vid_filter = f"in.({','.join(str(x) for x in vid_list)})"

        checkins = self._request(
            "GET",
            "checkins",
            params={"visitor_id": vid_filter, "select": "visitor_id,post_id"},
        ) or []
        events = self._request(
            "GET",
            "pos_events",
            params={"visitor_id": vid_filter, "event_type": "eq.completed", "select": "visitor_id,post_id"},
        ) or []

        chk_map: Dict[int, set] = {}
        for r in checkins:
            if r.get("visitor_id") is not None and r.get("post_id") is not None:
                chk_map.setdefault(int(r["visitor_id"]), set()).add(int(r["post_id"]))

        done_map: Dict[int, set] = {}
        for r in events:
            if r.get("visitor_id") is not None and r.get("post_id") is not None:
                done_map.setdefault(int(r["visitor_id"]), set()).add(int(r["post_id"]))

        out = []
        for v in visitors:
            vid = int(v["id"])
            out.append(
                {
                    "visitor_id": vid,
                    "display_name": v.get("display_name") or f"Pengunjung #{vid}",
                    "created_at": v.get("created_at"),
                    "checked_in_posts": sorted(chk_map.get(vid, set())),
                    "completed_posts": sorted(done_map.get(vid, set())),
                }
            )
        return out

    def cancel_visitor_quest(self, visitor_id: int, post_id: Optional[int] = None) -> Dict[str, Any]:
        vid = int(visitor_id)
        params: Dict[str, str] = {"visitor_id": f"eq.{vid}"}
        if post_id is not None:
            params["post_id"] = f"eq.{int(post_id)}"

        self._request("DELETE", "pos_events", params=params)
        self._request("DELETE", "checkins", params=params)
        return {
            "visitor_id": vid,
            "post_id": int(post_id) if post_id is not None else None,
            "cancelled": True,
        }

    def get_park_and_posts_occupancy(self, active_window_minutes: int = 20) -> Dict[str, Any]:
        """
        Hitung statistik keramaian kawasan & tiap pos (Pos 1-6) secara akurat:
        - playing_now: pengunjung yang check-in / event 'started' dalam X menit terakhir & belum 'completed' setelahnya di pos tsb
        - visits_today: total pengunjung unik di pos tsb hari ini (sejak 00:00 WIB)
        - completed_today: total pengunjung unik yang menuntaskan misi pos tsb hari ini (sejak 00:00 WIB)
        - active_visitors_in_park: pengunjung aktif di kawasan dalam 15 menit terakhir (GPS / check-in / event pos)
        - total_visitors_today: total pengunjung unik di kawasan hari ini (sejak 00:00 WIB)
        """
        from datetime import datetime, timezone, timedelta

        wib_tz = timezone(timedelta(hours=7))
        now_utc = datetime.now(timezone.utc)
        now_wib = now_utc.astimezone(wib_tz)

        start_of_day_wib = now_wib.replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_day_utc = start_of_day_wib.astimezone(timezone.utc)
        active_cutoff_utc = now_utc - timedelta(minutes=max(1, int(active_window_minutes)))
        park_active_cutoff_utc = now_utc - timedelta(minutes=15)

        query_since_utc = min(start_of_day_utc, active_cutoff_utc).isoformat()

        default_names = {
            1: "Pos 1: Pixora",
            2: "Pos 2: BIOVA",
            3: "Pos 3: Wildex",
            4: "Pos 4: BioSphere",
            5: "Pos 5: Animora",
            6: "Pos 6: SmartPark Vision",
        }

        posts_rows = self._request("GET", "posts", params={"select": "id,name", "order": "id.asc"}) or []
        post_names = dict(default_names)
        for p in posts_rows:
            pid = p.get("id")
            if pid is not None and p.get("name"):
                post_names[int(pid)] = str(p["name"])

        checkins = self._request(
            "GET",
            "checkins",
            params={
                "created_at": f"gte.{query_since_utc}",
                "select": "visitor_id,post_id,created_at",
            },
        ) or []

        events = self._request(
            "GET",
            "pos_events",
            params={
                "created_at": f"gte.{query_since_utc}",
                "select": "visitor_id,post_id,event_type,created_at",
            },
        ) or []

        live_locs = self._request(
            "GET",
            "live_locations",
            params={
                "updated_at": f"gte.{query_since_utc}",
                "select": "visitor_id,updated_at",
            },
        ) or []

        park_active_visitors = set()
        park_today_visitors = set()

        # Struktur per pos
        visits_today_by_post: Dict[int, set] = {pid: set() for pid in range(1, 7)}
        completed_today_by_post: Dict[int, set] = {pid: set() for pid in range(1, 7)}
        latest_start_by_post: Dict[int, Dict[int, Any]] = {pid: {} for pid in range(1, 7)}
        latest_complete_by_post: Dict[int, Dict[int, Any]] = {pid: {} for pid in range(1, 7)}

        for loc in live_locs:
            vid = loc.get("visitor_id")
            ts = _parse_iso_utc(loc.get("updated_at"))
            if vid is None or ts is None:
                continue
            vid_int = int(vid)
            if ts >= start_of_day_utc:
                park_today_visitors.add(vid_int)
            if ts >= park_active_cutoff_utc:
                park_active_visitors.add(vid_int)

        for chk in checkins:
            vid = chk.get("visitor_id")
            pid = chk.get("post_id")
            ts = _parse_iso_utc(chk.get("created_at"))
            if vid is None or pid is None or ts is None:
                continue
            vid_int, pid_int = int(vid), int(pid)
            if ts >= start_of_day_utc:
                park_today_visitors.add(vid_int)
                if pid_int in visits_today_by_post:
                    visits_today_by_post[pid_int].add(vid_int)
            if ts >= park_active_cutoff_utc:
                park_active_visitors.add(vid_int)
            if ts >= active_cutoff_utc and pid_int in latest_start_by_post:
                prev = latest_start_by_post[pid_int].get(vid_int)
                if prev is None or ts > prev:
                    latest_start_by_post[pid_int][vid_int] = ts

        for ev in events:
            vid = ev.get("visitor_id")
            pid = ev.get("post_id")
            etype = (ev.get("event_type") or "").strip().lower()
            ts = _parse_iso_utc(ev.get("created_at"))
            if vid is None or pid is None or ts is None:
                continue
            vid_int, pid_int = int(vid), int(pid)
            if ts >= start_of_day_utc:
                park_today_visitors.add(vid_int)
                if pid_int in visits_today_by_post:
                    visits_today_by_post[pid_int].add(vid_int)
                if etype == "completed" and pid_int in completed_today_by_post:
                    completed_today_by_post[pid_int].add(vid_int)
            if ts >= park_active_cutoff_utc:
                park_active_visitors.add(vid_int)
            if pid_int in latest_start_by_post:
                if etype in ("started", "heartbeat") and ts >= active_cutoff_utc:
                    prev = latest_start_by_post[pid_int].get(vid_int)
                    if prev is None or ts > prev:
                        latest_start_by_post[pid_int][vid_int] = ts
                elif etype == "completed" and ts >= active_cutoff_utc:
                    prev_c = latest_complete_by_post[pid_int].get(vid_int)
                    if prev_c is None or ts > prev_c:
                        latest_complete_by_post[pid_int][vid_int] = ts

        posts_summary = []
        total_playing_now = 0
        for pid in range(1, 7):
            playing_visitors = set()
            for vid_int, start_ts in latest_start_by_post[pid].items():
                comp_ts = latest_complete_by_post[pid].get(vid_int)
                if comp_ts is None or start_ts > comp_ts:
                    playing_visitors.add(vid_int)

            playing_count = len(playing_visitors)
            total_playing_now += playing_count
            visits_today_count = len(visits_today_by_post[pid])
            completed_today_count = len(completed_today_by_post[pid])

            if playing_count >= 7:
                crowd_label, crowd_tone = "Ramai", "warn"
            elif playing_count >= 3:
                crowd_label, crowd_tone = "Normal", "moderate"
            else:
                crowd_label, crowd_tone = "Lowong", "good"

            posts_summary.append(
                {
                    "post_id": pid,
                    "name": post_names.get(pid, f"Pos {pid}"),
                    "playing_now": playing_count,
                    "visits_today": visits_today_count,
                    "completed_today": completed_today_count,
                    "crowd_label": crowd_label,
                    "crowd_tone": crowd_tone,
                }
            )

        return {
            "updated_at": now_wib.strftime("%H:%M WIB"),
            "active_window_minutes": int(active_window_minutes),
            "active_visitors_in_park": len(park_active_visitors),
            "total_playing_in_posts_now": total_playing_now,
            "total_visitors_today": len(park_today_visitors),
            "posts": posts_summary,
        }

    def get_auth_user_by_access_token(self, access_token: str) -> Optional[Dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")
        resp = self._client.get(
            f"{self.url}/auth/v1/user",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {(access_token or '').strip()}",
            },
        )
        if resp.status_code >= 400:
            return None
        return resp.json()

    def get_auth_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")
        resp = self._client.get(
            f"{self.url}/auth/v1/admin/users/{user_id}",
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            return None
        return resp.json()

    def sign_in_auth_user(self, email: str, password: str) -> Dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("SUPABASE_URL atau SUPABASE_SERVICE_ROLE_KEY belum diset.")
        clean_email = (email or "").strip().lower()
        resp = self._client.post(
            f"{self.url}/auth/v1/token",
            params={"grant_type": "password"},
            json={"email": clean_email, "password": password},
            headers=self._headers(),
        )
        if resp.status_code >= 400:
            raise ValueError("Password salah atau akun belum valid.")
        return resp.json()


supabase_service = SupabaseService()

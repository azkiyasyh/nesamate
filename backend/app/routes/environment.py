import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional, Tuple

import httpx
from fastapi import APIRouter, Query

router = APIRouter(prefix="/api/environment", tags=["Environment"])

# Koordinat Pusat Hutan Kampus UNESA Lidah Wetan, Surabaya
HUTAN_LAT = -7.30066
HUTAN_LNG = 112.67123
BMKG_ADM4_LIDAH_WETAN = "35.78.18.1004"

WIB_TZ = timezone(timedelta(hours=7))

# Cache ringan di memori agar respons cepat & hemat kuota API publik
_CACHE: Dict[str, Any] = {
    "data": None,
    "fetched_at": 0.0,
}
CACHE_TTL_SECONDS = 180  # 3 menit
MIN_FORCE_REFRESH_SECONDS = 25


def _map_wmo_weather(code: int, is_day: bool = True) -> Tuple[str, str]:
    """Konversi kode WMO Open-Meteo ke label Bahasa Indonesia & ikon."""
    if code == 0:
        return ("Cerah", "☀️" if is_day else "🌙")
    if code == 1:
        return ("Cerah Berawan", "🌤️" if is_day else "🌙")
    if code == 2:
        return ("Berawan", "⛅" if is_day else "☁️")
    if code == 3:
        return ("Mendung", "☁️")
    if code in (45, 48):
        return ("Berkabut", "🌫️")
    if code in (51, 53, 55):
        return ("Gerimis", "🌦️")
    if code in (61, 63, 80, 81):
        return ("Hujan Ringan", "🌧️")
    if code in (65, 82):
        return ("Hujan Lebat", "🌧️")
    if code in (95, 96, 99):
        return ("Hujan Petir", "⛈️")
    return ("Berawan", "⛅")


def _wind_direction_label(deg: Optional[float]) -> str:
    if deg is None:
        return "-"
    dirs = [
        "Utara",
        "Timur Laut",
        "Timur",
        "Tenggara",
        "Selatan",
        "Barat Daya",
        "Barat",
        "Barat Laut",
    ]
    idx = int((float(deg) + 22.5) // 45) % 8
    return dirs[idx]


def _classify_uv(uv: float) -> Dict[str, str]:
    if uv < 3:
        return {"level": "Rendah", "tone": "good"}
    if uv < 6:
        return {"level": "Sedang", "tone": "moderate"}
    if uv < 8:
        return {"level": "Tinggi", "tone": "warn"}
    if uv < 11:
        return {"level": "Sangat Tinggi", "tone": "alert"}
    return {"level": "Ekstrem", "tone": "alert"}


def _classify_aqi(us_aqi: Optional[int]) -> Dict[str, str]:
    if us_aqi is None:
        return {"label": "Baik", "tone": "good"}
    if us_aqi <= 50:
        return {"label": "Baik & Segar", "tone": "good"}
    if us_aqi <= 100:
        return {"label": "Sedang", "tone": "moderate"}
    if us_aqi <= 150:
        return {"label": "Kurang Sehat (Sensitif)", "tone": "warn"}
    return {"label": "Kurang Sehat", "tone": "alert"}


def _build_nesa_advice(
    temp_c: float,
    feels_c: float,
    humidity: int,
    weather_code: int,
    rain_mm: float,
    rain_prob: int,
    uv_index: float,
    us_aqi: Optional[int],
) -> Tuple[str, str]:
    """Hasilkan status kenyamanan & saran aktivitas kontekstual ala Nesa."""
    if weather_code >= 95:
        return (
            "Waspada Cuaca",
            "Sedang berpotensi hujan petir di sekitar Hutan UNESA. Sebaiknya menepi dulu di gedung terdekat atau gazebo utama dan hindari berteduh tepat di bawah pohon tinggi ya!",
        )
    if weather_code >= 51 or rain_mm > 0.2:
        return (
            "Jalur Basah",
            "Saat ini area hutan diguyur gerimis/hujan. Jalur paving dan tanah tepi danau mungkin agak licin—gunakan alas kaki anti-slip dan siapkan payung ya!",
        )
    if rain_prob >= 70:
        return (
            "Siaga Hujan",
            f"Peluang hujan cukup tinggi ({rain_prob}%). Kamu tetap bisa menjelajah Hutan UNESA, tapi jangan lupa bawa payung dan mulai dari spot terdekat dulu ya!",
        )
    if feels_c >= 35 or uv_index >= 8:
        return (
            "Cukup Terik",
            f"Udara terasa hangat ({round(feels_c)}°C) dengan UV tinggi. Nesa sarankan lewat jalur teduh pepohonan rimbun seperti Zona Rimbun atau tepi danau, dan jangan lupa minum air putih!",
        )
    if us_aqi is not None and us_aqi > 100:
        return (
            "Udara Sedang Pekat",
            "Kualitas udara luar sedang kurang optimal bagi yang sensitif. Berjalan santai di bawah kanopi pepohonan Hutan UNESA tetap nyaman, gunakan masker bila perlu ya!",
        )
    if temp_c <= 28 and humidity <= 82:
        return (
            "Sangat Nyaman",
            "Kondisi udara Hutan UNESA sedang sejuk dan segar! Waktu yang pas banget untuk jalan santai, melihat penangkaran rusa, atau jogging mengelilingi danau.",
        )
    return (
        "Nyaman Dijelajahi",
        "Cuaca di Hutan UNESA mendukung untuk eksplorasi! Teduhnya pepohonan bikin suasana lebih adem—yuk keliling spot favoritmu.",
    )


def _fetch_bmkg_lidah_wetan(client: httpx.Client) -> Optional[Dict[str, Any]]:
    """Ambil prakiraan jam terdekat dari API Publik BMKG untuk Lidah Wetan (opsional)."""
    try:
        resp = client.get(
            "https://api.bmkg.go.id/publik/prakiraan-cuaca",
            params={"adm4": BMKG_ADM4_LIDAH_WETAN},
            headers={"User-Agent": "NesaMate/2.0 (UNESA Virtual Tour Guide)"},
        )
        if resp.status_code != 200:
            return None
        payload = resp.json()
        data_list = payload.get("data") or []
        if not data_list:
            return None
        cuaca_groups = data_list[0].get("cuaca") or []
        flat_items = [item for group in cuaca_groups if isinstance(group, list) for item in group]
        if not flat_items:
            return None

        now_utc = datetime.now(timezone.utc)
        best_item = None
        best_diff = None
        for item in flat_items:
            utc_str = item.get("utc_datetime")
            if not utc_str:
                continue
            try:
                dt = datetime.strptime(utc_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                diff = abs((dt - now_utc).total_seconds())
                if best_diff is None or diff < best_diff:
                    best_diff = diff
                    best_item = item
            except ValueError:
                continue

        if not best_item:
            best_item = flat_items[0]

        return {
            "weather_desc": best_item.get("weather_desc"),
            "t": best_item.get("t"),
            "hu": best_item.get("hu"),
            "ws": best_item.get("ws"),
            "wd": best_item.get("wd"),
        }
    except Exception:
        return None


_CROWD_CACHE: Dict[str, Any] = {
    "data": None,
    "fetched_at": 0.0,
}
CROWD_CACHE_TTL_SECONDS = 20


def _get_crowd_snapshot(force: bool = False) -> Dict[str, Any]:
    now_ts = time.time()
    cached = _CROWD_CACHE.get("data")
    if cached is not None and not force and (now_ts - float(_CROWD_CACHE.get("fetched_at") or 0.0)) < CROWD_CACHE_TTL_SECONDS:
        return cached
    try:
        try:
            from backend.app.services.supabase_service import supabase_service
        except ImportError:
            from app.services.supabase_service import supabase_service

        if supabase_service.is_configured():
            data = supabase_service.get_park_and_posts_occupancy(active_window_minutes=20)
            _CROWD_CACHE["data"] = data
            _CROWD_CACHE["fetched_at"] = now_ts
            return data
    except Exception:
        if cached is not None:
            return cached

    default_posts = [
        {"post_id": 1, "name": "Pos 1: Pixora", "playing_now": 0, "visits_today": 0, "completed_today": 0, "crowd_label": "Lowong", "crowd_tone": "good"},
        {"post_id": 2, "name": "Pos 2: BIOVA", "playing_now": 0, "visits_today": 0, "completed_today": 0, "crowd_label": "Lowong", "crowd_tone": "good"},
        {"post_id": 3, "name": "Pos 3: Wildex", "playing_now": 0, "visits_today": 0, "completed_today": 0, "crowd_label": "Lowong", "crowd_tone": "good"},
        {"post_id": 4, "name": "Pos 4: BioSphere", "playing_now": 0, "visits_today": 0, "completed_today": 0, "crowd_label": "Lowong", "crowd_tone": "good"},
        {"post_id": 5, "name": "Pos 5: Animora", "playing_now": 0, "visits_today": 0, "completed_today": 0, "crowd_label": "Lowong", "crowd_tone": "good"},
        {"post_id": 6, "name": "Pos 6: SmartPark Vision", "playing_now": 0, "visits_today": 0, "completed_today": 0, "crowd_label": "Lowong", "crowd_tone": "good"},
    ]
    return {
        "updated_at": datetime.now(WIB_TZ).strftime("%H:%M WIB"),
        "active_window_minutes": 20,
        "active_visitors_in_park": 0,
        "total_playing_in_posts_now": 0,
        "total_visitors_today": 0,
        "posts": default_posts,
    }


@router.get("/realtime")
def get_realtime_environment(refresh: bool = Query(False)):
    now_ts = time.time()
    cached_data = _CACHE.get("data")
    age = now_ts - float(_CACHE.get("fetched_at") or 0.0)

    if cached_data is not None:
        if not refresh and age < CACHE_TTL_SECONDS:
            return {**cached_data, "crowd": _get_crowd_snapshot(force=False)}
        if refresh and age < MIN_FORCE_REFRESH_SECONDS:
            return {**cached_data, "crowd": _get_crowd_snapshot(force=True)}

    now_wib = datetime.now(WIB_TZ)

    try:
        with httpx.Client(timeout=6.0) as client:
            weather_resp = client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": HUTAN_LAT,
                    "longitude": HUTAN_LNG,
                    "current": ",".join(
                        [
                            "temperature_2m",
                            "relative_humidity_2m",
                            "apparent_temperature",
                            "is_day",
                            "precipitation",
                            "rain",
                            "weather_code",
                            "cloud_cover",
                            "wind_speed_10m",
                            "wind_direction_10m",
                            "uv_index",
                        ]
                    ),
                    "hourly": "precipitation_probability,uv_index",
                    "forecast_days": 1,
                    "timezone": "Asia/Jakarta",
                },
            )
            weather_resp.raise_for_status()
            w_json = weather_resp.json()

            aq_json: Dict[str, Any] = {}
            try:
                aq_resp = client.get(
                    "https://air-quality-api.open-meteo.com/v1/air-quality",
                    params={
                        "latitude": HUTAN_LAT,
                        "longitude": HUTAN_LNG,
                        "current": "us_aqi,pm2_5,pm10,uv_index",
                        "timezone": "Asia/Jakarta",
                    },
                )
                if aq_resp.status_code == 200:
                    aq_json = aq_resp.json()
            except Exception:
                aq_json = {}

            bmkg_info = _fetch_bmkg_lidah_wetan(client)

        current = w_json.get("current") or {}
        aq_current = aq_json.get("current") or {}

        temp_c = float(current.get("temperature_2m", 30.0))
        feels_c = float(current.get("apparent_temperature", temp_c + 2.0))
        humidity = int(round(float(current.get("relative_humidity_2m", 72))))
        is_day = bool(current.get("is_day", 1))
        weather_code = int(current.get("weather_code", 1))
        rain_mm = float(current.get("precipitation") or current.get("rain") or 0.0)
        cloud_cover = int(round(float(current.get("cloud_cover", 40))))
        wind_kmh = round(float(current.get("wind_speed_10m", 8.0)), 1)
        wind_deg = current.get("wind_direction_10m")

        # Ambil peluang hujan & UV pada jam WIB saat ini dari data hourly bila tersedia
        rain_prob = 15
        hourly = w_json.get("hourly") or {}
        h_times = hourly.get("time") or []
        h_probs = hourly.get("precipitation_probability") or []
        h_uvs = hourly.get("uv_index") or []
        hour_prefix = now_wib.strftime("%Y-%m-%dT%H:")
        hour_idx = next((i for i, t in enumerate(h_times) if str(t).startswith(hour_prefix)), None)
        if hour_idx is not None and hour_idx < len(h_probs) and h_probs[hour_idx] is not None:
            rain_prob = int(h_probs[hour_idx])

        raw_uv = current.get("uv_index")
        if raw_uv is None:
            raw_uv = aq_current.get("uv_index")
        if raw_uv is None and hour_idx is not None and hour_idx < len(h_uvs):
            raw_uv = h_uvs[hour_idx]
        uv_index = round(float(raw_uv or 0.0), 1)
        if not is_day:
            uv_index = 0.0

        us_aqi_raw = aq_current.get("us_aqi")
        us_aqi = int(round(float(us_aqi_raw))) if us_aqi_raw is not None else 42
        pm2_5_raw = aq_current.get("pm2_5")
        pm2_5 = round(float(pm2_5_raw), 1) if pm2_5_raw is not None else 10.5

        weather_label, weather_icon = _map_wmo_weather(weather_code, is_day=is_day)
        # Perkaya deskripsi cuaca dengan istilah resmi BMKG bila selaras & tersedia
        bmkg_desc = (bmkg_info or {}).get("weather_desc")
        source_label = "Open-Meteo • BMKG Lidah Wetan" if bmkg_info else "Open-Meteo Satelit & Stasiun"

        uv_meta = _classify_uv(uv_index)
        aqi_meta = _classify_aqi(us_aqi)
        comfort_badge, nesa_advice = _build_nesa_advice(
            temp_c=temp_c,
            feels_c=feels_c,
            humidity=humidity,
            weather_code=weather_code,
            rain_mm=rain_mm,
            rain_prob=rain_prob,
            uv_index=uv_index,
            us_aqi=us_aqi,
        )

        # Estimasi mikroklimat di bawah tajuk pohon Hutan UNESA (~1.2°C lebih teduh di siang hari)
        canopy_temp_c = round(temp_c - (1.2 if is_day else 0.4), 1)

        result = {
            "location": "Hutan UNESA Lidah Wetan, Surabaya",
            "coordinates": {"lat": HUTAN_LAT, "lng": HUTAN_LNG},
            "updated_at": now_wib.strftime("%H:%M WIB"),
            "is_day": is_day,
            "is_fallback": False,
            "source": source_label,
            "bmkg_weather_desc": bmkg_desc,
            "weather": {
                "code": weather_code,
                "label": bmkg_desc or weather_label,
                "icon": weather_icon,
                "cloud_cover_pct": cloud_cover,
            },
            "temperature": {
                "current_c": round(temp_c, 1),
                "feels_like_c": round(feels_c, 1),
                "canopy_estimate_c": canopy_temp_c,
            },
            "humidity_pct": humidity,
            "precipitation": {
                "rain_mm": round(rain_mm, 1),
                "probability_pct": rain_prob,
            },
            "wind": {
                "speed_kmh": wind_kmh,
                "direction_deg": wind_deg,
                "direction_label": _wind_direction_label(wind_deg),
            },
            "uv": {
                "index": uv_index,
                "level": uv_meta["level"],
                "tone": uv_meta["tone"],
            },
            "air_quality": {
                "us_aqi": us_aqi,
                "pm2_5": pm2_5,
                "label": aqi_meta["label"],
                "tone": aqi_meta["tone"],
            },
            "comfort_badge": comfort_badge,
            "nesa_advice": nesa_advice,
        }

        _CACHE["data"] = result
        _CACHE["fetched_at"] = now_ts
        return {**result, "crowd": _get_crowd_snapshot(force=refresh)}

    except Exception as exc:
        if cached_data is not None:
            return {**cached_data, "crowd": _get_crowd_snapshot(force=False)}

        is_day_fallback = 6 <= now_wib.hour < 18
        fallback_res = {
            "location": "Hutan UNESA Lidah Wetan, Surabaya",
            "coordinates": {"lat": HUTAN_LAT, "lng": HUTAN_LNG},
            "updated_at": now_wib.strftime("%H:%M WIB"),
            "is_day": is_day_fallback,
            "is_fallback": True,
            "source": "Estimasi Lokal Hutan UNESA (Mode Offline)",
            "bmkg_weather_desc": None,
            "error_hint": str(exc),
            "weather": {
                "code": 1,
                "label": "Cerah Berawan",
                "icon": "🌤️" if is_day_fallback else "🌙",
                "cloud_cover_pct": 35,
            },
            "temperature": {
                "current_c": 30.5 if is_day_fallback else 26.8,
                "feels_like_c": 33.0 if is_day_fallback else 28.5,
                "canopy_estimate_c": 29.3 if is_day_fallback else 26.4,
            },
            "humidity_pct": 70 if is_day_fallback else 82,
            "precipitation": {
                "rain_mm": 0.0,
                "probability_pct": 20,
            },
            "wind": {
                "speed_kmh": 9.5,
                "direction_deg": 90,
                "direction_label": "Timur",
            },
            "uv": {
                "index": 6.0 if is_day_fallback else 0.0,
                "level": "Tinggi" if is_day_fallback else "Rendah",
                "tone": "warn" if is_day_fallback else "good",
            },
            "air_quality": {
                "us_aqi": 45,
                "pm2_5": 11.2,
                "label": "Baik & Segar",
                "tone": "good",
            },
            "comfort_badge": "Nyaman Dijelajahi",
            "nesa_advice": "Suasana Hutan UNESA teduh di bawah pepohonan rimbun. Jangan lupa bawa air minum saat berkeliling ya!",
        }
        return {**fallback_res, "crowd": _get_crowd_snapshot(force=False)}

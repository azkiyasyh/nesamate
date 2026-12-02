import sys
import os
from pathlib import Path

# Setup path agar modul di dalam backend/app/ (models, routes, services) dapat di-import tanpa error di Vercel Linux
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(CURRENT_DIR)
ROOT_DIR = os.path.dirname(BACKEND_DIR)

for p in [CURRENT_DIR, BACKEND_DIR, ROOT_DIR]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

try:
    from backend.app.routes.chat import router as chat_router
    from backend.app.routes.challenge import router as challenge_router
    from backend.app.routes.data import router as data_router
    from backend.app.routes.pos_bridge import router as pos_bridge_router
    from backend.app.routes.tracking import router as tracking_router
    from backend.app.routes.environment import router as environment_router
    from backend.app.routes.setup import router as setup_router
except ImportError:
    from app.routes.chat import router as chat_router
    from app.routes.challenge import router as challenge_router
    from app.routes.data import router as data_router
    from app.routes.pos_bridge import router as pos_bridge_router
    from app.routes.tracking import router as tracking_router
    from app.routes.environment import router as environment_router
    from app.routes.setup import router as setup_router

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"

app = FastAPI(
    title="NesaMate API",
    description="Backend API untuk Nesa AI Virtual Tour Guide Hutan UNESA",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Daftarkan Router API (Semua memiliki prefix /api)
app.include_router(chat_router)
app.include_router(challenge_router)
app.include_router(data_router)
app.include_router(pos_bridge_router)
app.include_router(tracking_router)
app.include_router(environment_router)
app.include_router(setup_router)


@app.get("/api/health")
def health_check():
    try:
        from backend.app.services.gemini import gemini_service
        from backend.app.services.supabase_service import supabase_service
    except ImportError:
        from app.services.gemini import gemini_service
        from app.services.supabase_service import supabase_service
    return {
        "status": "ok",
        "app": "NesaMate",
        "version": "2.0.0",
        "gemini_ready": gemini_service.client is not None,
        "gemini_model": gemini_service.model_name,
        "has_api_key": bool(gemini_service.api_key),
        "init_error": gemini_service.init_error,
        "last_error": gemini_service.last_error,
        "supabase_configured": supabase_service.is_configured(),
        "pos_jwt_configured": supabase_service.is_jwt_configured(),
    }


# Mount frontend statis untuk pengetesan lokal (setelah API router)
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

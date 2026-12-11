"""公共廁所資訊共享平台 — FastAPI 後端。

    cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import errors as pg_errors

from .config import CORS_ORIGINS, UPLOAD_DIR
from .db import pool
from .errors import constraint_error
from .mongo import ensure_indexes
from .routers import auth, favorites, manager, me, meta, photos, reports, reviews, toilets


@asynccontextmanager
async def lifespan(_app: FastAPI):
    pool.open(wait=True, timeout=15)
    ensure_indexes()
    yield
    pool.close()


app = FastAPI(title="公共廁所資訊共享平台 API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 錯誤一律 {"detail": "訊息"}
@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p not in ("body", "query", "path"))
    return JSONResponse({"detail": f"輸入格式錯誤：{where} {first.get('msg', '')}".strip()}, status_code=400)


# 各端點已處理預期中的違反情況；這裡是沒攔到時的保險，避免回 500
@app.exception_handler(pg_errors.UniqueViolation)
async def unique_violation(_request: Request, _exc):
    return JSONResponse({"detail": "資料重複或已被其他人搶先操作"}, status_code=409)


@app.exception_handler(pg_errors.CheckViolation)
@app.exception_handler(pg_errors.ExclusionViolation)
async def constraint_violation(_request: Request, exc):
    status, detail = constraint_error(exc)
    return JSONResponse({"detail": detail}, status_code=status)


@app.exception_handler(pg_errors.IntegrityError)
async def integrity_error(_request: Request, _exc):
    return JSONResponse({"detail": "資料不符合限制條件"}, status_code=400)


@app.exception_handler(pg_errors.DataError)
async def data_error(_request: Request, _exc):
    return JSONResponse({"detail": "資料格式或範圍錯誤"}, status_code=400)


for module in (auth, meta, toilets, reviews, photos, favorites, reports, me, manager):
    app.include_router(module.router)

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/health")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}

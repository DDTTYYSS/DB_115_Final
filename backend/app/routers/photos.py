import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from ..auth import current_account
from ..config import MAX_UPLOAD_BYTES, UPLOAD_DIR
from ..db import tx
from ..sql_common import PHOTO_SELECT

router = APIRouter(tags=["photos"])

ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


@router.post("/toilets/{toilet_id}/photos", status_code=201)
def upload_photo(toilet_id: int, file: UploadFile = File(...), caption: str | None = Form(None),
                 account_id: int = Depends(current_account)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT or not (file.content_type or "").startswith("image/"):
        raise HTTPException(400, "只接受 jpg、png、gif、webp 圖片")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "檔案是空的")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, "圖片不可超過 5MB")
    caption = (caption or "").strip()[:255] or None

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(data)
    try:
        with tx() as conn:
            if conn.execute("SELECT 1 FROM toilet WHERE toilet_id = %s", (toilet_id,)).fetchone() is None:
                raise HTTPException(404, "找不到這間廁所")
            photo_id = conn.execute(
                """
                INSERT INTO photo (toilet_id, uploaded_by, file_url, caption)
                VALUES (%s, %s, %s, %s)
                RETURNING photo_id
                """,
                (toilet_id, account_id, f"/uploads/{path.name}", caption),
            ).fetchone()["photo_id"]
            return conn.execute(PHOTO_SELECT + " WHERE p.photo_id = %s", (photo_id,)).fetchone()
    except Exception:
        path.unlink(missing_ok=True)   # DB 沒寫成功就不留孤兒檔案
        raise


@router.delete("/photos/{photo_id}", status_code=204)
def delete_photo(photo_id: int, account_id: int = Depends(current_account)):
    with tx() as conn:
        # 只允許 Active -> Deleted：因檢舉而 Hidden 的照片維持隱藏，不由上傳者改變狀態
        cur = conn.execute(
            """
            UPDATE photo SET photo_status = 'Deleted'
            WHERE photo_id = %s AND uploaded_by = %s AND photo_status = 'Active'
            """,
            (photo_id, account_id),
        )
        if cur.rowcount == 0:
            row = conn.execute("SELECT photo_status FROM photo WHERE photo_id = %s AND uploaded_by = %s",
                               (photo_id, account_id)).fetchone()
            if row is not None and row["photo_status"] == "Hidden":
                raise HTTPException(409, "此照片已因檢舉被隱藏，無法刪除")
            raise HTTPException(404, "找不到這張照片，或不是您上傳的")
    return Response(status_code=204)

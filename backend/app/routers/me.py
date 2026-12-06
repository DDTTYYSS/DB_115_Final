from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ..auth import account_obj, current_account, hash_password, verify_password
from ..db import tx
from ..sql_common import (PHOTO_WITH_TOILET_SELECT, REVIEW_WITH_TOILET_SELECT, SUMMARY_JOINS, SUMMARY_SELECT,
                          fetch_revisions, review_obj)

router = APIRouter(prefix="/me", tags=["me"])


@router.get("")
def get_me(account_id: int = Depends(current_account)):
    with tx() as conn:
        return account_obj(conn, account_id)


class ProfileIn(BaseModel):
    display_name: str


@router.patch("")
def update_me(body: ProfileIn, account_id: int = Depends(current_account)):
    name = body.display_name.strip()
    if not name or len(name) > 50:
        raise HTTPException(400, "顯示名稱須為 1 到 50 個字")
    with tx() as conn:
        conn.execute("UPDATE user_account SET display_name = %s WHERE account_id = %s",
                     (name, account_id))
        return account_obj(conn, account_id)


class PasswordIn(BaseModel):
    old_password: str
    new_password: str


@router.post("/password", status_code=204)
def change_password(body: PasswordIn, account_id: int = Depends(current_account)):
    if len(body.new_password) < 6:
        raise HTTPException(400, "密碼至少 6 個字元")
    with tx() as conn:
        row = conn.execute("SELECT password_hash FROM user_account WHERE account_id = %s",
                           (account_id,)).fetchone()
        if row is None or not verify_password(body.old_password, row["password_hash"]):
            raise HTTPException(400, "舊密碼錯誤")
        conn.execute("UPDATE user_account SET password_hash = %s WHERE account_id = %s",
                     (hash_password(body.new_password), account_id))
    return Response(status_code=204)


@router.get("/contributions")
def contributions(account_id: int = Depends(current_account)):
    with tx() as conn:
        toilets = conn.execute(
            f"""
            {SUMMARY_SELECT}
            FROM toilet t
            {SUMMARY_JOINS}
            WHERE t.created_by = %s
            ORDER BY t.created_at DESC
            LIMIT 200
            """,
            (account_id,),
        ).fetchall()
        reviews = conn.execute(
            REVIEW_WITH_TOILET_SELECT + """
            WHERE r.account_id = %s AND r.review_status <> 'Deleted'
            ORDER BY r.created_at DESC
            LIMIT 200
            """,
            (account_id,),
        ).fetchall()
        photos = conn.execute(
            PHOTO_WITH_TOILET_SELECT + """
            WHERE p.uploaded_by = %s AND p.photo_status <> 'Deleted'
            ORDER BY p.created_at DESC
            LIMIT 200
            """,
            (account_id,),
        ).fetchall()
        revisions = fetch_revisions(conn, "v.submitted_by = %s", [account_id], limit=200)
    return {"toilets": toilets, "reviews": [review_obj(r) for r in reviews],
            "photos": photos, "revisions": revisions}

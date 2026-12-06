from fastapi import APIRouter, Depends, HTTPException, Response

from ..auth import current_account
from ..db import tx
from ..sql_common import SUMMARY_JOINS, SUMMARY_SELECT

router = APIRouter(tags=["favorites"])


@router.get("/me/favorites")
def list_favorites(account_id: int = Depends(current_account)):
    with tx() as conn:
        rows = conn.execute(
            f"""
            {SUMMARY_SELECT}
            FROM favorite f
            JOIN toilet t ON t.toilet_id = f.toilet_id
            {SUMMARY_JOINS}
            WHERE f.account_id = %s AND t.visibility_status = 'Public'
            ORDER BY f.created_at DESC
            """,
            (account_id,),
        ).fetchall()
    return {"items": rows}


@router.put("/favorites/{toilet_id}", status_code=204)
def add_favorite(toilet_id: int, account_id: int = Depends(current_account)):
    with tx() as conn:
        if conn.execute("SELECT 1 FROM toilet WHERE toilet_id = %s", (toilet_id,)).fetchone() is None:
            raise HTTPException(404, "找不到這間廁所")
        conn.execute(
            """
            INSERT INTO favorite (account_id, toilet_id)
            VALUES (%s, %s)
            ON CONFLICT (account_id, toilet_id) DO NOTHING
            """,
            (account_id, toilet_id),
        )
    return Response(status_code=204)


@router.delete("/favorites/{toilet_id}", status_code=204)
def remove_favorite(toilet_id: int, account_id: int = Depends(current_account)):
    with tx() as conn:
        conn.execute("DELETE FROM favorite WHERE account_id = %s AND toilet_id = %s",
                     (account_id, toilet_id))
    return Response(status_code=204)

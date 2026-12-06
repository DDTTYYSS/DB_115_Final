from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ..auth import current_account
from ..db import tx
from ..sql_common import REVIEW_SELECT, review_obj

router = APIRouter(tags=["reviews"])


class ReviewIn(BaseModel):
    rating: int
    content: str | None = None


@router.put("/toilets/{toilet_id}/review")
def upsert_review(toilet_id: int, body: ReviewIn, account_id: int = Depends(current_account)):
    if not 1 <= body.rating <= 5:
        raise HTTPException(400, "評分須為 1 到 5")
    content = (body.content or "").strip() or None
    with tx() as conn:
        if conn.execute("SELECT 1 FROM toilet WHERE toilet_id = %s", (toilet_id,)).fetchone() is None:
            raise HTTPException(404, "找不到這間廁所")
        # [併行控制] 每人每間一則：UNIQUE (toilet_id, account_id) + ON CONFLICT 做成單一原子敘述，
        # 同一使用者從兩個視窗同時送出也不會產生兩筆。刪除過的評論重新發表時回到 Active。
        review_id = conn.execute(
            """
            INSERT INTO review (toilet_id, account_id, rating, content)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (toilet_id, account_id) DO UPDATE
            SET rating = EXCLUDED.rating,
                content = EXCLUDED.content,
                review_status = CASE WHEN review.review_status = 'Deleted' THEN 'Active'
                                     ELSE review.review_status END,
                updated_at = now()
            RETURNING review_id
            """,
            (toilet_id, account_id, body.rating, content),
        ).fetchone()["review_id"]
        row = conn.execute(REVIEW_SELECT + " WHERE r.review_id = %s", (review_id,)).fetchone()
    return review_obj(row)


@router.delete("/toilets/{toilet_id}/review", status_code=204)
def delete_review(toilet_id: int, account_id: int = Depends(current_account)):
    with tx() as conn:
        # Soft Delete：保留資料，Manager 的回覆因父評論非 Active 而連動不顯示
        cur = conn.execute(
            """
            UPDATE review
            SET review_status = 'Deleted', updated_at = now()
            WHERE toilet_id = %s AND account_id = %s AND review_status <> 'Deleted'
            """,
            (toilet_id, account_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "您在這間廁所沒有評論")
    return Response(status_code=204)

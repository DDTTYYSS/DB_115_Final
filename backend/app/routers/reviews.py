from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ..auth import current_account
from ..db import tx
from ..sql_common import REVIEW_SELECT, review_obj

router = APIRouter(tags=["reviews"])

REVIEW_HIDDEN = "此評論已因檢舉被隱藏，無法刪除或修改"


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
        # 因檢舉而 Hidden 的評論不可修改或重新發表：DO UPDATE ... WHERE 不成立時不更新、
        # RETURNING 沒有列。判斷與更新在同一個敘述內，不會被同時送出的檢舉插隊。
        inserted = conn.execute(
            """
            INSERT INTO review (toilet_id, account_id, rating, content)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (toilet_id, account_id) DO UPDATE
            SET rating = EXCLUDED.rating,
                content = EXCLUDED.content,
                review_status = CASE WHEN review.review_status = 'Deleted' THEN 'Active'
                                     ELSE review.review_status END,
                updated_at = now()
            WHERE review.review_status <> 'Hidden'
            RETURNING review_id
            """,
            (toilet_id, account_id, body.rating, content),
        ).fetchone()
        if inserted is None:
            raise HTTPException(409, REVIEW_HIDDEN)
        row = conn.execute(REVIEW_SELECT + " WHERE r.review_id = %s", (inserted["review_id"],)).fetchone()
    return review_obj(row)


@router.delete("/toilets/{toilet_id}/review", status_code=204)
def delete_review(toilet_id: int, account_id: int = Depends(current_account)):
    with tx() as conn:
        # Soft Delete：保留資料，Manager 的回覆因父評論非 Active 而連動不顯示。
        # 只允許 Active -> Deleted：Hidden 若能改成 Deleted，重新發表時就會回到 Active，繞過檢舉。
        cur = conn.execute(
            """
            UPDATE review
            SET review_status = 'Deleted', updated_at = now()
            WHERE toilet_id = %s AND account_id = %s AND review_status = 'Active'
            """,
            (toilet_id, account_id),
        )
        if cur.rowcount == 0:
            row = conn.execute(
                "SELECT review_status FROM review WHERE toilet_id = %s AND account_id = %s",
                (toilet_id, account_id),
            ).fetchone()
            if row is not None and row["review_status"] == "Hidden":
                raise HTTPException(409, REVIEW_HIDDEN)
            raise HTTPException(404, "您在這間廁所沒有評論")
    return Response(status_code=204)

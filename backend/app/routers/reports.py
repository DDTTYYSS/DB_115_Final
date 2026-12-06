from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from ..auth import current_account
from ..config import REPORT_HIDE_THRESHOLD
from ..db import tx

router = APIRouter(tags=["reports"])

# target_type -> (資料表, 主鍵 = report 上的 FK 欄位, 「可見」條件, 隱藏時的 SET)
# 表名與欄位名皆為程式內常數，不含使用者輸入。
TARGETS = {
    "toilet":       ("toilet",       "toilet_id",       "visibility_status = 'Public'",
                     "visibility_status = 'Hidden'"),
    "review":       ("review",       "review_id",       "review_status = 'Active'",
                     "review_status = 'Hidden'"),
    "photo":        ("photo",        "photo_id",        "photo_status = 'Active'",
                     "photo_status = 'Hidden'"),
    "reply":        ("review_reply", "reply_id",        "reply_status = 'Active'",
                     "reply_status = 'Hidden'"),
    "announcement": ("announcement", "announcement_id", "announcement_status = 'Published'",
                     "announcement_status = 'Archived'"),
}


class ReportIn(BaseModel):
    target_type: str
    target_id: int
    reason: str


@router.post("/reports", status_code=201)
def create_report(body: ReportIn, account_id: int = Depends(current_account)):
    if body.target_type not in TARGETS:
        raise HTTPException(400, "target_type 不合法")
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(400, "請填寫檢舉理由")
    table, key, visible, hide = TARGETS[body.target_type]

    with tx() as conn:
        # [併行控制] 先對目標列 SELECT ... FOR UPDATE。同一目標的檢舉因此被序列化：
        # 後到的 transaction 會等前一個 COMMIT，才 INSERT 與 COUNT，
        # 不會出現「兩人同時各自數到 2、都沒觸發隱藏」的情況。
        target = conn.execute(
            f"SELECT {key} FROM {table} WHERE {key} = %s AND {visible} FOR UPDATE",
            (body.target_id,),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "檢舉的目標不存在或已不公開")

        try:
            # 同一帳號對同一目標只能檢舉一次，由 partial unique index uq_report_* 保證
            report_id = conn.execute(
                f"INSERT INTO report (reported_by, {key}, reason) VALUES (%s, %s, %s) RETURNING report_id",
                (account_id, body.target_id, reason),
            ).fetchone()["report_id"]
        except UniqueViolation:
            raise HTTPException(409, "您已經檢舉過這個項目")

        count = conn.execute(
            f"SELECT COUNT(*)::int AS n FROM report WHERE {key} = %s", (body.target_id,),
        ).fetchone()["n"]

        hidden = count >= REPORT_HIDE_THRESHOLD
        if hidden:
            # 達門檻：隱藏目標並把該目標的檢舉標為 Resolved（檢舉紀錄全數保留），同一個 transaction
            conn.execute(f"UPDATE {table} SET {hide} WHERE {key} = %s", (body.target_id,))
            conn.execute(f"UPDATE report SET report_status = 'Resolved' WHERE {key} = %s",
                         (body.target_id,))
    return {"report_id": report_id, "report_count": count, "target_hidden": hidden}

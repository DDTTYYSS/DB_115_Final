"""資料庫 constraint 違反 -> HTTP 錯誤。

由資料庫保證的限制（CHECK、EXCLUDE）被違反時，main.py 用這裡的對照表回傳 400 / 409
與看得懂的訊息，而不是 500。各端點不必自己 try / except。
"""
from psycopg import errors as pg_errors

# constraint 名稱 -> (HTTP 狀態碼, 訊息)
CONSTRAINT_ERRORS: dict[str, tuple[int, str]] = {
    "ck_announcement_published_pair": (400, "已發布過的公告不能改回草稿"),
    "ck_announcement_expires": (400, "失效時間必須晚於發布時間"),
    "ck_revision_review_pair": (409, "修改紀錄的審核者與審核時間必須同時存在"),
    "ck_revision_reviewer": (409, "修改紀錄的審核狀態與審核者不一致"),
    "ck_toilet_source": (400, "廁所必須恰好是官方資料或使用者新增其中之一"),
    "ex_opening_hours_overlap": (400, "同一天的開放時段不可重疊"),
    "opening_hours_check": (400, "關閉時間必須晚於開放時間"),
}


def constraint_error(exc: pg_errors.IntegrityError) -> tuple[int, str]:
    """CheckViolation / ExclusionViolation -> (狀態碼, 訊息)。不在對照表中的一律 400。"""
    name = getattr(exc.diag, "constraint_name", None)
    if name in CONSTRAINT_ERRORS:
        return CONSTRAINT_ERRORS[name]
    return 400, f"資料不符合限制條件（{name}）" if name else "資料不符合限制條件"

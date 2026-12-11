"""多個 router 共用的 SELECT 片段與 row -> JSON 物件的轉換。"""

# ---------------------------------------------------------------- ToiletSummary
# 用法：SUMMARY_SELECT + " FROM toilet t " + SUMMARY_JOINS + " WHERE ..."
# 平均評分不存欄位，由 Active 的 review 即時計算（吃 idx_review_toilet_rating，Index-Only Scan）。
SUMMARY_SELECT = """
SELECT t.toilet_id, t.toilet_name, t.address,
       t.latitude::float8 AS latitude, t.longitude::float8 AS longitude,
       t.category_id, c.category_name, t.official_grade, t.operation_status,
       rs.avg_rating, rs.review_count,
       EXISTS (SELECT 1 FROM toilet_management m
               WHERE m.toilet_id = t.toilet_id AND m.management_status = 'Active') AS is_claimed
"""

SUMMARY_JOINS = """
JOIN toilet_category c ON c.category_id = t.category_id
LEFT JOIN LATERAL (
    SELECT ROUND(AVG(r.rating), 2)::float8 AS avg_rating, COUNT(*)::int AS review_count
    FROM review r
    WHERE r.toilet_id = t.toilet_id AND r.review_status = 'Active'
) rs ON TRUE
"""

# ---------------------------------------------------------------- 是否開放
# 時段為半開區間 [open_time, close_time)：關門那一刻不算開放；全天開放存成 00:00–24:00。
# 不用 BETWEEN（舊寫法會讓關門那一刻仍算開放，而舊約定的 23:59 又讓 23:59:xx 被判為未開放）。
# 參數是 SQL 運算式：API 傳入台北時間的 now()，測試傳入固定的時間。
NOW_DOW = "EXTRACT(DOW FROM now() AT TIME ZONE 'Asia/Taipei')::int"
NOW_TIME = "(now() AT TIME ZONE 'Asia/Taipei')::time"


def open_at(dow: str = NOW_DOW, tod: str = NOW_TIME, toilet: str = "t") -> str:
    """「廁所 toilet 在星期 dow、時間 tod 是否開放」的 SQL 條件。"""
    return f"""{toilet}.operation_status = 'Open' AND EXISTS (
        SELECT 1 FROM opening_hours oh
        WHERE oh.toilet_id = {toilet}.toilet_id
          AND oh.weekday = {dow}
          AND oh.open_time <= {tod} AND {tod} < oh.close_time)"""


# ---------------------------------------------------------------- 關鍵字搜尋
# 條件：toilet_search_text(t.toilet_name, t.address) ILIKE <search_pattern(q)>
# toilet_search_text 是資料庫中的 IMMUTABLE 函式，把「台」換成「臺」，並有同名的 trigram GIN index。
SEARCH_TEXT = "toilet_search_text(t.toilet_name, t.address)"


def search_pattern(q: str) -> str:
    """把使用者的關鍵字轉成 ILIKE 的 pattern：跳脫萬用字元，並與資料做相同的「台→臺」正規化。"""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.replace('台', '臺')}%"


# ---------------------------------------------------------------- Review
# 回覆只在本身為 Active 時帶出；父評論非 Active 時由 review_obj 連動隱藏回覆。
_REVIEW_COLS = """
SELECT r.review_id, r.toilet_id, r.account_id, u.display_name,
       r.rating, r.content, r.review_status, r.created_at, r.updated_at,
       rp.reply_id, rp.content AS reply_content,
       rp.created_at AS reply_created_at, rp.updated_at AS reply_updated_at,
       mu.unit_name AS reply_unit_name"""
_REVIEW_FROM = """
FROM review r
JOIN user_account u ON u.account_id = r.account_id
LEFT JOIN review_reply rp ON rp.review_id = r.review_id AND rp.reply_status = 'Active'
LEFT JOIN toilet_management tm ON tm.toilet_id = r.toilet_id AND tm.management_status = 'Active'
LEFT JOIN managing_unit mu ON mu.unit_id = tm.unit_id
"""
REVIEW_SELECT = _REVIEW_COLS + _REVIEW_FROM
# 「我的貢獻」用：多帶廁所名稱
REVIEW_WITH_TOILET_SELECT = (_REVIEW_COLS + ", t.toilet_name" + _REVIEW_FROM
                             + "JOIN toilet t ON t.toilet_id = r.toilet_id\n")


def review_obj(row: dict) -> dict:
    reply = None
    if row["reply_id"] is not None and row["review_status"] == "Active":
        reply = {"reply_id": row["reply_id"], "content": row["reply_content"],
                 "unit_name": row["reply_unit_name"],
                 "created_at": row["reply_created_at"], "updated_at": row["reply_updated_at"]}
    out = {k: row[k] for k in ("review_id", "toilet_id", "account_id", "display_name", "rating",
                               "content", "review_status", "created_at", "updated_at")}
    out["reply"] = reply
    if "toilet_name" in row:
        out["toilet_name"] = row["toilet_name"]
    return out


# ---------------------------------------------------------------- Photo
_PHOTO_COLS = """
SELECT p.photo_id, p.toilet_id, p.uploaded_by, u.display_name,
       p.file_url, p.caption, p.created_at"""
_PHOTO_FROM = """
FROM photo p
JOIN user_account u ON u.account_id = p.uploaded_by
"""
PHOTO_SELECT = _PHOTO_COLS + _PHOTO_FROM
PHOTO_WITH_TOILET_SELECT = (_PHOTO_COLS + ", t.toilet_name" + _PHOTO_FROM
                            + "JOIN toilet t ON t.toilet_id = p.toilet_id\n")

# ---------------------------------------------------------------- Announcement
ANNOUNCEMENT_SELECT = """
SELECT a.announcement_id, a.toilet_id, a.title, a.content, a.announcement_status,
       a.published_at, a.expires_at, mu.unit_name
FROM announcement a
LEFT JOIN toilet_management tm ON tm.toilet_id = a.toilet_id AND tm.management_status = 'Active'
LEFT JOIN managing_unit mu ON mu.unit_id = tm.unit_id
"""

# ---------------------------------------------------------------- Revision
REVISION_SELECT = """
SELECT v.revision_id, v.toilet_id, t.toilet_name,
       v.submitted_by, su.display_name AS submitter_name,
       v.revision_type, v.revision_status,
       v.reviewed_by, ru.display_name AS reviewer_name,
       v.submitted_at, v.reviewed_at, v.decision_note
FROM toilet_revision v
JOIN toilet t ON t.toilet_id = v.toilet_id
JOIN user_account su ON su.account_id = v.submitted_by
LEFT JOIN user_account ru ON ru.account_id = v.reviewed_by
"""


def fetch_revisions(conn, where: str, params: list, limit: int = 100) -> list[dict]:
    revisions = conn.execute(
        REVISION_SELECT + f" WHERE {where} ORDER BY v.submitted_at DESC, v.revision_id DESC LIMIT %s",
        [*params, limit],
    ).fetchall()
    by_id = {r["revision_id"]: r for r in revisions}
    for r in revisions:
        r["items"] = []
    if by_id:
        items = conn.execute(
            """
            SELECT revision_id, item_no, field_name, old_value, new_value
            FROM toilet_revision_item
            WHERE revision_id = ANY(%s::bigint[])
            ORDER BY revision_id, item_no
            """,
            (list(by_id),),
        ).fetchall()
        for item in items:
            by_id[item.pop("revision_id")]["items"].append(item)
    return revisions

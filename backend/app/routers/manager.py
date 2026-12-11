from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import BaseModel, field_validator

from .. import revisions as rev
from ..auth import Manager, lock_managed, require_managed, require_manager
from ..db import tx
from ..sql_common import (ANNOUNCEMENT_SELECT, SEARCH_TEXT, SUMMARY_JOINS, SUMMARY_SELECT, fetch_revisions,
                          search_pattern)

router = APIRouter(prefix="/manager", tags=["manager"])


def _units(manager: Manager, unit_id: int | None) -> list[int]:
    """unit_id 有給就限定該單位（必須是自己的），否則為自己所屬的全部單位。"""
    if unit_id is None:
        return manager.unit_ids
    if unit_id not in manager.unit_ids:
        raise HTTPException(403, "您不屬於這個管理單位")
    return [unit_id]


# ---------------------------------------------------------------- 轄下廁所與認領

@router.get("/toilets")
def managed_toilets(unit_id: int | None = None, q: str | None = None,
                    limit: int = 50, offset: int = 0,
                    manager: Manager = Depends(require_manager)):
    params: list = [_units(manager, unit_id)]
    keyword = ""
    if q and q.strip():
        keyword = f"AND {SEARCH_TEXT} ILIKE %s"     # 台／臺視為相同，見 sql_common.search_pattern
        params.append(search_pattern(q.strip()))
    params += [min(max(limit, 1), 200), max(offset, 0)]
    with tx() as conn:
        rows = conn.execute(
            f"""
            {SUMMARY_SELECT}, tm.unit_id, mu.unit_name,
                   (SELECT COUNT(*)::int FROM toilet_revision v
                    WHERE v.toilet_id = t.toilet_id AND v.revision_status = 'Pending') AS pending_revisions
            FROM toilet_management tm
            JOIN toilet t ON t.toilet_id = tm.toilet_id
            JOIN managing_unit mu ON mu.unit_id = tm.unit_id
            {SUMMARY_JOINS}
            WHERE tm.management_status = 'Active'
              AND tm.unit_id = ANY(%s::bigint[])
              {keyword}
            ORDER BY t.toilet_id
            LIMIT %s OFFSET %s
            """,
            params,
        ).fetchall()
    return {"items": rows}


class ClaimIn(BaseModel):
    toilet_id: int
    unit_id: int


@router.post("/claims", status_code=201)
def claim_toilet(body: ClaimIn, manager: Manager = Depends(require_manager)):
    if body.unit_id not in manager.unit_ids:
        raise HTTPException(403, "您不屬於這個管理單位")
    with tx() as conn:
        # [併行控制] 認領會改變「誰能直接修改」，所以讓版本號加 1：
        # 認領前載入表單、認領後才送出的直接修改會因 version 不符得到 409，不會寫進已認領的廁所。
        cur = conn.execute("UPDATE toilet SET version = version + 1 WHERE toilet_id = %s", (body.toilet_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "找不到這間廁所")
        try:
            # [併行控制] 不先 SELECT 檢查再 INSERT（那會有 race）。直接 INSERT，
            # 由 partial unique index uq_management_active（toilet_id WHERE status = 'Active'）
            # 保證同一間廁所同時最多一筆 Active；兩個 Manager 同時認領，後到者得到 UniqueViolation。
            row = conn.execute(
                """
                INSERT INTO toilet_management (toilet_id, unit_id, claimed_by)
                VALUES (%s, %s, %s)
                RETURNING management_id
                """,
                (body.toilet_id, body.unit_id, manager.account_id),
            ).fetchone()
        except UniqueViolation:
            raise HTTPException(409, "這間廁所已經被認領")
        except ForeignKeyViolation:
            raise HTTPException(404, "找不到這間廁所")
    return {"management_id": row["management_id"]}


@router.delete("/claims/{toilet_id}", status_code=204)
def release_toilet(toilet_id: int, manager: Manager = Depends(require_manager)):
    with tx() as conn:
        # [併行控制] 解除管理同樣改變編輯模式，版本號加 1（理由同認領）。
        # 鎖的順序與認領一致：先廁所、再管理關係，避免認領與解除同時發生時 deadlock。
        conn.execute("UPDATE toilet SET version = version + 1 WHERE toilet_id = %s", (toilet_id,))
        # 不刪除，改為 Ended 以保留管理權歷史
        cur = conn.execute(
            """
            UPDATE toilet_management
            SET management_status = 'Ended', ended_at = now()
            WHERE toilet_id = %s
              AND management_status = 'Active'
              AND unit_id = ANY(%s::bigint[])
            """,
            (toilet_id, manager.unit_ids),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "這間廁所不在您的管理範圍內")
    return Response(status_code=204)


# ---------------------------------------------------------------- 審核編輯建議

@router.get("/revisions")
def managed_revisions(status: str | None = "Pending", manager: Manager = Depends(require_manager)):
    where = """EXISTS (SELECT 1 FROM toilet_management tm
                       WHERE tm.toilet_id = v.toilet_id
                         AND tm.management_status = 'Active'
                         AND tm.unit_id = ANY(%s::bigint[]))"""
    params: list = [manager.unit_ids]
    if status:
        if status not in ("Pending", "Applied", "Rejected"):
            raise HTTPException(400, "status 不合法")
        where += " AND v.revision_status = %s"
        params.append(status)
    with tx() as conn:
        revisions = fetch_revisions(conn, where, params, limit=200)
        # 待審的建議：每個項目附上目前值，並標示建議送出後是否已被修改（is_stale）
        toilets: dict[int, dict] = {}
        for r in revisions:
            if r["revision_status"] != "Pending":
                continue
            if r["toilet_id"] not in toilets:   # 同一間廁所只讀一次
                toilets[r["toilet_id"]] = conn.execute(
                    "SELECT * FROM toilet WHERE toilet_id = %s", (r["toilet_id"],)).fetchone()
            toilet = toilets[r["toilet_id"]]
            for item in r["items"]:
                item["current_value"] = rev.current_value(conn, toilet, item["field_name"])
            r["is_stale"] = any(not rev.same_value(i["field_name"], i["old_value"], i["current_value"])
                                for i in r["items"])
    return {"items": revisions}


class DecisionIn(BaseModel):
    decision_note: str | None = None
    force: bool = False   # 核准時：建議送出後資料已被修改，Manager 確認後仍要覆蓋


def _lock_revision(conn, revision_id: int) -> dict:
    """鎖住 revision 列（鎖的順序中的「內容列」）。

    [併行控制] SELECT ... FOR UPDATE：兩個 Manager 同時處理同一筆建議時，後到者會等前一個
    transaction 結束，再讀到已更新的狀態（非 Pending）-> 409，不會重複套用。
    """
    revision = conn.execute(
        "SELECT revision_id, toilet_id, revision_status FROM toilet_revision WHERE revision_id = %s FOR UPDATE",
        (revision_id,),
    ).fetchone()
    if revision is None:
        raise HTTPException(404, "找不到這筆編輯建議")
    return revision


def _require_pending(revision: dict) -> None:
    if revision["revision_status"] != "Pending":
        raise HTTPException(409, "這筆建議已經被處理過")


FORCED_PREFIX = "[覆蓋較新的值] "


def _note(body: DecisionIn | None, prefix: str = "") -> str | None:
    note = prefix + ((body.decision_note if body else None) or "").strip()
    return note.strip()[:255] or None


@router.post("/revisions/{revision_id}/approve")
def approve_revision(revision_id: int, body: DecisionIn | None = None,
                     manager: Manager = Depends(require_manager)):
    # 「更新正式資料」與「Revision 轉為 Applied」在同一個 transaction，
    # 不會出現正式資料已更新但 Revision 仍是 Pending 的不一致。
    with tx() as conn:
        revision = _lock_revision(conn, revision_id)
        # [併行控制] 再鎖 toilet 列，擋住同時進行的直接修改；鎖的順序固定為 revision -> toilet。
        # 這裡要改 toilet，所以先取 FOR UPDATE；lock_managed 的 FOR SHARE 因此不會再等待，
        # 也避免兩個核准各自先拿 FOR SHARE 再升級為 FOR UPDATE 而 deadlock。
        toilet = conn.execute("SELECT * FROM toilet WHERE toilet_id = %s FOR UPDATE",
                              (revision["toilet_id"],)).fetchone()
        # 解除管理必須先取得同一個列鎖，所以持有鎖之後確認的管理權不會再改變
        lock_managed(conn, revision["toilet_id"], manager)
        _require_pending(revision)
        stored = conn.execute(
            """SELECT item_no, field_name, old_value, new_value
               FROM toilet_revision_item WHERE revision_id = %s ORDER BY item_no""",
            (revision_id,),
        ).fetchall()
        # [衝突偵測] old_value 是建議者送出時看到的值。與目前值不同，代表建議送出後資料已被修改：
        # 不帶 force 時回 409 並列出衝突，資料與建議狀態都不變（tx 結束時 ROLLBACK）。
        # 比對在 toilet 的 FOR UPDATE 之後進行，比對到套用之間資料不會再被改變。
        conflicts = rev.find_conflicts(conn, toilet, stored, "old_value")
        if conflicts and not (body and body.force):
            raise HTTPException(409, detail={"message": "建議送出後資料已被修改，請確認後再核准",
                                             "conflicts": conflicts})
        # old_value 改為核准當下的實際值，之後還原這筆修改時才會回到核准前的狀態
        items = []
        for item in stored:
            old = rev.current_value(conn, toilet, item["field_name"])
            conn.execute(
                "UPDATE toilet_revision_item SET old_value = %s WHERE revision_id = %s AND item_no = %s",
                (old, revision_id, item["item_no"]),
            )
            items.append((item["field_name"], old, item["new_value"]))
        version = rev.apply_items(conn, revision["toilet_id"], items, manager.account_id, None)
        conn.execute(
            """
            UPDATE toilet_revision
            SET revision_status = 'Applied', reviewed_by = %s, reviewed_at = now(), decision_note = %s
            WHERE revision_id = %s
            """,
            (manager.account_id, _note(body, FORCED_PREFIX if conflicts else ""), revision_id),
        )
    return {"revision_id": revision_id, "revision_status": "Applied", "version": version}


@router.post("/revisions/{revision_id}/reject")
def reject_revision(revision_id: int, body: DecisionIn | None = None,
                    manager: Manager = Depends(require_manager)):
    with tx() as conn:
        revision = _lock_revision(conn, revision_id)          # 內容列
        lock_managed(conn, revision["toilet_id"], manager)    # -> toilet（FOR SHARE）-> 管理關係
        _require_pending(revision)
        conn.execute(
            """
            UPDATE toilet_revision
            SET revision_status = 'Rejected', reviewed_by = %s, reviewed_at = now(), decision_note = %s
            WHERE revision_id = %s
            """,
            (manager.account_id, _note(body), revision_id),
        )
    return {"revision_id": revision_id, "revision_status": "Rejected"}


# ---------------------------------------------------------------- 回覆評論

class ReplyIn(BaseModel):
    content: str


REPLY_HIDDEN = "此回覆已因檢舉被隱藏"


def _lock_reply(conn, review_id: int, manager: Manager) -> dict:
    """依「內容列 -> toilet -> 管理關係」的順序上鎖並確認權限。

    內容列是這則評論既有的回覆（review_reply，FOR UPDATE）；還沒有回覆時沒有列可鎖，
    之後的 INSERT ... ON CONFLICT 由 UNIQUE (review_id) 處理同時新增。
    """
    review = conn.execute("SELECT toilet_id, review_status FROM review WHERE review_id = %s",
                          (review_id,)).fetchone()
    if review is None:
        raise HTTPException(404, "找不到這則評論")
    conn.execute("SELECT reply_id FROM review_reply WHERE review_id = %s FOR UPDATE", (review_id,))
    return {**review, **lock_managed(conn, review["toilet_id"], manager)}


@router.put("/reviews/{review_id}/reply")
def upsert_reply(review_id: int, body: ReplyIn, manager: Manager = Depends(require_manager)):
    content = body.content.strip()
    if not content:
        raise HTTPException(400, "回覆內容不可為空")
    with tx() as conn:
        review = _lock_reply(conn, review_id, manager)
        if review["review_status"] != "Active":
            raise HTTPException(404, "這則評論已不公開")
        # 每則評論最多一筆回覆：UNIQUE (review_id) + ON CONFLICT；不更動 User 的評分或原文。
        # 因檢舉而 Hidden 的回覆不可修改或重新發表：DO UPDATE ... WHERE 不成立時 RETURNING 沒有列。
        row = conn.execute(
            """
            INSERT INTO review_reply (review_id, replied_by, content)
            VALUES (%s, %s, %s)
            ON CONFLICT (review_id) DO UPDATE
            SET content = EXCLUDED.content,
                replied_by = EXCLUDED.replied_by,
                reply_status = CASE WHEN review_reply.reply_status = 'Deleted' THEN 'Active'
                                    ELSE review_reply.reply_status END,
                updated_at = now()
            WHERE review_reply.reply_status <> 'Hidden'
            RETURNING reply_id, content, reply_status, created_at, updated_at
            """,
            (review_id, manager.account_id, content),
        ).fetchone()
        if row is None:
            raise HTTPException(409, REPLY_HIDDEN)
    return {**row, "review_id": review_id, "unit_name": review["unit_name"]}


@router.delete("/reviews/{review_id}/reply", status_code=204)
def delete_reply(review_id: int, manager: Manager = Depends(require_manager)):
    with tx() as conn:
        _lock_reply(conn, review_id, manager)
        # 只允許 Active -> Deleted；Hidden 的回覆不能經由「刪除再重建」恢復公開
        cur = conn.execute(
            """
            UPDATE review_reply SET reply_status = 'Deleted', updated_at = now()
            WHERE review_id = %s AND reply_status = 'Active'
            """,
            (review_id,),
        )
        if cur.rowcount == 0:
            row = conn.execute("SELECT reply_status FROM review_reply WHERE review_id = %s",
                               (review_id,)).fetchone()
            if row is not None and row["reply_status"] == "Hidden":
                raise HTTPException(409, REPLY_HIDDEN)
            raise HTTPException(404, "這則評論沒有回覆")
    return Response(status_code=204)


# ---------------------------------------------------------------- 公告

class _ExpiresMixin(BaseModel):
    expires_at: datetime | None = None

    @field_validator("expires_at", mode="before")
    @classmethod
    def _blank_is_null(cls, value):
        # 前端清空欄位時會送空字串，視同 NULL（無期限）
        return None if isinstance(value, str) and not value.strip() else value


class AnnouncementIn(_ExpiresMixin):
    title: str
    content: str
    announcement_status: str = "Published"


class AnnouncementPatch(_ExpiresMixin):
    # 以「欄位有沒有出現在 body」(model_fields_set) 判斷是否要改，沒送的欄位不動
    title: str | None = None
    content: str | None = None
    announcement_status: str | None = None


def _clean_text(title: str | None, content: str | None) -> tuple[str | None, str | None]:
    if title is not None:
        title = title.strip()
        if not title or len(title) > 100:
            raise HTTPException(400, "標題須為 1 到 100 個字")
    if content is not None:
        content = content.strip()
        if not content:
            raise HTTPException(400, "內容不可為空")
    return title, content


@router.get("/toilets/{toilet_id}/announcements")
def list_announcements(toilet_id: int, manager: Manager = Depends(require_manager)):
    with tx() as conn:
        require_managed(conn, toilet_id, manager)
        rows = conn.execute(
            ANNOUNCEMENT_SELECT + " WHERE a.toilet_id = %s ORDER BY a.announcement_id DESC",
            (toilet_id,),
        ).fetchall()
    return {"items": rows}


@router.post("/toilets/{toilet_id}/announcements", status_code=201)
def create_announcement(toilet_id: int, body: AnnouncementIn,
                        manager: Manager = Depends(require_manager)):
    if body.announcement_status not in ("Draft", "Published"):
        raise HTTPException(400, "announcement_status 須為 Draft 或 Published")
    title, content = _clean_text(body.title, body.content)
    with tx() as conn:
        # 新增的公告還沒有內容列可鎖：直接鎖 toilet -> 管理關係
        lock_managed(conn, toilet_id, manager)
        # 失效時間早於發布時間由 ck_announcement_expires 擋下，main.py 轉成 400
        announcement_id = conn.execute(
            """
            INSERT INTO announcement (toilet_id, authored_by, title, content,
                                      announcement_status, published_at, expires_at)
            VALUES (%s, %s, %s, %s, %s,
                    CASE WHEN %s::boolean THEN now() END, %s)
            RETURNING announcement_id
            """,
            (toilet_id, manager.account_id, title, content,
             body.announcement_status, body.announcement_status == "Published", body.expires_at),
        ).fetchone()["announcement_id"]
        return conn.execute(ANNOUNCEMENT_SELECT + " WHERE a.announcement_id = %s",
                            (announcement_id,)).fetchone()


@router.patch("/announcements/{announcement_id}")
def update_announcement(announcement_id: int, body: AnnouncementPatch,
                        manager: Manager = Depends(require_manager)):
    fields = body.model_fields_set
    if body.announcement_status is not None and body.announcement_status not in ("Draft", "Published", "Archived"):
        raise HTTPException(400, "announcement_status 不合法")
    title, content = _clean_text(body.title, body.content)
    with tx() as conn:
        current = conn.execute(
            "SELECT toilet_id, announcement_status, published_at FROM announcement WHERE announcement_id = %s FOR UPDATE",
            (announcement_id,),
        ).fetchone()
        if current is None:
            raise HTTPException(404, "找不到這則公告")
        lock_managed(conn, current["toilet_id"], manager)    # 內容列（上面的 FOR UPDATE）-> toilet -> 管理關係
        # 「已發布過的公告不能改回草稿」由 ck_announcement_published_pair 保證
        # （草稿若且唯若 published_at 為 NULL），違反時 main.py 轉成 400。

        sets, params = [], []
        if title is not None:
            sets.append("title = %s")
            params.append(title)
        if content is not None:
            sets.append("content = %s")
            params.append(content)
        if body.announcement_status is not None:
            sets.append("announcement_status = %s")
            params.append(body.announcement_status)
            if current["published_at"] is None and body.announcement_status != "Draft":
                sets.append("published_at = now()")
        if "expires_at" in fields:
            sets.append("expires_at = %s")
            params.append(body.expires_at)
        if sets:
            conn.execute(f"UPDATE announcement SET {', '.join(sets)} WHERE announcement_id = %s",
                         [*params, announcement_id])
        return conn.execute(ANNOUNCEMENT_SELECT + " WHERE a.announcement_id = %s",
                            (announcement_id,)).fetchone()


# ---------------------------------------------------------------- 統計

@router.get("/stats")
def stats(unit_id: int | None = None, manager: Manager = Depends(require_manager)):
    units = _units(manager, unit_id)
    with tx() as conn:
        summary = conn.execute(
            """
            WITH mt AS (
                SELECT tm.toilet_id
                FROM toilet_management tm
                WHERE tm.management_status = 'Active' AND tm.unit_id = ANY(%s::bigint[])
            )
            SELECT (SELECT COUNT(*)::int FROM mt) AS toilet_count,
                   COUNT(r.review_id)::int AS review_count,
                   ROUND(AVG(r.rating), 2)::float8 AS avg_rating,
                   ROUND(AVG((r.rating <= 2)::int), 4)::float8 AS low_rating_ratio,
                   (SELECT COUNT(*)::int FROM toilet_revision v
                    JOIN mt ON mt.toilet_id = v.toilet_id
                    WHERE v.revision_status = 'Pending') AS pending_revisions
            FROM mt
            JOIN review r ON r.toilet_id = mt.toilet_id AND r.review_status = 'Active'
            """,
            (units,),
        ).fetchone()
        toilets = conn.execute(
            """
            SELECT t.toilet_id, t.toilet_name,
                   ROUND(AVG(r.rating), 2)::float8 AS avg_rating,
                   COUNT(*)::int AS review_count,
                   ROUND(AVG((r.rating <= 2)::int), 4)::float8 AS low_rating_ratio,
                   ROUND(AVG(r.rating) FILTER (WHERE r.created_at >= now() - interval '90 days'), 2)::float8
                       AS recent_avg_rating
            FROM toilet_management tm
            JOIN toilet t ON t.toilet_id = tm.toilet_id
            JOIN review r ON r.toilet_id = t.toilet_id AND r.review_status = 'Active'
            WHERE tm.management_status = 'Active' AND tm.unit_id = ANY(%s::bigint[])
            GROUP BY t.toilet_id, t.toilet_name
            ORDER BY avg_rating ASC, review_count DESC
            LIMIT 50
            """,
            (units,),
        ).fetchall()
        trend = conn.execute(
            """
            SELECT to_char(date_trunc('month', r.created_at AT TIME ZONE 'Asia/Taipei'), 'YYYY-MM') AS month,
                   ROUND(AVG(r.rating), 2)::float8 AS avg_rating,
                   COUNT(*)::int AS review_count
            FROM toilet_management tm
            JOIN review r ON r.toilet_id = tm.toilet_id AND r.review_status = 'Active'
            WHERE tm.management_status = 'Active' AND tm.unit_id = ANY(%s::bigint[])
              AND r.created_at >= date_trunc('month', now()) - interval '11 months'
            GROUP BY 1
            ORDER BY 1
            """,
            (units,),
        ).fetchall()
    return {"summary": summary, "toilets": toilets, "trend": trend}

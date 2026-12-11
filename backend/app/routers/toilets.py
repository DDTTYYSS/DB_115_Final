import math

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import revisions as rev
from ..auth import current_account, get_units, managed_by, optional_account
from ..db import tx
from ..mongo import log_event
from ..sql_common import (ANNOUNCEMENT_SELECT, PHOTO_SELECT, REVIEW_SELECT, SEARCH_TEXT, SUMMARY_JOINS,
                          SUMMARY_SELECT, fetch_revisions, open_at, review_obj, search_pattern)

router = APIRouter(tags=["toilets"])

EARTH_RADIUS_M = 6371000
METERS_PER_DEGREE = 111320


# ---------------------------------------------------------------- 搜尋

@router.get("/toilets")
def search_toilets(lat: float | None = None, lng: float | None = None, radius: float = 500,
                   q: str | None = None, category_id: int | None = None,
                   amenity_ids: str | None = None, open_now: bool = False,
                   min_rating: float | None = None, limit: int = 100,
                   account_id: int | None = Depends(optional_account)):
    q = (q or "").strip() or None
    nearby = lat is not None and lng is not None
    if not nearby and q is None:
        raise HTTPException(400, "請提供 lat+lng 或 q")
    if nearby and not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise HTTPException(400, "座標超出範圍")
    radius = min(max(radius, 1), 5000)
    limit = min(max(limit, 1), 300)
    try:
        amenities = sorted({int(x) for x in (amenity_ids or "").split(",") if x.strip()})
    except ValueError:
        raise HTTPException(400, "amenity_ids 格式錯誤")

    conds = ["t.visibility_status = 'Public'"]
    params: dict = {"limit": limit, "account_id": account_id}
    filters: dict = {}
    if q:
        # 名稱或地址包含關鍵字（台／臺視為相同、%、_ 已跳脫），由 idx_toilet_search_trgm 支援。
        # 寫入 MongoDB 的 q 仍是使用者的原始輸入。
        conds.append(f"{SEARCH_TEXT} ILIKE %(pattern)s")
        params["pattern"] = search_pattern(q)
    if category_id is not None:
        conds.append("t.category_id = %(category_id)s")
        params["category_id"] = filters["category_id"] = category_id
    if amenities:
        # 指定的設施必須全部為 Available
        conds.append("""(SELECT COUNT(*) FROM toilet_amenity ta
                         WHERE ta.toilet_id = t.toilet_id
                           AND ta.amenity_id = ANY(%(amenities)s::bigint[])
                           AND ta.availability_status = 'Available') = %(amenity_count)s""")
        params["amenities"] = filters["amenity_ids"] = amenities
        params["amenity_count"] = len(amenities)
    if open_now:
        # 半開區間 [open_time, close_time)，見 sql_common.open_at
        conds.append(open_at())
        filters["open_now"] = True
    rating_cond = ""
    if min_rating is not None:
        rating_cond = "rs.avg_rating >= %(min_rating)s"
        params["min_rating"] = filters["min_rating"] = min_rating
    where = " AND ".join(conds)
    # 收藏狀態隨搜尋結果一次取得，使用既有 favorite 複合主鍵查詢。
    # 未登入時 account_id 為 NULL，EXISTS 自然為 false。
    summary_select = SUMMARY_SELECT + """, EXISTS (
        SELECT 1 FROM favorite f
        WHERE f.toilet_id = t.toilet_id AND f.account_id = %(account_id)s::bigint
    ) AS is_favorite"""

    if nearby:
        # Bounding box 先用 idx_toilet_geo 篩出候選（參數轉 numeric 才吃得到 index），
        # 再以 haversine 算精確距離並過濾半徑。
        dlat = radius / METERS_PER_DEGREE
        dlng = radius / (METERS_PER_DEGREE * max(math.cos(math.radians(lat)), 0.01))
        params.update(lat=lat, lng=lng, radius=radius,
                      lat_min=lat - dlat, lat_max=lat + dlat,
                      lng_min=lng - dlng, lng_max=lng + dlng)
        sql = f"""
        WITH cand AS (
            SELECT t.*,
                   2 * {EARTH_RADIUS_M} * asin(sqrt(
                       power(sin(radians(t.latitude::float8 - %(lat)s) / 2), 2) +
                       cos(radians(%(lat)s)) * cos(radians(t.latitude::float8)) *
                       power(sin(radians(t.longitude::float8 - %(lng)s) / 2), 2))) AS dist
            FROM toilet t
            WHERE t.latitude  BETWEEN %(lat_min)s::numeric AND %(lat_max)s::numeric
              AND t.longitude BETWEEN %(lng_min)s::numeric AND %(lng_max)s::numeric
              AND {where}
        )
        {summary_select}, ROUND(t.dist)::int AS distance_m
        FROM cand t
        {SUMMARY_JOINS}
        WHERE t.dist <= %(radius)s {'AND ' + rating_cond if rating_cond else ''}
        ORDER BY t.dist
        LIMIT %(limit)s
        """
    else:
        sql = f"""
        {summary_select}
        FROM toilet t
        {SUMMARY_JOINS}
        WHERE {where} {'AND ' + rating_cond if rating_cond else ''}
        ORDER BY t.toilet_id
        LIMIT %(limit)s
        """
    with tx() as conn:
        items = conn.execute(sql, params).fetchall()

    log_event("search", account_id, lat=lat, lng=lng, radius=radius if nearby else None,
              q=q, filters=filters, result_count=len(items))
    return {"items": items}


# ---------------------------------------------------------------- 詳細頁

@router.get("/toilets/{toilet_id}")
def get_toilet(toilet_id: int, track: bool = True,
               account_id: int | None = Depends(optional_account)):
    with tx() as conn:
        toilet = conn.execute(
            f"""
            {SUMMARY_SELECT},
                   d.city_name, d.district_name, t.district_id,
                   t.floor_description, t.description, t.visibility_status,
                   t.version, t.created_at, t.updated_at
            FROM toilet t
            {SUMMARY_JOINS}
            JOIN district d ON d.district_id = t.district_id
            WHERE t.toilet_id = %s
            """,
            (toilet_id,),
        ).fetchone()
        if toilet is None:
            raise HTTPException(404, "找不到這間廁所")

        can_manage = False
        if account_id is not None:
            unit_ids = [u["unit_id"] for u in get_units(conn, account_id)]
            can_manage = bool(unit_ids) and managed_by(conn, toilet_id, unit_ids) is not None
        if toilet["visibility_status"] == "Hidden" and not can_manage:
            raise HTTPException(404, "找不到這間廁所")

        toilet["amenities"] = conn.execute(
            """
            SELECT ta.amenity_id, a.amenity_name, ta.availability_status, ta.note
            FROM toilet_amenity ta
            JOIN amenity a ON a.amenity_id = ta.amenity_id
            WHERE ta.toilet_id = %s
            ORDER BY ta.amenity_id
            """,
            (toilet_id,),
        ).fetchall()
        toilet["opening_hours"] = conn.execute(
            """
            SELECT weekday, period_no,
                   to_char(open_time, 'HH24:MI') AS open_time,
                   to_char(close_time, 'HH24:MI') AS close_time
            FROM opening_hours
            WHERE toilet_id = %s
            ORDER BY weekday, period_no
            """,
            (toilet_id,),
        ).fetchall()
        toilet["management"] = conn.execute(
            """
            SELECT mu.unit_id, mu.unit_name
            FROM toilet_management tm
            JOIN managing_unit mu ON mu.unit_id = tm.unit_id
            WHERE tm.toilet_id = %s AND tm.management_status = 'Active'
            """,
            (toilet_id,),
        ).fetchone()
        toilet["announcements"] = conn.execute(
            ANNOUNCEMENT_SELECT + """
            WHERE a.toilet_id = %s
              AND a.announcement_status = 'Published'
              AND (a.expires_at IS NULL OR a.expires_at > now())
            ORDER BY a.published_at DESC
            """,
            (toilet_id,),
        ).fetchall()
        toilet["photo_count"] = conn.execute(
            "SELECT COUNT(*)::int AS n FROM photo WHERE toilet_id = %s AND photo_status = 'Active'",
            (toilet_id,),
        ).fetchone()["n"]

        toilet["is_favorite"] = False
        toilet["my_review"] = None
        toilet["can_manage"] = can_manage
        if account_id is not None:
            toilet["is_favorite"] = conn.execute(
                "SELECT 1 FROM favorite WHERE account_id = %s AND toilet_id = %s",
                (account_id, toilet_id),
            ).fetchone() is not None
            mine = conn.execute(
                REVIEW_SELECT + " WHERE r.toilet_id = %s AND r.account_id = %s AND r.review_status <> 'Deleted'",
                (toilet_id, account_id),
            ).fetchone()
            toilet["my_review"] = review_obj(mine) if mine else None

    if track:        # 前端背景自動更新時帶 track=false，不算一次瀏覽
        log_event("view", account_id, toilet_id=toilet_id)
    return toilet


@router.get("/toilets/{toilet_id}/reviews")
def list_reviews(toilet_id: int, limit: int = 20, offset: int = 0):
    limit = min(max(limit, 1), 100)
    with tx() as conn:
        rows = conn.execute(
            REVIEW_SELECT + """
            WHERE r.toilet_id = %s AND r.review_status = 'Active'
            ORDER BY r.created_at DESC, r.review_id DESC
            LIMIT %s OFFSET %s
            """,
            (toilet_id, limit, max(offset, 0)),
        ).fetchall()
    return {"items": [review_obj(r) for r in rows]}


@router.get("/toilets/{toilet_id}/photos")
def list_photos(toilet_id: int):
    with tx() as conn:
        rows = conn.execute(
            PHOTO_SELECT + """
            WHERE p.toilet_id = %s AND p.photo_status = 'Active'
            ORDER BY p.created_at DESC, p.photo_id DESC
            """,
            (toilet_id,),
        ).fetchall()
    return {"items": rows}


# ---------------------------------------------------------------- 新增

class AmenityIn(BaseModel):
    amenity_id: int
    availability_status: str = "Available"


class HoursIn(BaseModel):
    weekday: int
    period_no: int = 1
    open_time: str
    close_time: str


class ToiletIn(BaseModel):
    toilet_name: str
    address: str
    latitude: float
    longitude: float
    category_id: int
    floor_description: str | None = None
    description: str | None = None
    amenities: list[AmenityIn] = []
    opening_hours: list[HoursIn] = []


@router.post("/toilets", status_code=201)
def create_toilet(body: ToiletIn, account_id: int = Depends(current_account)):
    with tx() as conn:
        name = rev.normalize(conn, "toilet_name", body.toilet_name)
        address = rev.normalize(conn, "address", body.address)
        floor = rev.normalize(conn, "floor_description", body.floor_description)
        description = rev.normalize(conn, "description", body.description)
        latitude = rev.normalize(conn, "latitude", body.latitude)
        longitude = rev.normalize(conn, "longitude", body.longitude)
        category_id = int(rev.normalize(conn, "category_id", body.category_id))
        for a in body.amenities:
            if a.availability_status not in rev.AVAILABILITY:
                raise HTTPException(400, "設施狀態不合法")
        by_day: dict[int, list[tuple[str, str]]] = {}
        for h in body.opening_hours:
            if not 0 <= h.weekday <= 6 or h.period_no < 1:
                raise HTTPException(400, "開放時間的 weekday 或 period_no 不合法")
            rev.check_period(h.open_time, h.close_time)
            by_day.setdefault(h.weekday, []).append((h.open_time, h.close_time))
        for periods in by_day.values():
            rev.check_no_overlap(periods)       # 資料庫另有 ex_opening_hours_overlap 保證

        # 行政區取最近一間既有廁所的行政區
        district = conn.execute(
            """
            SELECT district_id FROM toilet
            ORDER BY power(latitude - %s::numeric, 2) + power(longitude - %s::numeric, 2)
            LIMIT 1
            """,
            (latitude, longitude),
        ).fetchone() or conn.execute("SELECT district_id FROM district ORDER BY district_id LIMIT 1").fetchone()
        if district is None:
            raise HTTPException(400, "系統尚未建立行政區資料")

        # 新增的地點立即公開；新增者不因此取得管理權
        toilet_id = conn.execute(
            """
            INSERT INTO toilet (district_id, category_id, created_by, toilet_name, address,
                                floor_description, latitude, longitude, description)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING toilet_id
            """,
            (district["district_id"], category_id, account_id, name, address,
             floor, latitude, longitude, description),
        ).fetchone()["toilet_id"]
        with conn.cursor() as cur:
            if body.amenities:
                cur.executemany(
                    """
                    INSERT INTO toilet_amenity (toilet_id, amenity_id, availability_status, updated_by)
                    VALUES (%s, %s, %s, %s)
                    """,
                    [(toilet_id, a.amenity_id, a.availability_status, account_id) for a in body.amenities],
                )
            if body.opening_hours:
                cur.executemany(
                    """
                    INSERT INTO opening_hours (toilet_id, weekday, period_no, open_time, close_time)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    [(toilet_id, h.weekday, h.period_no, h.open_time, h.close_time)
                     for h in body.opening_hours],
                )
    return {"toilet_id": toilet_id}


# ---------------------------------------------------------------- 修改紀錄

@router.get("/toilets/{toilet_id}/revisions")
def list_revisions(toilet_id: int):
    with tx() as conn:
        return {"items": fetch_revisions(conn, "v.toilet_id = %s", [toilet_id])}


class ChangeIn(BaseModel):
    field_name: str
    new_value: str | int | float | None = None


class RevisionIn(BaseModel):
    version: int | None = None
    changes: list[ChangeIn]


def _load_toilet(conn, toilet_id: int) -> dict:
    toilet = conn.execute("SELECT * FROM toilet WHERE toilet_id = %s", (toilet_id,)).fetchone()
    if toilet is None:
        raise HTTPException(404, "找不到這間廁所")
    return toilet


def _recheck_mode(conn, toilet_id: int, account_id: int, mode: str) -> None:
    """[併行控制] apply_items 之後已持有廁所的列鎖，而認領／解除管理都必須先取得同一個鎖，
    所以此時重新讀到的編輯模式不會再改變。若與一開始判斷的不同（剛好有人認領或解除），整筆回復。"""
    if rev.edit_mode(conn, toilet_id, account_id) != mode:
        raise HTTPException(409, "這間廁所的管理狀態剛剛改變，請重新載入後再試")


@router.post("/toilets/{toilet_id}/revisions", status_code=201)
def submit_revision(toilet_id: int, body: RevisionIn, account_id: int = Depends(current_account)):
    # 以下全部在同一個 transaction：revision、items 與正式資料要嘛一起成功、要嘛一起回復
    with tx() as conn:
        toilet = _load_toilet(conn, toilet_id)
        mode = rev.edit_mode(conn, toilet_id, account_id)
        items = rev.build_items(conn, toilet, [(c.field_name, c.new_value) for c in body.changes])

        if mode == "suggest":
            # 已認領且非 Manager：只留下待審核建議，不動正式資料
            revision_id = rev.insert_revision(conn, toilet_id, account_id,
                                              "UserSuggestion", "Pending", items)
            return {"revision_id": revision_id, "revision_type": "UserSuggestion",
                    "revision_status": "Pending", "version": toilet["version"]}

        if body.version is None:
            raise HTTPException(400, "直接修改需要提供 version")
        revision_type = "ManagerEdit" if mode == "manager" else "DirectUserEdit"
        # [併行控制] Optimistic Locking：version 不符 -> 409，整個 transaction 回復
        version = rev.apply_items(conn, toilet_id, items, account_id, body.version)
        _recheck_mode(conn, toilet_id, account_id, mode)
        revision_id = rev.insert_revision(conn, toilet_id, account_id, revision_type, "Applied", items)
    return {"revision_id": revision_id, "revision_type": revision_type,
            "revision_status": "Applied", "version": version}


class RevertIn(BaseModel):
    version: int


@router.post("/toilets/{toilet_id}/revisions/{revision_id}/revert", status_code=201)
def revert_revision(toilet_id: int, revision_id: int, body: RevertIn,
                    account_id: int = Depends(current_account)):
    with tx() as conn:
        toilet = _load_toilet(conn, toilet_id)
        target = conn.execute(
            "SELECT revision_status FROM toilet_revision WHERE revision_id = %s AND toilet_id = %s",
            (revision_id, toilet_id),
        ).fetchone()
        if target is None:
            raise HTTPException(404, "找不到這筆修改紀錄")
        if target["revision_status"] != "Applied":
            raise HTTPException(400, "只能還原已套用的修改")
        mode = rev.edit_mode(conn, toilet_id, account_id)
        if mode == "suggest":
            raise HTTPException(403, "已認領的廁所只有管理單位可以還原修改")

        # 先確認版本：之後的衝突比對所依據的 toilet 快照，就是 apply_items 的樂觀鎖保護的同一個版本
        # （比對之後若有人改了資料，version 已 +1，apply_items 會回 409）
        if toilet["version"] != body.version:
            raise HTTPException(409, "資料已被其他人修改，請重新載入後再試")

        originals = conn.execute(
            """SELECT field_name, old_value, new_value
               FROM toilet_revision_item WHERE revision_id = %s ORDER BY item_no""",
            (revision_id,),
        ).fetchall()
        # [衝突偵測] 該次修改寫入的值（new_value）必須仍是目前值；否則之後已有其他修改，
        # 還原會把它們蓋掉 -> 409，不做部分還原
        conflicts = rev.find_conflicts(conn, toilet, originals, "new_value")
        if conflicts:
            raise HTTPException(409, detail={"message": "這些欄位之後已有其他修改，無法還原",
                                             "conflicts": conflicts})
        items = rev.build_items(conn, toilet, [(o["field_name"], o["old_value"]) for o in originals],
                                allow_null=True)
        revision_type = "ManagerEdit" if mode == "manager" else "DirectUserEdit"
        # [併行控制] 還原也是一次修改，同樣以 version 做 Optimistic Locking
        version = rev.apply_items(conn, toilet_id, items, account_id, body.version)
        _recheck_mode(conn, toilet_id, account_id, mode)
        new_id = rev.insert_revision(conn, toilet_id, account_id, revision_type, "Applied", items)
    return {"revision_id": new_id, "revision_type": revision_type,
            "revision_status": "Applied", "version": version}

"""廁所資料修改（TOILET_REVISION / TOILET_REVISION_ITEM）的共用邏輯。

field_name 約定見 docs/api.md：
    純量欄位、amenity:<amenity_id>、hours:<weekday>
"""
import re
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

TEXT_FIELDS = {  # field -> (最大長度, 可否為 NULL)
    "toilet_name": (100, False),
    "address": (255, False),
    "floor_description": (50, True),
    "description": (None, True),
}
SCALAR_FIELDS = {*TEXT_FIELDS, "latitude", "longitude", "category_id", "operation_status"}
OPERATION_STATUS = {"Open", "TemporarilyClosed", "PermanentlyClosed"}
AVAILABILITY = {"Available", "Unavailable", "Unknown"}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")   # 00:00–23:59
CLOSE_RE = re.compile(r"^(([01]\d|2[0-3]):[0-5]\d|24:00)$")   # 另外允許 24:00（只能當關閉時間）


def check_period(open_time: str, close_time: str) -> None:
    """時段為半開區間 [open_time, close_time)。全天開放為 00:00–24:00；跨午夜要拆成兩天各一筆。
    歷史資料中的 23:59（舊約定）仍是合法的關閉時間，還原舊紀錄時可以被接受。"""
    if not (TIME_RE.match(open_time) and CLOSE_RE.match(close_time)) or close_time <= open_time:
        raise HTTPException(400, f"開放時間格式錯誤：{open_time}-{close_time}"
                                 "（時間為 HH:MM；關閉時間須晚於開放時間，全天開放請用 00:00-24:00）")


def check_no_overlap(periods: list[tuple[str, str]]) -> None:
    """同一天的時段不可重疊（半開區間：08:00-12:00 與 12:00-17:00 相鄰、不算重疊）。"""
    ordered = sorted(periods)
    for (o1, c1), (o2, c2) in zip(ordered, ordered[1:]):
        if o2 < c1:
            raise HTTPException(400, f"開放時段重疊：{o1}-{c1} 與 {o2}-{c2}")


def parse_hours(value: str) -> list[tuple[str, str]]:
    """'08:00-12:00,13:00-17:00' -> [('08:00','12:00'), ('13:00','17:00')]；空字串 -> []"""
    periods = []
    for part in filter(None, (p.strip() for p in value.split(","))):
        try:
            open_time, close_time = (x.strip() for x in part.split("-"))
        except ValueError:
            raise HTTPException(400, f"開放時間格式錯誤：{part}")
        check_period(open_time, close_time)
        periods.append((open_time, close_time))
    check_no_overlap(periods)
    return periods


def normalize(conn, field: str, value, allow_null: bool = False) -> str | None:
    """驗證並正規化一個新值。allow_null 給「還原」用：設施與開放時間可還原成不存在。"""
    if value is not None:
        value = str(value).strip()
    if field in TEXT_FIELDS:
        max_len, nullable = TEXT_FIELDS[field]
        if not value:
            if nullable:
                return None
            raise HTTPException(400, f"{field} 不可為空")
        if max_len and len(value) > max_len:
            raise HTTPException(400, f"{field} 長度不可超過 {max_len}")
        return value
    if field in ("latitude", "longitude"):
        limit = 90 if field == "latitude" else 180
        try:
            number = Decimal(value)
        except (InvalidOperation, TypeError):
            raise HTTPException(400, f"{field} 必須是數字")
        if not number.is_finite() or abs(number) > limit:
            raise HTTPException(400, f"{field} 超出範圍")
        return f"{number:.6f}"
    if field == "category_id":
        if not value or not value.isdigit() or conn.execute(
                "SELECT 1 FROM toilet_category WHERE category_id = %s", (int(value),)).fetchone() is None:
            raise HTTPException(400, "category_id 不存在")
        return str(int(value))
    if field == "operation_status":
        if value not in OPERATION_STATUS:
            raise HTTPException(400, "operation_status 不合法")
        return value
    kind, _, key = field.partition(":")
    if kind == "amenity" and key.isdigit():
        if conn.execute("SELECT 1 FROM amenity WHERE amenity_id = %s", (int(key),)).fetchone() is None:
            raise HTTPException(400, f"設施 {key} 不存在")
        if value is None and allow_null:
            return None
        if value not in AVAILABILITY:
            raise HTTPException(400, "設施狀態不合法")
        return value
    if kind == "hours" and key in list("0123456"):
        return ",".join(f"{o}-{c}" for o, c in parse_hours(value or ""))
    raise HTTPException(400, f"不支援的欄位：{field}")


def current_value(conn, toilet: dict, field: str) -> str | None:
    """欄位目前的值，轉成與 normalize 相同的字串格式。"""
    if field in ("latitude", "longitude"):
        return f"{toilet[field]:.6f}"
    if field in SCALAR_FIELDS:
        return None if toilet[field] is None else str(toilet[field])
    kind, _, key = field.partition(":")
    if kind == "amenity":
        row = conn.execute(
            "SELECT availability_status FROM toilet_amenity WHERE toilet_id = %s AND amenity_id = %s",
            (toilet["toilet_id"], int(key)),
        ).fetchone()
        return row["availability_status"] if row else None
    rows = conn.execute(
        """
        SELECT to_char(open_time, 'HH24:MI') AS o, to_char(close_time, 'HH24:MI') AS c
        FROM opening_hours
        WHERE toilet_id = %s AND weekday = %s
        ORDER BY period_no
        """,
        (toilet["toilet_id"], int(key)),
    ).fetchall()
    return ",".join(f"{r['o']}-{r['c']}" for r in rows)


def _canonical_hours(value: str | None) -> str | None:
    """舊約定的關閉時間 23:59 視為 24:00（"00:00-23:59" 與 "00:00-24:00" 都是全天開放）。"""
    if not value:
        return None
    periods = []
    for part in value.split(","):
        open_time, _, close_time = part.strip().partition("-")
        periods.append(f"{open_time}-{'24:00' if close_time == '23:59' else close_time}")
    return ",".join(periods)


def same_value(field: str, a: str | None, b: str | None) -> bool:
    """兩個以 normalize／current_value 格式表示的值是否相同。空字串與 NULL 視為相同。"""
    if field.startswith("hours:"):
        return _canonical_hours(a) == _canonical_hours(b)
    return (a or None) == (b or None)


def find_conflicts(conn, toilet: dict, items, expected_key: str) -> list[dict]:
    """每個 item 的 item[expected_key] 與欄位目前的值不同者，列為衝突。

    核准建議時 expected_key 為 old_value（建議者送出時看到的值）；還原時為 new_value
    （該次修改寫入的值）。不同代表之後已有其他修改。呼叫者須已鎖住 toilet 列或確認過 version，
    比對所依據的資料才不會在套用前又被改掉。
    """
    conflicts = []
    for item in items:
        field = item["field_name"]
        current = current_value(conn, toilet, field)
        if not same_value(field, item[expected_key], current):
            conflicts.append({"field_name": field, "expected": item[expected_key],
                              "current_value": current, "new_value": item["new_value"]})
    return conflicts


def build_items(conn, toilet: dict, changes: list[tuple[str, str | None]],
                allow_null: bool = False) -> list[tuple[str, str | None, str | None]]:
    """changes -> [(field_name, old_value, new_value)]，去掉沒有實際變更的項目。"""
    seen, items = set(), []
    for field, raw in changes:
        if field in seen:
            raise HTTPException(400, f"欄位重複：{field}")
        seen.add(field)
        new = normalize(conn, field, raw, allow_null)
        old = current_value(conn, toilet, field)
        if (old or None) != (new or None):
            items.append((field, old, new))
    if not items:
        raise HTTPException(400, "沒有任何變更")
    return items


def insert_revision(conn, toilet_id: int, submitted_by: int, revision_type: str,
                    revision_status: str, items) -> int:
    revision_id = conn.execute(
        """
        INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status)
        VALUES (%s, %s, %s, %s)
        RETURNING revision_id
        """,
        (toilet_id, submitted_by, revision_type, revision_status),
    ).fetchone()["revision_id"]
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO toilet_revision_item (revision_id, item_no, field_name, old_value, new_value)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [(revision_id, no, f, old, new) for no, (f, old, new) in enumerate(items, 1)],
        )
    return revision_id


def apply_items(conn, toilet_id: int, items, actor_id: int, expected_version: int | None) -> int:
    """把修改項目寫進正式資料，回傳新的 version。須在呼叫者的 transaction 內執行。

    [併行控制] Optimistic Locking：expected_version 不為 None 時，UPDATE 帶 `AND version = %s`；
    若另一個 transaction 已先改過（version 已 +1），這裡影響 0 列 -> 409，避免 Lost Update。
    設施與開放時間不在 toilet 表上，但同樣讓 version +1，所以它們也受同一把樂觀鎖保護。
    expected_version 為 None 用於核准建議：呼叫者已用 SELECT ... FOR UPDATE 鎖住 toilet 列。
    """
    sets, params = [], []
    for field, _old, new in items:
        if field in SCALAR_FIELDS:
            if field in ("latitude", "longitude"):
                new = Decimal(new)
            elif field == "category_id":
                new = int(new)
            sets.append(f"{field} = %s")  # field 已通過白名單
            params.append(new)
    sql = (f"UPDATE toilet SET {''.join(s + ', ' for s in sets)}"
           "version = version + 1, updated_at = now() WHERE toilet_id = %s")
    params.append(toilet_id)
    if expected_version is not None:
        sql += " AND version = %s"
        params.append(expected_version)
    row = conn.execute(sql + " RETURNING version", params).fetchone()
    if row is None:
        raise HTTPException(409, "資料已被其他人修改，請重新載入後再試")

    for field, _old, new in items:
        kind, _, key = field.partition(":")
        if kind == "amenity":
            if new is None:
                conn.execute("DELETE FROM toilet_amenity WHERE toilet_id = %s AND amenity_id = %s",
                             (toilet_id, int(key)))
            else:
                conn.execute(
                    """
                    INSERT INTO toilet_amenity (toilet_id, amenity_id, availability_status, updated_by)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (toilet_id, amenity_id) DO UPDATE
                    SET availability_status = EXCLUDED.availability_status,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = now()
                    """,
                    (toilet_id, int(key), new, actor_id),
                )
        elif kind == "hours":
            conn.execute("DELETE FROM opening_hours WHERE toilet_id = %s AND weekday = %s",
                         (toilet_id, int(key)))
            for no, (open_time, close_time) in enumerate(parse_hours(new or ""), 1):
                conn.execute(
                    """
                    INSERT INTO opening_hours (toilet_id, weekday, period_no, open_time, close_time)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (toilet_id, int(key), no, open_time, close_time),
                )
    return row["version"]


def edit_mode(conn, toilet_id: int, account_id: int) -> str:
    """'direct'（未認領）、'manager'（呼叫者是該廁所的 Manager）或 'suggest'。"""
    row = conn.execute(
        """
        SELECT tm.unit_id,
               EXISTS (SELECT 1
                       FROM unit_member um
                       JOIN managing_unit mu ON mu.unit_id = um.unit_id
                       WHERE um.unit_id = tm.unit_id AND um.account_id = %s
                         AND um.member_status = 'Active'
                         AND mu.verification_status = 'Verified') AS is_manager
        FROM toilet_management tm
        WHERE tm.toilet_id = %s AND tm.management_status = 'Active'
        """,
        (account_id, toilet_id),
    ).fetchone()
    if row is None:
        return "direct"
    return "manager" if row["is_manager"] else "suggest"

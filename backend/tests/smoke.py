"""端對端 smoke test：打真的跑起來的 API，含併行控制情境。

    cd backend && .venv/bin/uvicorn app.main:app --port 8000      # 另一個終端機
    cd backend && .venv/bin/python tests/smoke.py

所有測試資料都以 apitest_ 開頭，結束時（以及開始前）會清掉；不會動到其他資料。
"""
import base64
import os
import sys
import threading
import time
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import DATABASE_URL, MONGO_DB, MONGO_URL, REPORT_HIDE_THRESHOLD, UPLOAD_DIR  # noqa: E402
from app.errors import constraint_error  # noqa: E402
from app.sql_common import open_at  # noqa: E402

BASE = os.getenv("API_BASE", "http://localhost:8000")
PREFIX = "apitest_"
PASSWORD = "password123"
LAT, LNG = 23.9, 120.0          # 臺灣海峽上，附近不會有別的廁所
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

client = httpx.Client(base_url=BASE, timeout=30)
results: list[tuple[bool, str]] = []


def check(name: str, cond: bool, info="") -> bool:
    results.append((bool(cond), name))
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"   <- {info}" if not cond and info != "" else ""))
    return bool(cond)


def call(method: str, path: str, token: str | None = None, **kw) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.request(method, path, headers=headers, **kw)


def expect(name: str, resp: httpx.Response, status: int):
    check(f"{name} -> {status}", resp.status_code == status, f"{resp.status_code} {resp.text[:200]}")
    try:
        return resp.json() if resp.content else None
    except ValueError:
        return None


def race(name: str, calls, want: list[int]) -> list[httpx.Response]:
    """用 Barrier 讓多個請求同時送出，檢查狀態碼的組合（不論順序）。"""
    barrier = threading.Barrier(len(calls))
    out: list = [None] * len(calls)

    def run(i, fn):
        with httpx.Client(base_url=BASE, timeout=30) as c:
            barrier.wait()
            out[i] = fn(c)

    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(r.status_code for r in out)
    check(f"[併行] {name} -> {sorted(want)}", codes == sorted(want), f"{codes} {[r.text[:120] for r in out]}")
    return out


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def db():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True)


def db_one(sql: str, *params):
    with db() as conn:
        return conn.execute(sql, params).fetchone()


def cleanup() -> None:
    like = PREFIX.replace("_", r"\_") + "%"
    with db() as conn:
        acc = [r["account_id"] for r in conn.execute(
            "SELECT account_id FROM user_account WHERE email LIKE %s", (like,))]
        units = [r["unit_id"] for r in conn.execute(
            "SELECT unit_id FROM managing_unit WHERE unit_name LIKE %s", (like,))]
        toi = [r["toilet_id"] for r in conn.execute(
            "SELECT toilet_id FROM toilet WHERE created_by = ANY(%s::bigint[])", (acc,))]
        files = [r["file_url"] for r in conn.execute(
            "SELECT file_url FROM photo WHERE toilet_id = ANY(%s::bigint[]) OR uploaded_by = ANY(%s::bigint[])",
            (toi, acc))]
        with conn.transaction():
            p = {"acc": acc, "toi": toi, "units": units}
            for sql in (
                "DELETE FROM report WHERE reported_by = ANY(%(acc)s::bigint[]) OR toilet_id = ANY(%(toi)s::bigint[])",
                """DELETE FROM review_reply WHERE replied_by = ANY(%(acc)s::bigint[]) OR review_id IN (
                       SELECT review_id FROM review
                       WHERE toilet_id = ANY(%(toi)s::bigint[]) OR account_id = ANY(%(acc)s::bigint[]))""",
                "DELETE FROM review WHERE toilet_id = ANY(%(toi)s::bigint[]) OR account_id = ANY(%(acc)s::bigint[])",
                "DELETE FROM photo WHERE toilet_id = ANY(%(toi)s::bigint[]) OR uploaded_by = ANY(%(acc)s::bigint[])",
                "DELETE FROM favorite WHERE toilet_id = ANY(%(toi)s::bigint[]) OR account_id = ANY(%(acc)s::bigint[])",
                "DELETE FROM announcement WHERE toilet_id = ANY(%(toi)s::bigint[]) OR authored_by = ANY(%(acc)s::bigint[])",
                """DELETE FROM toilet_revision WHERE toilet_id = ANY(%(toi)s::bigint[])
                       OR submitted_by = ANY(%(acc)s::bigint[]) OR reviewed_by = ANY(%(acc)s::bigint[])""",
                "DELETE FROM toilet_amenity WHERE toilet_id = ANY(%(toi)s::bigint[])",
                "DELETE FROM opening_hours WHERE toilet_id = ANY(%(toi)s::bigint[])",
                """DELETE FROM toilet_management WHERE toilet_id = ANY(%(toi)s::bigint[])
                       OR unit_id = ANY(%(units)s::bigint[]) OR claimed_by = ANY(%(acc)s::bigint[])""",
                "DELETE FROM toilet WHERE toilet_id = ANY(%(toi)s::bigint[])",
                "DELETE FROM unit_member WHERE account_id = ANY(%(acc)s::bigint[]) OR unit_id = ANY(%(units)s::bigint[])",
                "DELETE FROM managing_unit WHERE unit_id = ANY(%(units)s::bigint[])",
                "DELETE FROM user_account WHERE account_id = ANY(%(acc)s::bigint[])",
            ):
                conn.execute(sql, p)
    for url in files:
        (UPLOAD_DIR / Path(url).name).unlink(missing_ok=True)
    try:
        from pymongo import MongoClient
        if acc:
            MongoClient(MONGO_URL, serverSelectionTimeoutMS=1000)[MONGO_DB]["events"].delete_many(
                {"account_id": {"$in": acc}})
    except Exception:
        pass


def main() -> None:
    cleanup()
    print("== 帳號")
    tok: dict[str, str] = {}
    ids: dict[str, int] = {}
    for name in ("u1", "u2", "u3", "u4", "m1", "m2", "m3"):
        body = {"email": f"{PREFIX}{name}@example.com", "password": PASSWORD, "display_name": f"{PREFIX}{name}"}
        r = call("POST", "/auth/register", json=body)
        if name == "u1":
            data = expect("register", r, 200)
            check("register 回傳 token 與 account", bool(data and data.get("token") and data["account"]["email"] == body["email"]), data)
        tok[name], ids[name] = r.json()["token"], r.json()["account"]["account_id"]
    expect("register 重複 email", call("POST", "/auth/register", json={
        "email": f"{PREFIX}u1@example.com", "password": PASSWORD, "display_name": "x"}), 409)
    expect("register 格式錯誤", call("POST", "/auth/register", json={"email": "bad"}), 400)
    expect("login 密碼錯誤", call("POST", "/auth/login", json={"email": f"{PREFIX}u1@example.com", "password": "nope"}), 401)
    data = expect("login", call("POST", "/auth/login", json={"email": f"{PREFIX}u1@example.com", "password": PASSWORD}), 200)
    tok["u1"] = data["token"]
    expect("GET /me 未登入", call("GET", "/me"), 401)
    data = expect("GET /me", call("GET", "/me", tok["u1"]), 200)
    check("一般使用者 is_manager = false", data["is_manager"] is False and data["units"] == [], data)
    data = expect("PATCH /me", call("PATCH", "/me", tok["u1"], json={"display_name": f"{PREFIX}u1改"}), 200)
    check("display_name 已更新", data["display_name"] == f"{PREFIX}u1改", data)
    expect("POST /me/password 舊密碼錯誤", call("POST", "/me/password", tok["u1"], json={"old_password": "x", "new_password": "newpass123"}), 400)
    expect("POST /me/password", call("POST", "/me/password", tok["u1"], json={"old_password": PASSWORD, "new_password": "newpass123"}), 204)
    expect("新密碼可登入", call("POST", "/auth/login", json={"email": f"{PREFIX}u1@example.com", "password": "newpass123"}), 200)

    # Manager：m1 屬於單位 A，m3 屬於單位 B，m2 兩個單位都屬於（之後用來做「兩個 Manager 同時核准」）
    with db() as conn:
        unit = {}
        for key in ("A", "B"):
            unit[key] = conn.execute(
                "INSERT INTO managing_unit (unit_name, verification_status) VALUES (%s, 'Verified') RETURNING unit_id",
                (f"{PREFIX}unit_{key}",)).fetchone()["unit_id"]
        pending_unit = conn.execute(
            "INSERT INTO managing_unit (unit_name, verification_status) VALUES (%s, 'Pending') RETURNING unit_id",
            (f"{PREFIX}unit_pending",)).fetchone()["unit_id"]
        for who, key in (("m1", "A"), ("m2", "A"), ("m2", "B"), ("m3", "B")):
            conn.execute("INSERT INTO unit_member (account_id, unit_id) VALUES (%s, %s)", (ids[who], unit[key]))
        conn.execute("INSERT INTO unit_member (account_id, unit_id) VALUES (%s, %s)", (ids["u4"], pending_unit))
    data = expect("GET /me (manager)", call("GET", "/me", tok["m1"]), 200)
    check("Manager is_manager = true 且帶出單位", data["is_manager"] and [u["unit_id"] for u in data["units"]] == [unit["A"]], data)
    data = call("GET", "/me", tok["u4"]).json()
    check("未驗證單位的成員不是 Manager", data["is_manager"] is False, data)

    print("== 參考資料與新增廁所")
    meta = expect("GET /meta", call("GET", "/meta"), 200)
    check("meta 有類別、設施、門檻", bool(meta["categories"]) and bool(meta["amenities"]) and meta["report_threshold"] == REPORT_HIDE_THRESHOLD, meta)
    cat1, cat2 = meta["categories"][0]["category_id"], meta["categories"][1]["category_id"]
    am1, am2 = meta["amenities"][0]["amenity_id"], meta["amenities"][1]["amenity_id"]
    new_toilet = {
        "toilet_name": f"{PREFIX}測試廁所", "address": f"{PREFIX}測試路 1 號", "latitude": LAT, "longitude": LNG,
        "category_id": cat1, "floor_description": "1F", "description": None,
        "amenities": [{"amenity_id": am1, "availability_status": "Available"}],
        # 全天開放：半開區間 [00:00, 24:00)
        "opening_hours": [{"weekday": d, "period_no": 1, "open_time": "00:00", "close_time": "24:00"} for d in range(7)],
    }
    expect("POST /toilets 未登入", call("POST", "/toilets", json=new_toilet), 401)
    expect("POST /toilets 類別不存在", call("POST", "/toilets", tok["u1"], json={**new_toilet, "category_id": 999999}), 400)
    data = expect("POST /toilets", call("POST", "/toilets", tok["u1"], json=new_toilet), 201)
    tid = data["toilet_id"]
    d = expect("GET /toilets/{id}", call("GET", f"/toilets/{tid}", tok["u1"]), 200)
    check("詳細頁欄位完整", all(k in d for k in (
        "toilet_id", "toilet_name", "address", "latitude", "longitude", "category_id", "category_name",
        "official_grade", "operation_status", "avg_rating", "review_count", "is_claimed", "city_name",
        "district_name", "district_id", "floor_description", "description", "visibility_status", "version",
        "created_at", "updated_at", "amenities", "opening_hours", "management", "announcements",
        "photo_count", "is_favorite", "my_review", "can_manage")), sorted(d))
    check("新廁所：未認領、version 1、7 筆開放時間、1 項設施",
          d["is_claimed"] is False and d["management"] is None and d["version"] == 1
          and len(d["opening_hours"]) == 7 and d["opening_hours"][0]["open_time"] == "00:00"
          and d["opening_hours"][0]["close_time"] == "24:00"
          and len(d["amenities"]) == 1 and d["avg_rating"] is None and d["review_count"] == 0, d)
    expect("GET /toilets/{id} 不存在", call("GET", "/toilets/999999999"), 404)

    print("== 搜尋")
    expect("GET /toilets 沒給條件", call("GET", "/toilets"), 400)
    data = expect("GET /toilets 附近", call("GET", "/toilets", params={"lat": LAT, "lng": LNG, "radius": 200}), 200)
    check("附近搜尋找到且帶 distance_m", [i["toilet_id"] for i in data["items"]] == [tid] and data["items"][0]["distance_m"] == 0, data)
    data = call("GET", "/toilets", params={"lat": LAT + 0.01, "lng": LNG, "radius": 500}).json()
    check("半徑外不回傳", data["items"] == [], data)
    data = call("GET", "/toilets", params={"lat": LAT + 0.01, "lng": LNG, "radius": 1500}).json()
    check("distance_m 約 1113 公尺", len(data["items"]) == 1 and abs(data["items"][0]["distance_m"] - 1113) < 15, data)
    data = expect("GET /toilets 關鍵字", call("GET", "/toilets", params={"q": f"{PREFIX}測試廁"}), 200)
    check("關鍵字搜尋找到", [i["toilet_id"] for i in data["items"]] == [tid], data)
    check("只給 q 時不帶 distance_m", data["items"][0].get("distance_m") is None, data)
    # 台／臺正規化與萬用字元跳脫。這間由 u3 新增，位置遠離其他測試的搜尋半徑
    tai = expect("POST /toilets（臺大測試站）", call("POST", "/toilets", tok["u3"], json={
        **new_toilet, "toilet_name": f"{PREFIX}臺大測試站", "latitude": LAT + 0.05, "longitude": LNG}), 201)["toilet_id"]
    for kw in (f"{PREFIX}台大測試", f"{PREFIX}臺大測試"):
        data = call("GET", "/toilets", params={"q": kw}).json()
        check(f"關鍵字「{kw}」找到臺大測試站", [i["toilet_id"] for i in data["items"]] == [tai], data)
    data = call("GET", "/toilets", params={"q": f"{PREFIX}%"}).json()
    check("關鍵字中的 % 照字面比對（找不到）", data["items"] == [], data)
    data = call("GET", "/toilets", params={"q": f"{PREFIX}測試廁"}).json()
    check("原有關鍵字仍只回傳原廁所", [i["toilet_id"] for i in data["items"]] == [tid], data)
    for label, params, found in (
        ("類別符合", {"category_id": cat1}, True), ("類別不符", {"category_id": cat2}, False),
        ("設施符合", {"amenity_ids": str(am1)}, True), ("設施須全部具備", {"amenity_ids": f"{am1},{am2}"}, False),
        ("目前開放", {"open_now": "true"}, True), ("最低評分（尚無評論）", {"min_rating": 1}, False),
    ):
        data = call("GET", "/toilets", params={"lat": LAT, "lng": LNG, "radius": 200, **params}).json()
        check(f"篩選：{label}", (len(data["items"]) == 1) == found, data)

    print("== 未認領廁所的直接編輯")
    rv = lambda token, version, changes: call("POST", f"/toilets/{tid}/revisions", token, json={  # noqa: E731
        "version": version, "changes": [{"field_name": f, "new_value": v} for f, v in changes]})
    data = expect("POST revisions (DirectUserEdit)", rv(tok["u2"], 1, [
        ("address", f"{PREFIX}新地址"), ("operation_status", "TemporarilyClosed"),
        (f"amenity:{am2}", "Available"), ("hours:1", "08:00-12:00,13:00-17:00"), ("hours:0", "")]), 201)
    check("直接套用且 version +1", data["revision_type"] == "DirectUserEdit" and data["revision_status"] == "Applied" and data["version"] == 2, data)
    rid1 = data["revision_id"]
    d = call("GET", f"/toilets/{tid}").json()
    mon = [h for h in d["opening_hours"] if h["weekday"] == 1]
    check("正式資料已更新（地址、狀態、設施、開放時間）",
          d["address"] == f"{PREFIX}新地址" and d["operation_status"] == "TemporarilyClosed" and len(d["amenities"]) == 2
          and [(h["open_time"], h["close_time"]) for h in mon] == [("08:00", "12:00"), ("13:00", "17:00")]
          and not [h for h in d["opening_hours"] if h["weekday"] == 0], d)
    expect("version 過期", rv(tok["u1"], 1, [("address", "x")]), 409)
    expect("欄位不支援", rv(tok["u1"], 2, [("created_by", "1")]), 400)
    expect("開放時間格式錯誤", rv(tok["u1"], 2, [("hours:1", "17:00-08:00")]), 400)
    expect("沒有實際變更", rv(tok["u1"], 2, [("address", f"{PREFIX}新地址")]), 400)
    data = expect("GET revisions", call("GET", f"/toilets/{tid}/revisions"), 200)
    item = {i["field_name"]: i for i in data["items"][0]["items"]}
    check("修改紀錄保留前後值", data["items"][0]["revision_id"] == rid1 and data["items"][0]["submitter_name"] == f"{PREFIX}u2"
          and item["address"]["old_value"] == f"{PREFIX}測試路 1 號" and item["address"]["new_value"] == f"{PREFIX}新地址"
          and item[f"amenity:{am2}"]["old_value"] is None and item["hours:0"]["old_value"] == "00:00-24:00", data["items"][0])
    expect("revert version 過期", call("POST", f"/toilets/{tid}/revisions/{rid1}/revert", tok["u1"], json={"version": 1}), 409)
    data = expect("POST revert", call("POST", f"/toilets/{tid}/revisions/{rid1}/revert", tok["u1"], json={"version": 2}), 201)
    d = call("GET", f"/toilets/{tid}").json()
    check("還原後回到原值", data["version"] == 3 and d["address"] == f"{PREFIX}測試路 1 號" and d["operation_status"] == "Open"
          and len(d["amenities"]) == 1 and len(d["opening_hours"]) == 7, d)

    out = race("兩人同時以相同 version 直接修改", [
        lambda c: c.post(f"/toilets/{tid}/revisions", headers=auth(tok["u1"]), json={"version": 3, "changes": [{"field_name": "description", "new_value": "A 的版本"}]}),
        lambda c: c.post(f"/toilets/{tid}/revisions", headers=auth(tok["u2"]), json={"version": 3, "changes": [{"field_name": "description", "new_value": "B 的版本"}]}),
    ], [201, 409])
    d = call("GET", f"/toilets/{tid}").json()
    winner = next((r.json() for r in out if r.status_code == 201), {})
    check("只有一方寫入、version 只 +1", d["version"] == 4 and winner.get("version") == 4 and d["description"] in ("A 的版本", "B 的版本"), d)

    print("== 開放時間：半開區間與 24:00")
    data = expect("hours:1 = 08:00-24:00", rv(tok["u1"], 4, [("hours:1", "08:00-24:00")]), 201)
    mon = [(h["open_time"], h["close_time"]) for h in call("GET", f"/toilets/{tid}").json()["opening_hours"] if h["weekday"] == 1]
    check("24:00 存入並以 HH:MM 讀回", data["version"] == 5 and mon == [("08:00", "24:00")], mon)
    for bad in ("24:00-08:00", "08:00-24:01", "24:00-24:00", "08:00-12:00,11:00-13:00"):
        expect(f"hours:1 = {bad}", rv(tok["u1"], 5, [("hours:1", bad)]), 400)
    data = expect("相鄰時段不算重疊 08:00-12:00,12:00-17:00", rv(tok["u1"], 5, [("hours:1", "08:00-12:00,12:00-17:00")]), 201)
    expect("新增廁所：同一天時段重疊", call("POST", "/toilets", tok["u1"], json={**new_toilet, "opening_hours": [
        {"weekday": 1, "period_no": 1, "open_time": "08:00", "close_time": "12:00"},
        {"weekday": 1, "period_no": 2, "open_time": "11:00", "close_time": "13:00"}]}), 400)
    # 歷史紀錄中的舊約定 00:00-23:59 仍可還原：直接寫入一筆舊格式的修改紀錄後還原它
    with db() as conn:
        with conn.transaction():
            conn.execute("DELETE FROM opening_hours WHERE toilet_id = %s AND weekday = 2", (tid,))
            conn.execute("INSERT INTO opening_hours VALUES (%s, 2, 1, '09:00', '10:00')", (tid,))
            legacy = conn.execute(
                """INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status)
                   VALUES (%s, %s, 'DirectUserEdit', 'Applied') RETURNING revision_id""",
                (tid, ids["u2"])).fetchone()["revision_id"]
            conn.execute("INSERT INTO toilet_revision_item VALUES (%s, 1, 'hours:2', '00:00-23:59', '09:00-10:00')", (legacy,))
    data = expect("還原舊約定 00:00-23:59 的紀錄", call("POST", f"/toilets/{tid}/revisions/{legacy}/revert", tok["u1"], json={"version": 6}), 201)
    tue = [(h["open_time"], h["close_time"]) for h in call("GET", f"/toilets/{tid}").json()["opening_hours"] if h["weekday"] == 2]
    check("還原後為 00:00-23:59", tue == [("00:00", "23:59")], tue)

    # 還原衝突：該次修改的欄位之後已被再修改，就不能還原（版本號一律以 GET 讀取）
    cur = lambda: call("GET", f"/toilets/{tid}").json()  # noqa: E731
    revert = lambda rid: call("POST", f"/toilets/{tid}/revisions/{rid}/revert", tok["u1"],  # noqa: E731
                              json={"version": cur()["version"]})
    desc0 = cur()["description"]
    rev_x = expect("u1 修改 description 為 X", rv(tok["u1"], cur()["version"], [("description", "X")]), 201)["revision_id"]
    rev_y = expect("u2 修改 description 為 Y", rv(tok["u2"], cur()["version"], [("description", "Y")]), 201)["revision_id"]
    resp = expect("還原 X（之後已被改成 Y）", revert(rev_x), 409)
    detail = (resp or {}).get("detail")
    check("還原衝突：回應列出衝突欄位，description 仍為 Y",
          isinstance(detail, dict) and detail.get("conflicts") == [
              {"field_name": "description", "expected": "X", "current_value": "Y", "new_value": "X"}]
          and cur()["description"] == "Y", (resp, cur()["description"]))
    expect("還原 Y", revert(rev_y), 201)
    check("還原 Y 後 description 為 X", cur()["description"] == "X", cur()["description"])
    expect("再還原 X", revert(rev_x), 201)
    check("還原 X 後回到 X 之前的值", cur()["description"] == desc0, (desc0, cur()["description"]))
    expect("再還原 Y 一次（目前值已不是 Y）", revert(rev_y), 409)
    # 以固定時間驗證 open_now 的判斷（與 API 用的是同一段 SQL：sql_common.open_at）
    with db() as conn:
        with conn.transaction():
            probe = conn.execute(
                """INSERT INTO toilet (district_id, category_id, created_by, toilet_name, address, latitude, longitude)
                   SELECT district_id, category_id, %s, %s, 'x', 0, 0 FROM toilet LIMIT 1 RETURNING toilet_id""",
                (ids["u4"], f"{PREFIX}時段測試")).fetchone()["toilet_id"]   # u4：不影響後面 u1 的「我的貢獻」斷言
            conn.execute("INSERT INTO opening_hours VALUES (%s, 3, 1, '10:00', '11:00'), (%s, 4, 1, '00:00', '24:00')",
                         (probe, probe))
        for dow, tod, want in ((3, "09:59:59", False), (3, "10:00", True), (3, "10:59:59", True), (3, "11:00", False),
                               (4, "00:00", True), (4, "23:59:30", True), (4, "23:59:59.999", True)):
            got = conn.execute(f"SELECT {open_at('%s', '%s::time')} AS ok FROM toilet t WHERE t.toilet_id = %s",
                               (dow, tod, tod, probe)).fetchone()["ok"]
            check(f"[10:00,11:00) / [00:00,24:00) 星期{dow} {tod} 開放 = {want}", got is want, got)

    print("== 評論、照片、收藏")
    r = lambda token, **body: call("PUT", f"/toilets/{tid}/review", token, json=body)  # noqa: E731
    expect("PUT review 評分超出範圍", r(tok["u2"], rating=6, content="x"), 400)
    data = expect("PUT review", r(tok["u2"], rating=2, content="有點髒"), 200)
    review_u2 = data["review_id"]
    data = expect("PUT review 更新", r(tok["u2"], rating=4, content="改善了"), 200)
    check("更新是同一則評論", data["review_id"] == review_u2 and data["rating"] == 4 and data["reply"] is None, data)
    review_u3 = r(tok["u3"], rating=5, content="很乾淨").json()["review_id"]
    d = call("GET", f"/toilets/{tid}", tok["u2"]).json()
    check("平均評分即時計算、my_review 帶出", d["avg_rating"] == 4.5 and d["review_count"] == 2 and d["my_review"]["review_id"] == review_u2, d)
    data = call("GET", "/toilets", params={"lat": LAT, "lng": LNG, "radius": 200, "min_rating": 4.6}).json()
    check("最低評分篩選", data["items"] == [], data)
    expect("DELETE review", call("DELETE", f"/toilets/{tid}/review", tok["u2"]), 204)
    expect("DELETE review 已刪除", call("DELETE", f"/toilets/{tid}/review", tok["u2"]), 404)
    data = expect("GET reviews", call("GET", f"/toilets/{tid}/reviews"), 200)
    check("刪除的評論不顯示、不計分", [i["review_id"] for i in data["items"]] == [review_u3] and call("GET", f"/toilets/{tid}").json()["avg_rating"] == 5.0, data)
    data = r(tok["u2"], rating=3, content="重新評論").json()
    check("重新發表沿用同一筆並回到 Active", data["review_id"] == review_u2 and data["review_status"] == "Active", data)

    up = lambda token, name="a.png", ctype="image/png": call(  # noqa: E731
        "POST", f"/toilets/{tid}/photos", token, files={"file": (name, PNG, ctype)}, data={"caption": "門口"})
    expect("POST photo 非圖片", up(tok["u2"], "a.txt", "text/plain"), 400)
    photo = expect("POST photo", up(tok["u2"]), 201)
    check("照片物件與檔案可讀取", photo["caption"] == "門口" and photo["display_name"] == f"{PREFIX}u2"
          and client.get(photo["file_url"]).content == PNG, photo)
    data = expect("GET photos", call("GET", f"/toilets/{tid}/photos"), 200)
    check("照片列表", [p["photo_id"] for p in data["items"]] == [photo["photo_id"]] and call("GET", f"/toilets/{tid}").json()["photo_count"] == 1, data)
    expect("DELETE photo 非本人", call("DELETE", f"/photos/{photo['photo_id']}", tok["u3"]), 404)
    expect("DELETE photo", call("DELETE", f"/photos/{photo['photo_id']}", tok["u2"]), 204)
    check("刪除後不顯示", call("GET", f"/toilets/{tid}/photos").json()["items"] == [])
    blank = call("POST", f"/toilets/{tid}/photos", tok["u2"], files={"file": ("b.png", PNG, "image/png")}, data={"caption": ""})
    check("照片 caption 空字串存成 NULL", blank.status_code == 201 and blank.json()["caption"] is None, blank.text)
    call("DELETE", f"/photos/{blank.json()['photo_id']}", tok["u2"])
    photo_u3 = up(tok["u3"]).json()["photo_id"]

    expect("PUT favorite", call("PUT", f"/favorites/{tid}", tok["u2"]), 204)
    expect("PUT favorite 重複", call("PUT", f"/favorites/{tid}", tok["u2"]), 204)
    expect("PUT favorite 不存在的廁所", call("PUT", "/favorites/999999999", tok["u2"]), 404)
    data = expect("GET /me/favorites", call("GET", "/me/favorites", tok["u2"]), 200)
    check("收藏清單與 is_favorite", [i["toilet_id"] for i in data["items"]] == [tid] and call("GET", f"/toilets/{tid}", tok["u2"]).json()["is_favorite"], data)
    for mode, query in [("附近", {"lat": LAT, "lng": LNG, "radius": 200}), ("關鍵字", {"q": PREFIX})]:
        for who, token, selected in [("本人", tok["u2"], True), ("其他帳號", tok["u3"], False), ("未登入", None, False)]:
            rows = call("GET", "/toilets", token, params=query).json()["items"]
            found = next((t for t in rows if t["toilet_id"] == tid), None)
            check(f"{mode}搜尋收藏狀態（{who}）", found is not None and found.get("is_favorite") is selected, found)
    expect("DELETE favorite", call("DELETE", f"/favorites/{tid}", tok["u2"]), 204)
    check("移出後清單為空", call("GET", "/me/favorites", tok["u2"]).json()["items"] == [])
    rows = call("GET", "/toilets", tok["u2"], params={"q": PREFIX}).json()["items"]
    check("取消收藏後搜尋狀態更新", any(t["toilet_id"] == tid and t.get("is_favorite") is False for t in rows), rows)

    print("== 認領")
    expect("一般使用者呼叫 manager API", call("GET", "/manager/toilets", tok["u1"]), 403)
    expect("認領：不屬於該單位", call("POST", "/manager/claims", tok["m1"], json={"toilet_id": tid, "unit_id": unit["B"]}), 403)
    expect("認領：廁所不存在", call("POST", "/manager/claims", tok["m1"], json={"toilet_id": 999999999, "unit_id": unit["A"]}), 404)
    # 認領與直接修改交錯：先開一個尚未 commit 的「認領」transaction（已加版本號、已新增管理關係），
    # 此時送出的直接修改看不到這筆認領，會等在廁所的列鎖上；認領 commit 後它必須得到 409。
    before = call("GET", f"/toilets/{tid}", tok["u1"]).json()
    with db() as conn:
        n_rev = conn.execute("SELECT count(*) AS n FROM toilet_revision WHERE toilet_id = %s", (tid,)).fetchone()["n"]
    held = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    held.execute("UPDATE toilet SET version = version + 1 WHERE toilet_id = %s", (tid,))
    mid = held.execute("INSERT INTO toilet_management (toilet_id, unit_id) VALUES (%s, %s) RETURNING management_id",
                       (tid, unit["A"])).fetchone()["management_id"]
    box: list = []
    th = threading.Thread(target=lambda: box.append(call("POST", f"/toilets/{tid}/revisions", tok["u1"], json={
        "version": before["version"], "changes": [{"field_name": "description", "new_value": "認領當下送出的直接修改"}]})))
    th.start()
    try:
        time.sleep(0.8)
        check("直接修改等待認領的 transaction", th.is_alive())
        held.commit()
    finally:
        held.close()
        th.join()
    expect("認領 commit 後，交錯的直接修改被擋下", box[0], 409)
    after = call("GET", f"/toilets/{tid}", tok["u1"]).json()
    with db() as conn:
        n_rev2 = conn.execute("SELECT count(*) AS n FROM toilet_revision WHERE toilet_id = %s", (tid,)).fetchone()["n"]
        conn.execute("DELETE FROM toilet_management WHERE management_id = %s", (mid,))     # 復原成未認領
    check("被擋下的修改沒有寫入資料", after["description"] == before["description"] and n_rev2 == n_rev
          and after["version"] == before["version"] + 1, after)

    v_before = call("GET", f"/toilets/{tid}", tok["u1"]).json()["version"]
    out = race("兩個管理單位同時認領同一間廁所", [
        lambda c: c.post("/manager/claims", headers=auth(tok["m1"]), json={"toilet_id": tid, "unit_id": unit["A"]}),
        lambda c: c.post("/manager/claims", headers=auth(tok["m3"]), json={"toilet_id": tid, "unit_id": unit["B"]}),
    ], [201, 409])
    with db() as conn:
        active = conn.execute("SELECT unit_id FROM toilet_management WHERE toilet_id = %s AND management_status = 'Active'", (tid,)).fetchall()
    check("資料庫只有一筆 Active 管理關係", len(active) == 1, active)
    owner = "m1" if active[0]["unit_id"] == unit["A"] else "m3"       # 贏得認領的 Manager
    other = "m3" if owner == "m1" else "m1"
    # 認領會讓版本號加 1（失敗的一方已 rollback）：認領前載入的表單再送出直接修改會被擋下
    check("認領後 version 只 +1", call("GET", f"/toilets/{tid}", tok["u1"]).json()["version"] == v_before + 1)
    expect("認領前的 version 不能再直接修改", call("POST", f"/toilets/{tid}/revisions", tok[owner],
           json={"version": v_before, "changes": [{"field_name": "description", "new_value": "過期的表單"}]}), 409)
    expect("已被認領再認領", call("POST", "/manager/claims", tok[other], json={"toilet_id": tid, "unit_id": unit["B" if other == "m3" else "A"]}), 409)
    d = call("GET", f"/toilets/{tid}", tok[owner]).json()
    check("詳細頁顯示管理單位與 can_manage", d["is_claimed"] and d["management"]["unit_id"] == active[0]["unit_id"] and d["can_manage"]
          and call("GET", f"/toilets/{tid}", tok[other]).json()["can_manage"] is False, d)
    data = expect("GET /manager/toilets", call("GET", "/manager/toilets", tok[owner], params={"q": PREFIX}), 200)
    check("轄下廁所列表", [i["toilet_id"] for i in data["items"]] == [tid] and data["items"][0]["pending_revisions"] == 0 and "unit_name" in data["items"][0], data)
    check("其他單位看不到", call("GET", "/manager/toilets", tok[other]).json()["items"] == [])
    expect("GET /manager/toilets 指定非自己的單位", call("GET", "/manager/toilets", tok[owner], params={"unit_id": pending_unit}), 403)

    print("== 已認領廁所：建議與審核")
    version = call("GET", f"/toilets/{tid}").json()["version"]
    data = expect("POST revisions (UserSuggestion)", rv(tok["u3"], None, [("toilet_name", f"{PREFIX}建議的名稱"), (f"amenity:{am2}", "Available")]), 201)
    sug1 = data["revision_id"]
    d = call("GET", f"/toilets/{tid}").json()
    check("建議為 Pending，正式資料不變", data["revision_type"] == "UserSuggestion" and data["revision_status"] == "Pending"
          and d["toilet_name"] == f"{PREFIX}測試廁所" and d["version"] == version, (data, d["toilet_name"], d["version"]))
    expect("revert：已認領且非 Manager", call("POST", f"/toilets/{tid}/revisions/{rid1}/revert", tok["u3"], json={"version": version}), 403)
    data = expect("GET /manager/revisions", call("GET", "/manager/revisions", tok[owner], params={"status": "Pending"}), 200)
    check("待審核列表", [i["revision_id"] for i in data["items"]] == [sug1] and len(data["items"][0]["items"]) == 2, data)
    check("pending_revisions 計數", call("GET", "/manager/toilets", tok[owner]).json()["items"][0]["pending_revisions"] == 1)
    expect("非該廁所 Manager 核准", call("POST", f"/manager/revisions/{sug1}/approve", tok[other], json={}), 403)
    out = race("兩個 Manager 同時核准同一筆建議", [
        lambda c: c.post(f"/manager/revisions/{sug1}/approve", headers=auth(tok[owner]), json={"decision_note": "OK"}),
        lambda c: c.post(f"/manager/revisions/{sug1}/approve", headers=auth(tok["m2"]), json={"decision_note": "OK"}),
    ], [200, 409])
    d = call("GET", f"/toilets/{tid}").json()
    revs = call("GET", f"/toilets/{tid}/revisions").json()["items"]
    applied = next(x for x in revs if x["revision_id"] == sug1)
    check("核准後：正式資料更新、只套用一次、Revision 為 Applied",
          d["toilet_name"] == f"{PREFIX}建議的名稱" and d["version"] == version + 1 and len(d["amenities"]) == 2
          and applied["revision_status"] == "Applied" and applied["reviewer_name"] and applied["reviewed_at"] and applied["decision_note"] == "OK", (d, applied))
    expect("已處理的建議再核准", call("POST", f"/manager/revisions/{sug1}/approve", tok[owner], json={}), 409)
    sug2 = rv(tok["u3"], None, [("address", f"{PREFIX}亂改")]).json()["revision_id"]
    data = expect("POST reject", call("POST", f"/manager/revisions/{sug2}/reject", tok[owner], json={"decision_note": "資訊不正確"}), 200)
    check("拒絕後正式資料不變", data["revision_status"] == "Rejected" and call("GET", f"/toilets/{tid}").json()["address"] == f"{PREFIX}測試路 1 號", data)
    expect("已拒絕再拒絕", call("POST", f"/manager/revisions/{sug2}/reject", tok[owner]), 409)
    expect("核准不存在的建議", call("POST", "/manager/revisions/999999999/approve", tok[owner]), 404)
    sug3 = rv(tok["u3"], None, [("floor_description", "B1")]).json()["revision_id"]
    out = race("核准與拒絕同時送出", [
        lambda c: c.post(f"/manager/revisions/{sug3}/approve", headers=auth(tok[owner]), json={}),
        lambda c: c.post(f"/manager/revisions/{sug3}/reject", headers=auth(tok["m2"]), json={}),
    ], [200, 409])
    version = call("GET", f"/toilets/{tid}").json()["version"]
    data = expect("POST revisions (ManagerEdit)", rv(tok[owner], version, [("operation_status", "TemporarilyClosed")]), 201)
    check("Manager 直接修改", data["revision_type"] == "ManagerEdit" and data["revision_status"] == "Applied" and data["version"] == version + 1, data)
    expect("ManagerEdit version 過期", rv(tok[owner], version, [("operation_status", "Open")]), 409)
    rv(tok[owner], version + 1, [("operation_status", "Open")])
    data = expect("清空選填欄位（送空字串）", rv(tok[owner], version + 2, [("floor_description", ""), ("description", "")]), 201)
    d = call("GET", f"/toilets/{tid}").json()
    check("空字串存成 NULL", d["floor_description"] is None and d["description"] is None, (d["floor_description"], d["description"]))
    data = expect("amenity 設為 Unknown", rv(tok[owner], version + 3, [(f"amenity:{am2}", "Unknown")]), 201)
    check("Unknown 照存", {a["amenity_id"]: a["availability_status"] for a in call("GET", f"/toilets/{tid}").json()["amenities"]}[am2] == "Unknown")
    expect("GET reviews limit=100", call("GET", f"/toilets/{tid}/reviews", params={"limit": 100}), 200)
    for st in ("Pending", "Applied", "Rejected"):
        data = expect(f"GET /manager/revisions status={st}", call("GET", "/manager/revisions", tok[owner], params={"status": st}), 200)
        check(f"status={st} 只回該狀態", all(x["revision_status"] == st for x in data["items"]) and (st == "Pending" or data["items"]), data)
    expect("GET /manager/stats 指定 unit_id", call("GET", "/manager/stats", tok[owner], params={"unit_id": active[0]["unit_id"]}), 200)

    # 過期的建議：建議送出後，同一欄位已被 Manager 修改
    pending = lambda rid: next(x for x in call("GET", "/manager/revisions", tok[owner],  # noqa: E731
                                              params={"status": "Pending"}).json()["items"] if x["revision_id"] == rid)
    floor0 = call("GET", f"/toilets/{tid}").json()["floor_description"]
    sug_s1 = expect("u3 建議 floor_description = S1", rv(tok["u3"], None, [("floor_description", "S1")]), 201)["revision_id"]
    check("剛送出的建議不是過期的", pending(sug_s1)["is_stale"] is False, pending(sug_s1))
    expect("owner 直接修改為 M1", rv(tok[owner], call("GET", f"/toilets/{tid}").json()["version"], [("floor_description", "M1")]), 201)
    p = pending(sug_s1)
    check("is_stale 為 true，current_value 為 M1", p["is_stale"] is True and p["items"][0]["current_value"] == "M1"
          and p["items"][0]["old_value"] == floor0, p)
    resp = expect("核准過期建議、不帶 force", call("POST", f"/manager/revisions/{sug_s1}/approve", tok[owner], json={}), 409)
    detail = (resp or {}).get("detail")
    check("409 列出衝突（field_name、expected、current_value、new_value）", isinstance(detail, dict) and detail.get("conflicts") == [
        {"field_name": "floor_description", "expected": floor0, "current_value": "M1", "new_value": "S1"}], resp)
    with db() as conn:
        state = conn.execute("SELECT revision_status FROM toilet_revision WHERE revision_id = %s", (sug_s1,)).fetchone()
    check("未覆蓋：floor_description 仍為 M1、建議仍為 Pending",
          call("GET", f"/toilets/{tid}").json()["floor_description"] == "M1" and state["revision_status"] == "Pending", state)
    race("兩位 Manager 同時帶 force 核准過期建議", [
        lambda c: c.post(f"/manager/revisions/{sug_s1}/approve", headers=auth(tok[owner]), json={"force": True, "decision_note": "確認覆蓋"}),
        lambda c: c.post(f"/manager/revisions/{sug_s1}/approve", headers=auth(tok["m2"]), json={"force": True, "decision_note": "確認覆蓋"}),
    ], [200, 409])
    with db() as conn:
        note = conn.execute("SELECT decision_note FROM toilet_revision WHERE revision_id = %s", (sug_s1,)).fetchone()["decision_note"]
        old = conn.execute("SELECT old_value FROM toilet_revision_item WHERE revision_id = %s", (sug_s1,)).fetchone()["old_value"]
    check("force 後：floor_description 為 S1、decision_note 標示覆蓋、old_value 改為 M1",
          call("GET", f"/toilets/{tid}").json()["floor_description"] == "S1"
          and note == "[覆蓋較新的值] 確認覆蓋" and old == "M1", (note, old))

    # 舊約定不誤判：建議時的 00:00-23:59 與目前的 00:00-24:00 視為相同
    wed = [(h["open_time"], h["close_time"]) for h in call("GET", f"/toilets/{tid}").json()["opening_hours"] if h["weekday"] == 3]
    check("前置：星期三目前為 00:00-24:00", wed == [("00:00", "24:00")], wed)
    with db() as conn:
        with conn.transaction():
            sug_legacy = conn.execute(
                """INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status)
                   VALUES (%s, %s, 'UserSuggestion', 'Pending') RETURNING revision_id""",
                (tid, ids["u3"])).fetchone()["revision_id"]
            conn.execute("INSERT INTO toilet_revision_item VALUES (%s, 1, 'hours:3', '00:00-23:59', '08:00-20:00')", (sug_legacy,))
    check("舊約定 23:59 的建議不判為過期", pending(sug_legacy)["is_stale"] is False, pending(sug_legacy))
    expect("不帶 force 核准舊約定的建議", call("POST", f"/manager/revisions/{sug_legacy}/approve", tok[owner], json={}), 200)

    print("== 回覆評論、公告、統計")
    expect("回覆：非該廁所 Manager", call("PUT", f"/manager/reviews/{review_u2}/reply", tok[other], json={"content": "x"}), 403)
    data = expect("PUT reply", call("PUT", f"/manager/reviews/{review_u2}/reply", tok[owner], json={"content": "感謝回饋"}), 200)
    reply_id = data["reply_id"]
    data = expect("PUT reply 更新", call("PUT", f"/manager/reviews/{review_u2}/reply", tok[owner], json={"content": "已加強清潔"}), 200)
    check("回覆更新為同一筆", data["reply_id"] == reply_id and data["content"] == "已加強清潔", data)
    reviews = {i["review_id"]: i for i in call("GET", f"/toilets/{tid}/reviews").json()["items"]}
    check("評論列表帶出回覆與單位名稱，原評論不變", reviews[review_u2]["reply"]["content"] == "已加強清潔" and reviews[review_u2]["reply"]["unit_name"]
          and reviews[review_u2]["rating"] == 3 and reviews[review_u3]["reply"] is None, reviews)
    call("DELETE", f"/toilets/{tid}/review", tok["u2"])
    mine = call("GET", "/me/contributions", tok["u2"]).json()["reviews"]
    check("父評論刪除後回覆連動不顯示", review_u2 not in {i["review_id"] for i in call("GET", f"/toilets/{tid}/reviews").json()["items"]}
          and all(i["reply"] is None for i in mine if i["review_id"] == review_u2))
    expect("回覆已不公開的評論", call("PUT", f"/manager/reviews/{review_u2}/reply", tok[owner], json={"content": "x"}), 404)
    r(tok["u2"], rating=3, content="重新評論")
    check("父評論恢復後回覆再度顯示", next(i for i in call("GET", f"/toilets/{tid}/reviews").json()["items"] if i["review_id"] == review_u2)["reply"] is not None)
    expect("DELETE reply", call("DELETE", f"/manager/reviews/{review_u2}/reply", tok[owner]), 204)
    expect("DELETE reply 已刪除", call("DELETE", f"/manager/reviews/{review_u2}/reply", tok[owner]), 404)
    data = call("PUT", f"/manager/reviews/{review_u3}/reply", tok[owner], json={"content": "謝謝"}).json()
    reply_u3 = data["reply_id"]

    ann = lambda token, **body: call("POST", f"/manager/toilets/{tid}/announcements", token, json=body)  # noqa: E731
    expect("公告：非該廁所 Manager", ann(tok[other], title="x", content="y", announcement_status="Published"), 403)
    expect("公告：狀態不合法", ann(tok[owner], title="x", content="y", announcement_status="Archived"), 400)
    expect("公告：失效時間早於發布", ann(tok[owner], title="x", content="y", announcement_status="Published", expires_at="2000-01-01T00:00:00+08:00"), 400)
    a1 = expect("POST announcement (Published)", ann(tok[owner], title="整修公告", content="12/20 前整修", announcement_status="Published", expires_at="2099-01-01T00:00:00+08:00"), 201)
    a2 = expect("POST announcement (Draft)", ann(tok[owner], title="草稿", content="尚未發布", announcement_status="Draft"), 201)
    check("公告物件", a1["published_at"] and a1["unit_name"] and a2["published_at"] is None and a2["announcement_status"] == "Draft", (a1, a2))
    data = expect("GET manager announcements", call("GET", f"/manager/toilets/{tid}/announcements", tok[owner]), 200)
    check("Manager 看得到草稿", {i["announcement_id"] for i in data["items"]} == {a1["announcement_id"], a2["announcement_id"]}, data)
    check("公開頁面只顯示已發布", [i["announcement_id"] for i in call("GET", f"/toilets/{tid}").json()["announcements"]] == [a1["announcement_id"]])
    data = expect("PATCH announcement 發布草稿", call("PATCH", f"/manager/announcements/{a2['announcement_id']}", tok[owner], json={"announcement_status": "Published", "title": "正式公告"}), 200)
    check("草稿發布後有 published_at", data["announcement_status"] == "Published" and data["published_at"] and data["title"] == "正式公告", data)
    aid = a2["announcement_id"]
    data = expect("PATCH announcement 設定期限", call("PATCH", f"/manager/announcements/{aid}", tok[owner], json={"title": "正式公告", "content": "內容二", "expires_at": "2099-06-01T00:00:00+08:00"}), 200)
    check("期限已設定", data["expires_at"] and data["content"] == "內容二", data)
    data = expect("PATCH announcement 只送狀態", call("PATCH", f"/manager/announcements/{aid}", tok[owner], json={"announcement_status": "Published"}), 200)
    check("沒送的欄位不被清空", data["expires_at"] and data["title"] == "正式公告" and data["content"] == "內容二", data)
    data = expect("PATCH announcement expires_at = null", call("PATCH", f"/manager/announcements/{aid}", tok[owner], json={"title": "正式公告", "content": "內容二", "expires_at": None}), 200)
    check("期限已清除", data["expires_at"] is None, data)
    call("PATCH", f"/manager/announcements/{aid}", tok[owner], json={"expires_at": "2099-06-01T00:00:00+08:00"})
    data = expect("PATCH announcement expires_at = 空字串", call("PATCH", f"/manager/announcements/{aid}", tok[owner], json={"expires_at": ""}), 200)
    check("空字串視同清除期限", data["expires_at"] is None, data)
    data = expect("POST announcement expires_at = 空字串", ann(tok[owner], title="暫存", content="x", announcement_status="Draft", expires_at=""), 201)
    check("草稿無期限", data["expires_at"] is None, data)
    a3 = data["announcement_id"]
    data = expect("PATCH announcement 下架", call("PATCH", f"/manager/announcements/{a1['announcement_id']}", tok[owner], json={"announcement_status": "Archived"}), 200)
    check("下架後公開頁面不顯示", [i["announcement_id"] for i in call("GET", f"/toilets/{tid}").json()["announcements"]] == [a2["announcement_id"]])
    # 由 ck_announcement_published_pair 擋下（原本是後端檢查），API 轉成 400 而不是 500
    resp = call("PATCH", f"/manager/announcements/{a1['announcement_id']}", tok[owner], json={"announcement_status": "Draft"})
    expect("已發布過的公告改回草稿（CHECK）", resp, 400)
    check("訊息來自 constraint 對照表", resp.json().get("detail") == "已發布過的公告不能改回草稿", resp.text)
    expect("PATCH announcement 非該廁所 Manager", call("PATCH", f"/manager/announcements/{a2['announcement_id']}", tok[other], json={"title": "x"}), 403)
    expect("PATCH announcement 不存在", call("PATCH", "/manager/announcements/999999999", tok[owner], json={"title": "x"}), 404)

    data = expect("GET /manager/stats", call("GET", "/manager/stats", tok[owner]), 200)
    s = data["summary"]
    check("統計內容", s["toilet_count"] == 1 and s["review_count"] == 2 and s["avg_rating"] == 4.0 and s["low_rating_ratio"] == 0
          and s["pending_revisions"] == 0 and data["toilets"][0]["toilet_id"] == tid and "recent_avg_rating" in data["toilets"][0]
          and len(data["trend"]) == 1 and data["trend"][0]["review_count"] == 2, data)
    data = call("GET", "/manager/stats", tok[other]).json()
    check("沒有轄下廁所時統計為空", data["summary"]["toilet_count"] == 0 and data["summary"]["avg_rating"] is None and data["toilets"] == [], data)

    print("== Manager 寫入與解除管理並行")
    owner_unit = active[0]["unit_id"]
    sug4 = rv(tok["u3"], None, [("floor_description", "2F")]).json()["revision_id"]

    def snapshot():
        with db() as conn:
            return (conn.execute("SELECT content FROM review_reply WHERE review_id = %s", (review_u3,)).fetchone()["content"],
                    conn.execute("SELECT count(*) AS n FROM announcement WHERE toilet_id = %s", (tid,)).fetchone()["n"],
                    conn.execute("SELECT revision_status FROM toilet_revision WHERE revision_id = %s", (sug4,)).fetchone()["revision_status"])

    before_snap = snapshot()
    # 先開一個尚未 commit 的「解除管理」transaction（與 release_toilet 相同：先改 toilet、再結束管理關係）
    held = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    held.execute("UPDATE toilet SET version = version + 1 WHERE toilet_id = %s", (tid,))
    mgmt = held.execute(
        """UPDATE toilet_management SET management_status = 'Ended', ended_at = now()
           WHERE toilet_id = %s AND management_status = 'Active' RETURNING management_id""", (tid,)).fetchone()["management_id"]
    box: dict = {}
    jobs = {
        "upsert_reply": lambda: call("PUT", f"/manager/reviews/{review_u3}/reply", tok[owner], json={"content": "並行中的回覆"}),
        "reject_revision": lambda: call("POST", f"/manager/revisions/{sug4}/reject", tok[owner], json={}),
        "create_announcement": lambda: ann(tok[owner], title="並行中的公告", content="x", announcement_status="Published"),
    }
    threads = [threading.Thread(target=lambda k=k, f=f: box.__setitem__(k, f())) for k, f in jobs.items()]
    for t in threads:
        t.start()
    try:
        time.sleep(0.8)
        check("三個 Manager 寫入都在等待解除管理的 transaction", all(t.is_alive() for t in threads), list(box))
        held.commit()
    finally:
        held.close()
        for t in threads:
            t.join()
    for k in jobs:
        expect(f"解除管理 commit 後：{k}", box[k], 403)
    check("資料庫沒有寫入（回覆內容、公告數、建議狀態都不變）", snapshot() == before_snap, (before_snap, snapshot()))
    with db() as conn:     # 復原管理關係，讓後面的測試繼續
        conn.execute("UPDATE toilet_management SET management_status = 'Active', ended_at = NULL WHERE management_id = %s", (mgmt,))
    expect("恢復管理後可以拒絕", call("POST", f"/manager/revisions/{sug4}/reject", tok[owner], json={}), 200)

    print("== 成員資格失效")
    # m2 同時屬於 A、B 兩個單位：停用它在本廁所管理單位的成員資格後，它仍是 Manager（通過 require_manager），
    # 必須由寫入 transaction 內的 lock_managed 擋下。
    sug5 = rv(tok["u3"], None, [("floor_description", "3F")]).json()["revision_id"]
    def member(status: str) -> None:
        with db() as conn:
            conn.execute("UPDATE unit_member SET member_status = %s WHERE account_id = %s AND unit_id = %s",
                         (status, ids["m2"], owner_unit))

    member("Inactive")
    check("m2 仍是 Manager", call("GET", "/me", tok["m2"]).json()["is_manager"])
    expect("成員資格 Inactive：approve", call("POST", f"/manager/revisions/{sug5}/approve", tok["m2"], json={}), 403)
    expect("成員資格 Inactive：upsert_reply", call("PUT", f"/manager/reviews/{review_u3}/reply", tok["m2"], json={"content": "x"}), 403)
    member("Active")
    # 停用尚未 commit 時送出核准：lock_managed 以 FOR SHARE 鎖住成員資格列，會等停用 commit 後讀到 Inactive
    held = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    held.execute("UPDATE unit_member SET member_status = 'Inactive' WHERE account_id = %s AND unit_id = %s", (ids["m2"], owner_unit))
    box = {}
    th = threading.Thread(target=lambda: box.__setitem__("r", call("POST", f"/manager/revisions/{sug5}/approve", tok["m2"], json={})))
    th.start()
    try:
        time.sleep(0.8)
        check("核准等待停用成員資格的 transaction", th.is_alive())
        held.commit()
    finally:
        held.close()
        th.join()
    expect("停用 commit 後的核准", box["r"], 403)
    member("Active")
    with db() as conn:
        check("建議仍為 Pending", conn.execute("SELECT revision_status FROM toilet_revision WHERE revision_id = %s",
                                            (sug5,)).fetchone()["revision_status"] == "Pending")
    expect("恢復後由 owner 拒絕", call("POST", f"/manager/revisions/{sug5}/reject", tok[owner], json={}), 200)

    print("== 資料庫 constraint -> API 錯誤（不是 500）")
    # 正常的 API 流程不會寫出違反這些限制的資料，所以直接對資料庫寫入取得真正的例外，
    # 再交給 main.py 使用的 constraint_error 對照，確認會轉成 400 / 409。
    violations = [
        ("ck_announcement_published_pair",
         "INSERT INTO announcement (toilet_id, authored_by, title, content, announcement_status, published_at) "
         "VALUES (%(tid)s, %(m)s, 'x', 'x', 'Draft', now())"),
        ("ck_announcement_expires",
         "INSERT INTO announcement (toilet_id, authored_by, title, content, announcement_status, published_at, expires_at) "
         "VALUES (%(tid)s, %(m)s, 'x', 'x', 'Published', now(), now() - interval '1 day')"),
        ("ck_revision_review_pair",
         "INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status, reviewed_by) "
         "VALUES (%(tid)s, %(u)s, 'UserSuggestion', 'Applied', %(m)s)"),
        ("ck_revision_reviewer",
         "INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status, reviewed_by, reviewed_at) "
         "VALUES (%(tid)s, %(u)s, 'DirectUserEdit', 'Applied', %(m)s, now())"),
        ("ck_revision_reviewer",
         "INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status, reviewed_by, reviewed_at) "
         "VALUES (%(tid)s, %(u)s, 'UserSuggestion', 'Pending', %(m)s, now())"),
        ("ck_revision_reviewer",
         "INSERT INTO toilet_revision (toilet_id, submitted_by, revision_type, revision_status) "
         "VALUES (%(tid)s, %(u)s, 'UserSuggestion', 'Rejected')"),
        ("ck_toilet_source",
         "INSERT INTO toilet (district_id, category_id, toilet_name, address, latitude, longitude) "
         "SELECT district_id, category_id, 'x', 'x', 0, 0 FROM toilet LIMIT 1"),
        ("ck_toilet_source",
         "UPDATE toilet SET official_no = 'apitest' WHERE toilet_id = %(tid)s"),
        ("ex_opening_hours_overlap",
         "INSERT INTO opening_hours VALUES (%(tid)s, 1, 9, '09:00', '13:00')"),
    ]
    with db() as conn:
        for name, sql in violations:
            exc = None
            try:
                with conn.transaction():
                    conn.execute(sql, {"tid": tid, "u": ids["u3"], "m": ids[owner]})
            except psycopg.IntegrityError as e:
                exc = e
            status = constraint_error(exc)[0] if exc else None
            check(f"{name}：資料庫擋下並轉成 {status}", exc is not None and exc.diag.constraint_name == name
                  and status in (400, 409), exc and exc.diag.constraint_name)

    print("== 檢舉")
    rp = lambda token, ttype, target, c=None: (c or client).post(  # noqa: E731
        "/reports", headers=auth(token), json={"target_type": ttype, "target_id": target, "reason": "內容不當"})
    expect("檢舉：類型不合法", rp(tok["u1"], "user", 1), 400)
    expect("檢舉：目標不存在", rp(tok["u1"], "review", 999999999), 404)
    race("同一帳號同時送出兩次相同檢舉", [lambda c: rp(tok["u1"], "review", review_u3, c)] * 2, [201, 409])
    expect("重複檢舉", rp(tok["u1"], "review", review_u3), 409)
    out = race("另外兩人同時檢舉（累積達門檻）", [
        lambda c: rp(tok["u2"], "review", review_u3, c), lambda c: rp(tok["u4"], "review", review_u3, c)], [201, 201])
    bodies = sorted((x.json() for x in out), key=lambda b: b["report_count"])
    with db() as conn:
        state = conn.execute("SELECT review_status FROM review WHERE review_id = %s", (review_u3,)).fetchone()["review_status"]
        reps = conn.execute("SELECT report_status FROM report WHERE review_id = %s", (review_u3,)).fetchall()
    check("計數為 2 與 3、恰好第三筆觸發隱藏、檢舉全數 Resolved",
          [b["report_count"] for b in bodies] == [2, 3] and [b["target_hidden"] for b in bodies] == [False, True]
          and state == "Hidden" and [x["report_status"] for x in reps] == ["Resolved"] * 3, (bodies, state, reps))
    check("被隱藏的評論與其回覆不再顯示", call("GET", f"/toilets/{tid}/reviews").json()["items"] and
          review_u3 not in {i["review_id"] for i in call("GET", f"/toilets/{tid}/reviews").json()["items"]})
    expect("已隱藏的目標不可再檢舉", rp(tok["m1"], "review", review_u3), 404)
    # 被隱藏的內容不能經由「刪除再重建」恢復公開
    review_row = lambda: db_one("SELECT review_status, rating, content FROM review WHERE review_id = %s", review_u3)  # noqa: E731
    before = review_row()
    expect("被隱藏的評論：作者不能刪除", call("DELETE", f"/toilets/{tid}/review", tok["u3"]), 409)
    expect("被隱藏的評論：作者不能修改或重新發表",
           call("PUT", f"/toilets/{tid}/review", tok["u3"], json={"rating": 1, "content": "改寫"}), 409)
    check("被隱藏的評論仍為 Hidden，評分與內容未變", review_row() == before and before["review_status"] == "Hidden", (before, review_row()))
    out = race("三人同時檢舉同一張照片", [
        lambda c: rp(tok["u1"], "photo", photo_u3, c), lambda c: rp(tok["u2"], "photo", photo_u3, c),
        lambda c: rp(tok["u4"], "photo", photo_u3, c)], [201, 201, 201])
    check("三筆計數為 1、2、3 且照片被隱藏", sorted(x.json()["report_count"] for x in out) == [1, 2, 3]
          and sum(x.json()["target_hidden"] for x in out) == 1 and call("GET", f"/toilets/{tid}/photos").json()["items"] == [], [x.text for x in out])
    expect("被隱藏的照片：上傳者不能刪除", call("DELETE", f"/photos/{photo_u3}", tok["u3"]), 409)
    check("被隱藏的照片仍為 Hidden",
          db_one("SELECT photo_status FROM photo WHERE photo_id = %s", photo_u3)["photo_status"] == "Hidden")
    # 回覆：父評論已被隱藏，另外在 u2 的評論上建一筆回覆來檢舉
    reply_u2 = call("PUT", f"/manager/reviews/{review_u2}/reply", tok[owner], json={"content": "不實回覆"}).json()["reply_id"]
    for i, who in enumerate(("u1", "u3", "u4"), 1):
        data = expect(f"檢舉回覆 #{i}", rp(tok[who], "reply", reply_u2), 201)
    check("回覆達門檻後隱藏", data["target_hidden"] and next(
        i for i in call("GET", f"/toilets/{tid}/reviews").json()["items"] if i["review_id"] == review_u2)["reply"] is None, data)
    expect("被隱藏的回覆：Manager 不能刪除", call("DELETE", f"/manager/reviews/{review_u2}/reply", tok[owner]), 409)
    expect("被隱藏的回覆：Manager 不能修改或重新發表",
           call("PUT", f"/manager/reviews/{review_u2}/reply", tok[owner], json={"content": "重新發表"}), 409)
    check("被隱藏的回覆仍為 Hidden、內容未變", db_one(
        "SELECT reply_status, content FROM review_reply WHERE reply_id = %s", reply_u2) == {"reply_status": "Hidden", "content": "不實回覆"})
    for i, who in enumerate(("u1", "u2", "u3"), 1):
        data = expect(f"檢舉公告 #{i}", rp(tok[who], "announcement", a2["announcement_id"]), 201)
    check("公告達門檻後下架", data["target_hidden"] and call("GET", f"/toilets/{tid}").json()["announcements"] == [], data)
    _ = reply_u3

    print("== 我的貢獻")
    data = expect("GET /me/contributions (u1)", call("GET", "/me/contributions", tok["u1"]), 200)
    check("u1：新增的廁所與直接修改紀錄", [t["toilet_id"] for t in data["toilets"]] == [tid] and len(data["revisions"]) >= 1
          and all("items" in x for x in data["revisions"]), data)
    data = call("GET", "/me/contributions", tok["u3"]).json()
    statuses = {x["revision_id"]: x["revision_status"] for x in data["revisions"]}
    check("u3：評論、照片帶廁所名稱；建議帶處理結果",
          data["reviews"][0]["toilet_name"] and data["reviews"][0]["review_status"] == "Hidden" and "toilet_name" in data["photos"][0]
          and statuses[sug1] == "Applied" and statuses[sug2] == "Rejected", data)

    print("== 檢舉廁所、解除管理")
    for i, who in enumerate(("u2", "u3", "u4"), 1):
        data = expect(f"檢舉廁所 #{i}", rp(tok[who], "toilet", tid), 201)
    check("廁所達門檻後隱藏", data["target_hidden"])
    expect("被隱藏的廁所：一般使用者 404", call("GET", f"/toilets/{tid}", tok["u1"]), 404)
    expect("被隱藏的廁所：轄下 Manager 仍可看", call("GET", f"/toilets/{tid}", tok[owner]), 200)
    check("被隱藏的廁所不出現在搜尋", call("GET", "/toilets", params={"lat": LAT, "lng": LNG, "radius": 200}).json()["items"] == [])
    expect("解除管理：非管理者", call("DELETE", f"/manager/claims/{tid}", tok[other]), 404)
    v_before = call("GET", f"/toilets/{tid}", tok[owner]).json()["version"]
    expect("DELETE /manager/claims", call("DELETE", f"/manager/claims/{tid}", tok[owner]), 204)
    with db() as conn:
        check("解除管理後 version +1", conn.execute("SELECT version FROM toilet WHERE toilet_id = %s", (tid,)).fetchone()["version"] == v_before + 1)
    with db() as conn:
        rows = conn.execute("SELECT management_status, ended_at FROM toilet_management WHERE toilet_id = %s", (tid,)).fetchall()
    check("管理關係改為 Ended 並保留歷史", len(rows) == 1 and rows[0]["management_status"] == "Ended" and rows[0]["ended_at"], rows)
    expect("解除後可由另一單位認領", call("POST", "/manager/claims", tok[other], json={"toilet_id": tid, "unit_id": unit["B" if other == "m3" else "A"]}), 201)
    # 認領與解除管理同時發生：兩者都先鎖廁所、再動管理關係，不會 deadlock。
    # 結果只會是「先解除、再認領成功」或「認領先到而被擋下」，不應出現 500。
    barrier = threading.Barrier(2)
    res: dict = {}

    def fire(key, method, path, token, **kw):
        barrier.wait()
        res[key] = call(method, path, token, **kw)

    ts = [threading.Thread(target=fire, args=("release", "DELETE", f"/manager/claims/{tid}", tok[other])),
          threading.Thread(target=fire, args=("claim", "POST", "/manager/claims", tok[owner]),
                           kwargs={"json": {"toilet_id": tid, "unit_id": unit["A" if owner == "m1" else "B"]}})]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("認領與解除管理同時發生不會 deadlock",
          res["release"].status_code == 204 and res["claim"].status_code in (201, 409),
          {k: v.status_code for k, v in res.items()})
    with db() as conn:
        n_active = conn.execute("SELECT count(*) AS n FROM toilet_management WHERE toilet_id = %s AND management_status = 'Active'",
                                (tid,)).fetchone()["n"]
    check("同時認領與解除後的管理關係一致", n_active == (1 if res["claim"].status_code == 201 else 0), n_active)

    print("== MongoDB 行為紀錄")
    try:
        from pymongo import MongoClient
        ev = MongoClient(MONGO_URL, serverSelectionTimeoutMS=1500)[MONGO_DB]["events"]
        views = ev.count_documents({"type": "view", "toilet_id": tid})
        search = ev.find_one({"type": "search", "lat": LAT, "lng": LNG, "filters.category_id": cat1})
        check("view 事件有寫入", views > 0, views)
        check("search 事件帶條件與結果數", bool(search) and search["result_count"] == 1 and search["radius"] == 200 and "ts" in search, search)
        ev.delete_many({"type": "view", "toilet_id": tid})
        ev.delete_many({"type": "search", "lat": {"$gte": LAT, "$lte": LAT + 0.011}, "lng": LNG})
        ev.delete_many({"type": "search", "q": {"$regex": f"^{PREFIX}"}})
    except Exception as exc:
        check("MongoDB 可連線", False, exc)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        results.append((False, "測試中斷（見上方 traceback）"))
    finally:
        cleanup()
        failed = [n for ok, n in results if not ok]
        print(f"\n{len(results) - len(failed)} / {len(results)} 通過")
        for n in failed:
            print("  FAIL:", n)
        sys.exit(1 if failed else 0)

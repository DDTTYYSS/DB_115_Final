"""把 db/seed/raw/toilets_moenv.csv（環境部全國公廁建檔資料）匯入 PostgreSQL。

真實資料：district、toilet_category、managing_unit、toilet、toilet_management，
          以及由「廁所類型」「尿布臺數量」推得的 toilet_amenity。
規則生成：opening_hours（官方資料沒有開放時間，依場所類別給合理的時段）。

    python db/seed/import_gov.py            # 資料庫須為空（剛套用完 schema.sql）
"""
import csv
import io
import os
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

import psycopg

DSN = os.environ.get("DATABASE_URL", "postgresql://toilet:toilet@localhost:5433/toilet")
RAW = Path(__file__).parent / "raw" / "toilets_moenv.csv"
IMPORTED_AT = "2025-01-01 00:00:00+08"

AMENITIES = [
    ("男廁", "設有男廁"),
    ("女廁", "設有女廁"),
    ("無障礙設施", "無障礙廁間，輪椅可進入"),
    ("親子廁間", "可供家長與幼兒共同使用的廁間"),
    ("性別友善", "不分性別皆可使用"),
    ("尿布臺", "設有換尿布臺"),
    ("衛生紙", "廁間內提供衛生紙"),
    ("洗手乳", "洗手臺提供洗手乳或肥皂"),
    ("免治馬桶", "設有免治馬桶座"),
]
TYPE_TO_AMENITY = {
    "男廁所": ["男廁"],
    "女廁所": ["女廁"],
    "混合廁所": ["男廁", "女廁"],
    "無障礙廁所": ["無障礙設施"],
    "親子廁所": ["親子廁間"],
    "性別友善廁所": ["性別友善"],
}
CATEGORY_DESC = {
    "交通": "車站、捷運站、轉運站、停車場、加油站等",
    "公園": "公園、綠地、河濱",
    "商業營業場所": "商場、賣場、餐廳、市場等",
    "民眾洽公場所": "政府機關、區公所、戶政與地政事務所等",
    "文化育樂活動場所": "圖書館、學校、運動場館、藝文中心等",
    "社福機構、集會場所": "活動中心、社福機構、醫療院所等",
    "觀光地區及風景區": "風景區、步道、遊客中心",
    "宗教禮儀場所": "寺廟、教堂、殯儀館",
    "休閒娛樂場所": "遊樂場、電影院等",
    "其他": "未歸類的場所",
}

ADDR = re.compile(r"^(.{2}[縣市])(.{1,4}?[鄉鎮市區])")
ALL_DAY = ("00:00", "24:00")   # 半開區間 [open, close)：全天開放為 00:00–24:00
EVERY, WEEKDAYS = range(7), range(1, 6)


def parse_district(address: str) -> tuple[str, str]:
    """'桃園市平鎮區…' -> ('桃園市', '平鎮區')。"""
    m = ADDR.match(address)
    city, dist = m.group(1), m.group(2)
    rest = address[m.end():]
    if rest[:1] == "區":            # 平鎮區、前鎮區、新市區：lazy match 會停在「鎮/市」
        dist += "區"
    if city[0] == "台":
        city = "臺" + city[1:]
    return city, dist


def hours_for(category: str, name: str, rng: random.Random) -> list[tuple[int, int, str, str]]:
    """回傳 [(weekday, period_no, open, close)]；官方資料無此欄，依類別給合理時段。"""
    def span(days, o, c):
        return [(d, 1, o, c) for d in days]

    if category == "交通":
        if "加油站" in name:
            return span(EVERY, *ALL_DAY) if rng.random() < 0.6 else span(EVERY, "06:00", "24:00")
        if "捷運" in name:
            return span(EVERY, "06:00", "24:00")
        return span(EVERY, *ALL_DAY) if rng.random() < 0.7 else span(EVERY, "05:30", "23:30")
    if category == "公園":
        return span(EVERY, *ALL_DAY) if rng.random() < 0.7 else span(EVERY, "06:00", "22:00")
    if category == "商業營業場所":
        if "加油站" in name:
            return span(EVERY, *ALL_DAY) if rng.random() < 0.6 else span(EVERY, "06:00", "24:00")
        if "市場" in name:
            return span(range(2, 7), "06:00", "14:00") + span([0], "06:00", "14:00")
        return span(EVERY, *rng.choice([("10:00", "22:00"), ("11:00", "21:30"),
                                        ("09:00", "21:00"), ("07:00", "23:00")]))
    if category == "民眾洽公場所":
        if rng.random() < 0.2:      # 午休不開放的機關
            return ([(d, 1, "08:00", "12:00") for d in WEEKDAYS]
                    + [(d, 2, "13:30", "17:30") for d in WEEKDAYS])
        return span(WEEKDAYS, "08:00", "17:30")
    if category == "文化育樂活動場所":
        if "圖書" in name:
            return span(range(2, 7), "08:30", "21:00") + span([0], "08:30", "17:00")
        if any(k in name for k in ("國小", "國中", "高中", "大學", "學校")):
            return span(WEEKDAYS, "07:00", "18:00") + span([0, 6], "08:00", "17:00")
        return span([0, 2, 3, 4, 5, 6], "09:00", "17:00")       # 週一休館
    if category == "社福機構、集會場所":
        if "醫院" in name:
            return span(EVERY, *ALL_DAY)
        return span(EVERY, "08:00", "18:00") if rng.random() < 0.5 else span(WEEKDAYS, "08:00", "17:00")
    if category == "觀光地區及風景區":
        return span(EVERY, *ALL_DAY) if rng.random() < 0.4 else span(EVERY, "08:00", "17:30")
    if category == "宗教禮儀場所":
        return span(EVERY, "06:00", "21:00")
    return span(EVERY, "09:00", "22:00")


def copy_rows(cur, table: str, columns: list[str], rows) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for row in rows:
        writer.writerow(["\\N" if v is None else v for v in row])
    buf.seek(0)
    with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN WITH (FORMAT csv, NULL '\\N')") as cp:
        cp.write(buf.read())


def main() -> None:
    rows = list(csv.DictReader(RAW.open(encoding="utf-8")))
    rng = random.Random(115)

    for r in rows:
        lat, lng = float(r["latitude"]), float(r["longitude"])
        if lat > 90 or lat > lng:      # 少數資料經緯度填反
            lat, lng = lng, lat
        r["lat"], r["lng"] = round(lat, 6), round(lng, 6)
        r["category"] = r["type2"].strip() or "其他"
        r["unit"] = r["exec"].strip() or r["administration"].strip()
        r["name"] = r["name"].strip()
        r["address"] = re.sub(r"\s+", "", r["address"])      # 含全形空白，如「北　區」

    # 行政區：同一個 areacode 取地址解析結果的眾數，避免個別地址寫法不一
    votes: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        votes[r["areacode"]][parse_district(r["address"])] += 1
    area_name = {code: c.most_common(1)[0][0] for code, c in votes.items()}
    districts = sorted(set(area_name.values()))
    district_id = {d: i for i, d in enumerate(districts, 1)}

    categories = [c for c in CATEGORY_DESC if any(r["category"] == c for r in rows)]
    categories += sorted({r["category"] for r in rows} - set(categories))
    category_id = {c: i for i, c in enumerate(categories, 1)}

    unit_count = Counter(r["unit"] for r in rows)
    units = [u for u, _ in unit_count.most_common()]
    unit_id = {u: i for i, u in enumerate(units, 1)}
    amenity_id = {name: i for i, (name, _) in enumerate(AMENITIES, 1)}

    with psycopg.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM toilet")
        if cur.fetchone()[0]:
            raise SystemExit("toilet 已有資料；請先重建資料庫再匯入。")

        copy_rows(cur, "district", ["district_id", "city_name", "district_name"],
                  [(district_id[d], d[0], d[1]) for d in districts])
        copy_rows(cur, "toilet_category", ["category_id", "category_name", "description"],
                  [(category_id[c], c, CATEGORY_DESC.get(c)) for c in categories])
        copy_rows(cur, "amenity", ["amenity_id", "amenity_name", "description"],
                  [(amenity_id[n], n, d) for n, d in AMENITIES])
        copy_rows(cur, "managing_unit",
                  ["unit_id", "unit_name", "verification_status", "created_at"],
                  [(unit_id[u], u, "Verified", IMPORTED_AT) for u in units])

        toilets, managements, amenities, hours = [], [], [], []
        for tid, r in enumerate(rows, 1):
            toilets.append((tid, district_id[area_name[r["areacode"]]], category_id[r["category"]],
                            None, r["number"], r["name"], r["address"], r["lat"], r["lng"],
                            r["grade"] or None, IMPORTED_AT, IMPORTED_AT))
            managements.append((tid, tid, unit_id[r["unit"]], None, "Active", IMPORTED_AT))
            names = list(TYPE_TO_AMENITY.get(r["type"], []))
            diaper = int(r["diaper"] or 0)
            for n in names:
                amenities.append((tid, amenity_id[n], "Available", None, IMPORTED_AT))
            if diaper > 0:
                amenities.append((tid, amenity_id["尿布臺"], "Available",
                                  f"共 {diaper} 座" if diaper > 1 else None, IMPORTED_AT))
            hours += [(tid, *h) for h in hours_for(r["category"], r["name"], rng)]

        copy_rows(cur, "toilet",
                  ["toilet_id", "district_id", "category_id", "created_by", "official_no",
                   "toilet_name", "address", "latitude", "longitude", "official_grade",
                   "created_at", "updated_at"], toilets)
        copy_rows(cur, "toilet_management",
                  ["management_id", "toilet_id", "unit_id", "claimed_by",
                   "management_status", "started_at"], managements)
        copy_rows(cur, "toilet_amenity",
                  ["toilet_id", "amenity_id", "availability_status", "note", "updated_at"], amenities)
        copy_rows(cur, "opening_hours",
                  ["toilet_id", "weekday", "period_no", "open_time", "close_time"], hours)

        for table, col in [("district", "district_id"), ("toilet_category", "category_id"),
                           ("amenity", "amenity_id"), ("managing_unit", "unit_id"),
                           ("toilet", "toilet_id"), ("toilet_management", "management_id")]:
            cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}', '{col}'), "
                        f"(SELECT max({col}) FROM {table}))")
        conn.commit()

    print(f"district {len(districts)} / category {len(categories)} / unit {len(units)} / "
          f"toilet {len(toilets)} / toilet_amenity {len(amenities)} / opening_hours {len(hours)}")


if __name__ == "__main__":
    main()

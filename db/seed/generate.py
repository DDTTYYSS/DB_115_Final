"""生成無法取得真實來源的資料（使用者行為），須在 import_gov.py 之後執行。

PostgreSQL：user_account、unit_member、使用者新增的 toilet、review、review_reply、photo、
            favorite、toilet_revision(_item)、announcement、report
MongoDB   ：events（search / view）

生成原則（盡量貼近真實分佈，固定亂數種子可重現）：
- 使用者有常住縣市，八成的評論、收藏落在該縣市；活躍度為長尾分佈。
- 廁所人氣依場所類別加權（交通、觀光較高）並呈長尾；評分圍繞「官方等級 + 雜訊」的潛在品質，
  部分廁所近四個月品質下滑或改善，供趨勢分析使用。
- 修改紀錄依時間順序套用，old_value / new_value、toilet.version 與現況一致。
- 檢舉達 3 筆的目標為 Hidden，其檢舉為 Resolved；未達門檻者為 Open。

    python db/seed/generate.py
"""
import math
import os
import random
import re
from bisect import bisect
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import accumulate

import psycopg
from pymongo import ASCENDING, MongoClient

from import_gov import DSN, copy_rows

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.environ.get("MONGO_DB", "toilet_logs")

TPE = timezone(timedelta(hours=8))
START = datetime(2025, 1, 10, tzinfo=TPE)
END = datetime(2026, 12, 5, 12, tzinfo=TPE)
SPAN = (END - START).total_seconds()
# 所有生成帳號的密碼皆為 password123（bcrypt）
PASSWORD_HASH = "$2b$10$.SX8yM9wCr99Bs3dQS9yTuUJ2ZL0WiIIbl1fbkiWSnPIhYZxAVO36"

# SCALE 可放大使用者與其行為的資料量，例如 SCALE=3 會產生 360 萬筆評論（預設 1）
SCALE = float(os.environ.get("SCALE", "1"))
N_USERS = int(60_000 * SCALE)
N_REVIEWS = int(1_200_000 * SCALE)
N_USER_TOILETS = 3_000
N_PHOTOS = int(60_000 * SCALE)
N_FAVORITES = int(250_000 * SCALE)
N_SUGGEST, N_DIRECT, N_MANAGER_EDIT = 30_000, 4_000, 6_000
N_ANNOUNCE = 3_500
N_VIEW, N_SEARCH = 250_000, 150_000
MANAGED_UNITS = 400
REPORT_THRESHOLD = 3

rng = random.Random(1151)


def ts(dt: datetime) -> str:
    return dt.isoformat(sep=" ", timespec="seconds")


def between(lo: datetime, hi: datetime) -> datetime:
    return lo + (hi - lo) * rng.random()


class Pool:
    """加權抽樣。"""

    def __init__(self, ids, weights):
        self.ids, self.cum = list(ids), list(accumulate(weights))

    def pick(self):
        return self.ids[bisect(self.cum, rng.random() * self.cum[-1])]


# ------------------------------------------------------------------ 文字素材

SURNAMES = "陳林黃張李王吳劉蔡楊許鄭謝洪郭邱曾廖賴徐周葉蘇莊呂江何蕭羅高潘簡朱鍾游彭詹胡施沈余盧梁趙顏柯翁魏孫戴"
GIVEN = "家怡雅婷冠宇承恩志明淑芬美玲俊傑宗翰佳穎詩涵柏翰宜蓁子晴品妤建宏怡君雅雯心怡郁婷彥廷宇軒思妤欣怡哲瑋"
NICK = ["阿明", "小美", "大雄", "阿宏", "小安", "阿凱", "咪咪", "阿傑", "小魚", "阿德", "路人甲", "廁所觀察員",
        "通勤族", "背包客", "奶爸日記", "輪椅趴趴走", "單車環島中", "外送小哥", "夜班護理師", "遛狗的人"]
HANDLES = ["alex", "amy", "kevin", "jenny", "eric", "tina", "jason", "vivian", "leo", "mia", "ray", "ivy",
           "sam", "judy", "tom", "cindy", "ben", "nina", "andy", "kelly", "max", "emma", "ian", "zoe"]

POS = ["很乾淨，沒有異味", "環境整潔，衛生紙補得很足", "空間寬敞明亮", "打掃得很勤，地板是乾的",
       "設備很新，洗手臺有洗手乳", "比想像中乾淨", "無障礙廁間很寬，輪椅進出方便",
       "有尿布臺，帶小孩很方便", "位置好找，指標清楚", "有冷氣，維護得不錯", "免治馬桶很加分"]
MID = ["普通，可以接受", "還算乾淨，但設備有點舊", "尖峰時間要排隊", "衛生紙偶爾會沒有", "地板有點濕",
       "位置不太好找", "洗手乳用完了", "通風普通，有一點味道", "廁間數量偏少"]
# 4 星評論後面接的小缺點、2 星評論後面接的小優點（用語不與 POS、NEG 的內容互相矛盾）
BUT_MINOR = ["整體沒有特別的亮點", "隔間有點小", "尖峰時間要排隊", "烘手機壞了", "鏡子有點髒",
             "離出口有點遠", "沒有置物架", "通風普通", "廁間數量偏少"]
BUT_PLUS = ["至少還能用", "空間還算大", "不用排隊", "位置很好找", "有無障礙廁間",
            "離出口很近", "有掛勾可以放包包", "有冷氣", "附近沒有其他選擇"]
NEG = ["味道很重，待不住", "地板又濕又髒", "沒有衛生紙，也沒有洗手乳", "馬桶堵住沒人處理", "門鎖壞了",
       "垃圾桶滿出來", "燈壞了很暗", "看起來很久沒打掃", "洗手臺沒水", "蚊蟲很多", "無障礙廁間被當成儲藏室"]
REPLIES_BAD = ["造成不便深感抱歉，已通報維修，預計近日完成。", "感謝您的回饋，我們已請清潔人員加強巡檢。",
               "已補充衛生紙與洗手乳，感謝提醒。", "您反映的問題已派員處理完畢，歡迎再次使用。"]
REPLIES_GOOD = ["謝謝您的肯定，我們會持續維護。", "感謝您的支持，歡迎再次使用。"]
FLOORS = ["1樓", "B1", "2樓", "1樓大廳旁", "地下街", "月台層", "1樓服務臺後方", "2樓美食街旁", "戶外獨棟", "停車場出口旁"]
DESCS = ["入口在建築物側面", "需向櫃檯借鑰匙", "廁所在停車場出口旁", "假日人多需排隊",
         "夜間照明不足，建議結伴", "無障礙廁間的門較重", "從二號出口出來右轉", "營業時間外不開放"]
REJECT_NOTES = ["現場確認後資訊無誤", "無法查證，暫不採納", "與現況不符", "重複的建議"]
REPORT_REASONS = {
    "review": ["內容與廁所無關", "含有不雅字眼", "疑似廣告", "重複洗版", "人身攻擊"],
    "photo": ["照片與廁所無關", "照片拍到其他使用者", "不雅照片", "廣告圖片"],
    "toilet": ["現場沒有這間廁所", "重複的地點", "地點在私人住宅內", "店家表示不提供外借"],
    "reply": ["回覆內容不實", "回覆態度不佳"],
    "announcement": ["公告內容不實", "公告早已過期仍未下架"],
}
ANNOUNCEMENTS = [
    ("廁所整修公告", "本廁所將進行管線整修，施工期間暫停使用，請改用鄰近廁所。"),
    ("清潔時段調整", "每日 10:00 與 15:00 進行清潔，清潔期間約 20 分鐘暫停使用。"),
    ("停水通知", "因區域停水，當日 09:00–17:00 暫停開放。"),
    ("設施更新", "已新增尿布臺與免治馬桶座，歡迎使用。"),
    ("無障礙廁間維修", "無障礙廁間門鎖維修中，預計三日內完成。"),
    ("開放時間異動", "連假期間開放時間調整為 08:00–20:00。"),
]
PHOTO_CAPTIONS = ["入口", "洗手臺", "無障礙廁間", "外觀", "指標位置", "尿布臺", "廁間內部"]
# 使用者新增的地點：官方資料未涵蓋的店家。(名稱樣板, 管理單位, 每日開放時段)
BRANDS = [
    ("7-ELEVEN {}門市", "統一超商股份有限公司", ("00:00", "23:59")),
    ("全家便利商店 {}店", "全家便利商店股份有限公司", ("00:00", "23:59")),
    ("萊爾富 {}店", "萊爾富國際股份有限公司", ("00:00", "23:59")),
    ("OK超商 {}店", "來來超商股份有限公司", ("06:00", "23:59")),
    ("路易莎咖啡 {}門市", "路易莎職人咖啡股份有限公司", ("07:00", "21:00")),
    ("摩斯漢堡 {}店", "安心食品服務股份有限公司", ("06:30", "22:30")),
]
CATEGORY_WEIGHT = {"交通": 3.0, "觀光地區及風景區": 2.5, "商業營業場所": 1.5, "公園": 1.5, "休閒娛樂場所": 1.5,
                   "文化育樂活動場所": 1.0, "民眾洽公場所": 0.8, "其他": 0.7, "宗教禮儀場所": 0.6,
                   "社福機構、集會場所": 0.5}
GRADE_QUALITY = {"特優級": 4.1, "優等級": 3.7, "普通級": 3.1, "不合格": 2.3, None: 3.6}
ROAD = re.compile(r"([一-鿿]{2})(路|街|大道)([一二三四五六七八九十]段)?")


def person_name() -> str:
    r = rng.random()
    if r < 0.55:
        return rng.choice(SURNAMES) + "".join(rng.sample(GIVEN, 2))
    if r < 0.8:
        return rng.choice(NICK) + (str(rng.randint(1, 99)) if rng.random() < 0.5 else "")
    return rng.choice(HANDLES).capitalize() + rng.choice(["", "", " Chen", " Lin", " Wang", "_tw"])


def review_text(rating: int) -> str | None:
    if rng.random() < 0.35:
        return None
    bank = POS if rating >= 4 else MID if rating == 3 else NEG
    parts = rng.sample(bank, 2 if rng.random() < 0.4 else 1)
    if rating in (2, 4) and rng.random() < 0.3:
        parts.append("不過" + rng.choice(BUT_MINOR if rating == 4 else BUT_PLUS))
    return "，".join(parts) + "。"


def main() -> None:
    conn = psycopg.connect(DSN)
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM user_account WHERE email = 'user@demo.tw'")
    if cur.fetchone():
        raise SystemExit("已生成過資料；請先重建資料庫。")

    def base(table: str, col: str) -> int:
        cur.execute(f"SELECT coalesce(max({col}), 0) FROM {table}")
        return cur.fetchone()[0] + 1000        # 保留間隔，避開其他人同時新增的列

    # ---------------------------------------------------------- 載入官方資料
    cur.execute("""
        SELECT t.toilet_id, d.city_name, c.category_name, t.official_grade,
               t.latitude::float, t.longitude::float, t.address, t.district_id, m.unit_id
        FROM toilet t
        JOIN district d USING (district_id)
        JOIN toilet_category c USING (category_id)
        JOIN toilet_management m ON m.toilet_id = t.toilet_id AND m.management_status = 'Active'
        WHERE t.official_no IS NOT NULL
        ORDER BY t.toilet_id""")
    official = cur.fetchall()
    cur.execute("SELECT category_id FROM toilet_category WHERE category_name = '商業營業場所'")
    shop_category = cur.fetchone()[0]
    cur.execute("SELECT amenity_name, amenity_id FROM amenity")
    amenity_id = dict(cur.fetchall())
    cur.execute("SELECT toilet_id, amenity_id, availability_status FROM toilet_amenity")
    amenity_state = {(t, a): s for t, a, s in cur.fetchall()}
    cur.execute("""SELECT toilet_id, weekday, string_agg(to_char(open_time, 'HH24:MI') || '-' ||
                          to_char(close_time, 'HH24:MI'), ',' ORDER BY period_no)
                   FROM opening_hours GROUP BY 1, 2""")
    hours_state = {(t, w): s for t, w, s in cur.fetchall()}

    toilet_city, toilet_unit, toilet_quality, toilet_trend, toilet_weight = {}, {}, {}, {}, {}
    toilet_pos, toilet_created = {}, {}
    unit_toilets = defaultdict(list)
    for tid, city, cat, grade, lat, lng, _addr, _dist, unit in official:
        toilet_city[tid], toilet_unit[tid], toilet_pos[tid] = city, unit, (lat, lng)
        toilet_created[tid] = START
        toilet_quality[tid] = GRADE_QUALITY[grade] + rng.gauss(0, 0.5)
        toilet_weight[tid] = rng.lognormvariate(0, 1.1) * CATEGORY_WEIGHT.get(cat, 1.0)
        unit_toilets[unit].append(tid)

    # ---------------------------------------------------------- 使用者
    acc0 = base("user_account", "account_id")
    cities = sorted({c for c in toilet_city.values()})
    city_pool = Pool(cities, [sum(1 for c in toilet_city.values() if c == city) for city in cities])
    users, user_home, user_created, user_weight = [], {}, {}, []
    demo = [("user@demo.tw", "示範使用者"), ("user2@demo.tw", "示範使用者二號"),
            ("manager@demo.tw", "捷運公司管理員"), ("manager2@demo.tw", "停管處管理員"),
            ("manager3@demo.tw", "捷運公司管理員二號")]
    for i in range(N_USERS):
        aid = acc0 + i
        if i < len(demo):
            email, name = demo[i]
            created, home = START, "臺北市"
        else:
            name = person_name()
            email = f"{rng.choice(HANDLES)}{rng.choice(['', '.', '_'])}{rng.choice(HANDLES)[:3]}{i}@example.com"
            created = START + timedelta(seconds=SPAN * rng.random() ** 0.7 * 0.97)
            home = city_pool.pick()
        users.append((aid, name, email, PASSWORD_HASH, "Active" if rng.random() > 0.01 or i < 5 else
                      rng.choice(["Suspended", "Closed"]), ts(created)))
        user_home[aid], user_created[aid] = home, created
        user_weight.append(min(12.0, rng.lognormvariate(0, 1.3)))     # 設上限，避免單一帳號評論數不合理
    user_ids = [u[0] for u in users]
    user_pool = Pool(user_ids, user_weight)
    demo_id = {email: acc0 + i for i, (email, _) in enumerate(demo)}

    # 管理單位帳號：轄下廁所最多的單位 + 品牌單位
    cur.execute("SELECT unit_name, unit_id FROM managing_unit")
    unit_by_name = dict(cur.fetchall())
    top_units = sorted(unit_toilets, key=lambda u: -len(unit_toilets[u]))[:MANAGED_UNITS]
    unit_managers = defaultdict(list)
    members, new_units = [], []
    unit_managers[unit_by_name["臺北大眾捷運股份有限公司"]] += [demo_id["manager@demo.tw"],
                                                         demo_id["manager3@demo.tw"]]
    unit_managers[unit_by_name["臺北市停車管理工程處"]].append(demo_id["manager2@demo.tw"])
    unit0 = base("managing_unit", "unit_id")
    for _tpl, unit_name, _h in BRANDS:
        if unit_name not in unit_by_name:
            unit_by_name[unit_name] = unit0 + len(new_units)
            new_units.append((unit_by_name[unit_name], unit_name, "Verified", ts(START)))
    mgr_i = N_USERS
    for unit in top_units + [unit_by_name[b[1]] for b in BRANDS]:
        for _ in range(rng.choice([1, 1, 2, 3]) - len(unit_managers[unit])):
            aid = acc0 + mgr_i
            mgr_i += 1
            created = between(START, START + timedelta(days=200))
            users.append((aid, person_name(), f"staff{mgr_i}@example.com", PASSWORD_HASH, "Active", ts(created)))
            user_created[aid] = created
            unit_managers[unit].append(aid)
    for unit, accounts in unit_managers.items():
        for aid in accounts:
            members.append((aid, unit, "Active", ts(user_created[aid])))
    unit_delay_h = {u: rng.lognormvariate(math.log(30), 1.2) for u in unit_managers}   # 審核時間中位數
    unit_reply_rate = {u: rng.betavariate(2, 3) for u in unit_managers}

    copy_rows(cur, "user_account",
              ["account_id", "display_name", "email", "password_hash", "account_status", "created_at"], users)
    copy_rows(cur, "managing_unit", ["unit_id", "unit_name", "verification_status", "created_at"], new_units)
    copy_rows(cur, "unit_member", ["account_id", "unit_id", "member_status", "joined_at"], members)
    print(f"user_account {len(users)} / unit_member {len(members)}")

    # ---------------------------------------------------------- 使用者新增的廁所
    t0 = base("toilet", "toilet_id")
    m0 = base("toilet_management", "management_id")
    new_toilets, new_mgmt, new_hours = [], [], []
    amenity_rows = {}           # (tid, aid) -> (status, updated_by, updated_at)，最後一次寫入為準
    toilet_state = defaultdict(lambda: {"floor_description": None, "description": None,
                                        "operation_status": "Open"})
    hidden_toilets = set()
    i = 0
    while len(new_toilets) < N_USER_TOILETS:
        tid_b, city, _c, _g, lat, lng, addr, dist, _u = rng.choice(official)
        m = ROAD.search(addr[6:])
        if not m:
            continue
        tid = t0 + i
        i += 1
        tpl, unit_name, (o, c) = rng.choice(BRANDS)
        creator = user_pool.pick()
        created = between(max(user_created[creator], START), END)
        address = addr[:6 + m.end()] + f"{rng.randint(1, 400)}號"
        floor = rng.choice([None, None, "1樓", "2樓"])
        hidden = len(hidden_toilets) < 15 and rng.random() < 0.01
        if hidden:
            hidden_toilets.add(tid)
        new_toilets.append([tid, dist, shop_category, creator, None, tpl.format(m.group(1)), address, floor,
                            round(lat + rng.uniform(-0.003, 0.003), 6), round(lng + rng.uniform(-0.003, 0.003), 6),
                            None, None, "Open", "Hidden" if hidden else "Public", 1, ts(created), ts(created)])
        toilet_state[tid]["floor_description"] = floor
        toilet_city[tid], toilet_pos[tid], toilet_created[tid] = city, (new_toilets[-1][8], new_toilets[-1][9]), created
        toilet_quality[tid] = 3.7 + rng.gauss(0, 0.5)
        toilet_weight[tid] = rng.lognormvariate(0, 1.1) * 1.5
        for name, p in [("衛生紙", 0.7), ("洗手乳", 0.7), ("無障礙設施", 0.2), ("性別友善", 0.6)]:
            if rng.random() < p:
                amenity_rows[(tid, amenity_id[name])] = ("Available", creator, created)
                amenity_state[(tid, amenity_id[name])] = "Available"
        for wd in range(7):
            new_hours.append((tid, wd, 1, o, c))
            hours_state[(tid, wd)] = f"{o}-{c}"
        if rng.random() < 0.1 and not hidden:            # 之後被品牌單位認領
            unit = unit_by_name[unit_name]
            new_mgmt.append((m0 + len(new_mgmt), tid, unit, rng.choice(unit_managers[unit]), "Active",
                             ts(between(created, END))))
            toilet_unit[tid] = unit
            unit_toilets[unit].append(tid)
    user_toilets = [t[0] for t in new_toilets]

    # ---------------------------------------------------------- 評論
    all_tids = list(toilet_weight)
    all_pool = Pool(all_tids, [toilet_weight[t] for t in all_tids])
    by_city = defaultdict(list)
    for t in all_tids:
        by_city[toilet_city[t]].append(t)
    local_pool = {c: Pool(ts_, [toilet_weight[t] for t in ts_]) for c, ts_ in by_city.items()}
    for t in all_tids:
        r = rng.random()
        toilet_trend[t] = -1.2 if r < 0.06 else 0.8 if r < 0.10 else 0.0
    recent = END - timedelta(days=120)

    r0 = base("review", "review_id")
    seen, reviews = set(), []       # reviews: [rid, tid, aid, rating, content, status, created, updated]
    while len(reviews) < N_REVIEWS:
        aid = user_pool.pick()
        tid = local_pool[user_home[aid]].pick() if rng.random() < 0.8 else all_pool.pick()
        if (tid, aid) in seen or tid in hidden_toilets:
            continue
        seen.add((tid, aid))
        created = between(max(user_created[aid], toilet_created[tid]), END)
        q = toilet_quality[tid] + (toilet_trend[tid] if created > recent else 0.0)
        rating = min(5, max(1, round(q + rng.gauss(0, 0.9))))
        updated = between(created, END) if rng.random() < 0.05 else created
        status = "Deleted" if rng.random() < 0.02 else "Active"
        reviews.append([r0 + len(reviews), tid, aid, rating, review_text(rating), status, created, updated])
    for rv in rng.sample(reviews, int(3600 * SCALE)):    # 因檢舉被隱藏
        rv[5] = "Hidden"

    # ---------------------------------------------------------- Manager 回覆
    rp0 = base("review_reply", "reply_id")
    replies = []
    for rv in reviews:
        unit = toilet_unit.get(rv[1])
        if rv[5] != "Active" or unit not in unit_managers:
            continue
        rate = unit_reply_rate[unit] * (1.0 if rv[3] <= 2 else 0.35 if rv[3] == 3 else 0.1)
        if rng.random() < rate:
            at = rv[6] + timedelta(hours=rng.lognormvariate(math.log(20), 1.0))
            if at < END:
                replies.append([rp0 + len(replies), rv[0], rng.choice(unit_managers[unit]),
                                rng.choice(REPLIES_BAD if rv[3] <= 3 else REPLIES_GOOD), "Active", at])
    hidden_replies = rng.sample(replies, 10)
    for rp in hidden_replies:
        rp[4] = "Hidden"

    # ---------------------------------------------------------- 照片、收藏
    p0 = base("photo", "photo_id")
    photos = []
    for i in range(N_PHOTOS):
        aid = user_pool.pick()
        tid = local_pool[user_home[aid]].pick() if rng.random() < 0.8 else all_pool.pick()
        created = between(max(user_created[aid], toilet_created[tid]), END)
        r = rng.random()
        photos.append([p0 + i, tid, aid, f"/uploads/seed/p{rng.randint(1, 8)}.svg",
                       rng.choice(PHOTO_CAPTIONS) if rng.random() < 0.5 else None,
                       "Hidden" if r < 0.01 else "Deleted" if r < 0.04 else "Active", created])
    favorites = {}
    while len(favorites) < N_FAVORITES:
        aid = user_pool.pick()
        tid = local_pool[user_home[aid]].pick() if rng.random() < 0.85 else all_pool.pick()
        if tid not in hidden_toilets:
            favorites.setdefault((aid, tid), between(max(user_created[aid], toilet_created[tid]), END))

    # ---------------------------------------------------------- 修改紀錄
    managed_tids = [t for u in unit_managers for t in unit_toilets[u]]
    managed_pool = Pool(managed_tids, [toilet_weight[t] for t in managed_tids])
    unclaimed = [t for t in user_toilets if t not in toilet_unit and t not in hidden_toilets]
    events = []                 # (submitted_at, kind, tid, submitter)
    for _ in range(N_SUGGEST):
        tid = managed_pool.pick() if rng.random() < 0.7 else all_pool.pick()
        if tid not in toilet_unit:
            continue
        aid = user_pool.pick()
        events.append((between(max(user_created[aid], toilet_created[tid]), END), "suggest", tid, aid))
    for _ in range(N_DIRECT):
        tid, aid = rng.choice(unclaimed), user_pool.pick()
        events.append((between(max(user_created[aid], toilet_created[tid]), END), "direct", tid, aid))
    for _ in range(N_MANAGER_EDIT):
        tid = managed_pool.pick()
        aid = rng.choice(unit_managers[toilet_unit[tid]])
        events.append((between(max(user_created[aid], toilet_created[tid]), END), "manager", tid, aid))

    # 先決定每筆建議的審核結果，再依「生效時間」（建議為審核時間，其餘為提交時間）排序套用，
    # 這樣 old_value / new_value 才會和廁所現況一路銜接。
    planned = []                # (effective_at, submitted_at, kind, tid, submitter, status, reviewed_by, reviewed_at, note)
    for at, kind, tid, aid in events:
        unit = toilet_unit.get(tid)
        status, reviewed_by, reviewed_at, note = "Applied", None, None, None
        if kind == "suggest":
            status = "Pending"
            if unit in unit_managers:
                done = at + timedelta(hours=unit_delay_h[unit] * rng.lognormvariate(0, 0.8))
                if done < END and rng.random() > 0.03:
                    status = "Applied" if rng.random() < 0.68 else "Rejected"
                    reviewed_by, reviewed_at = rng.choice(unit_managers[unit]), done
                    note = rng.choice(REJECT_NOTES) if status == "Rejected" else \
                        ("已更新，感謝協助" if rng.random() < 0.3 else None)
        planned.append((reviewed_at or at, at, kind, tid, aid, status, reviewed_by, reviewed_at, note))
    planned.sort(key=lambda e: e[0])

    contrib = [amenity_id[n] for n in ("衛生紙", "洗手乳", "免治馬桶", "尿布臺", "無障礙設施")]

    def make_item(tid: int, applied: bool, kind: str):
        """回傳 (field_name, old_value, new_value)；不更動現況，採用後由 apply_item 更新。"""
        state = toilet_state[tid]
        choices = ["floor_description", "description", "amenity", "amenity"]
        if kind == "manager":
            choices += ["operation_status"]
        if not applied:
            choices += ["hours", "hours", "operation_status", "toilet_name"]
        field = rng.choice(choices)
        if field in ("floor_description", "description"):
            old, new = state[field], rng.choice(FLOORS if field == "floor_description" else DESCS)
            if old == new:
                return None
            return field, old, new
        if field == "amenity":
            aid_ = rng.choice(contrib)
            old = amenity_state.get((tid, aid_))
            new = "Available" if rng.random() < 0.7 else "Unavailable"
            if old == new:
                return None
            return f"amenity:{aid_}", old, new
        if field == "operation_status":
            old = state["operation_status"]
            if old == "PermanentlyClosed":
                return None
            if applied:
                new = "Open" if old == "TemporarilyClosed" else \
                    "PermanentlyClosed" if rng.random() < 0.08 else "TemporarilyClosed"
            else:
                new = rng.choice(["PermanentlyClosed", "TemporarilyClosed"])
                if new == old:
                    return None
            return "operation_status", old, new
        if field == "hours":
            wd = rng.randrange(7)
            old = hours_state.get((tid, wd), "")
            new = rng.choice(["08:00-17:00", "09:00-18:00", "06:00-22:00", "00:00-23:59", ""])
            return (f"hours:{wd}", old, new) if old != new else None
        return "toilet_name", None, None        # 名稱建議的新舊值於下方補上

    def apply_item(tid: int, field: str, new) -> None:
        if field.startswith("amenity:"):
            amenity_state[(tid, int(field[8:]))] = new
        else:
            toilet_state[tid][field] = new

    cur.execute("SELECT toilet_id, toilet_name FROM toilet")
    toilet_name = dict(cur.fetchall())
    toilet_name.update({t[0]: t[5] for t in new_toilets})

    rev0 = base("toilet_revision", "revision_id")
    drafts = []                 # (submitted_at, revision 欄位..., items)
    version, last_update, closed_at = defaultdict(lambda: 1), {}, {}
    for effective, at, kind, tid, aid, status, reviewed_by, reviewed_at, note in planned:
        rtype = {"suggest": "UserSuggestion", "direct": "DirectUserEdit", "manager": "ManagerEdit"}[kind]
        applied = status == "Applied"
        made, used = [], set()
        for _ in range(rng.choice([1, 1, 1, 2, 2, 3])):
            item = make_item(tid, applied, kind)
            if item and item[0] not in used:
                if item[0] == "toilet_name":
                    item = ("toilet_name", toilet_name[tid],
                            toilet_name[tid] + rng.choice(["（近出口）", "（1樓）", "（新館）"]))
                used.add(item[0])
                made.append(item)
                if applied:
                    apply_item(tid, item[0], item[2])
        if not made:
            continue
        drafts.append((at, tid, aid, rtype, status, reviewed_by, reviewed_at, note, made))
        for field, _old, new in made:
            if applied and field.startswith("amenity:"):
                amenity_rows[(tid, int(field[8:]))] = (new, reviewed_by or aid, effective)
            if applied and field == "operation_status":
                closed_at[tid] = effective
        if applied:
            version[tid] += 1
            last_update[tid] = effective
    drafts.sort(key=lambda d: d[0])                     # revision_id 依提交順序編號
    revisions, items = [], []
    for n, (at, tid, aid, rtype, status, reviewed_by, reviewed_at, note, made) in enumerate(drafts):
        revisions.append((rev0 + n, tid, aid, rtype, status, reviewed_by, ts(at),
                          ts(reviewed_at) if reviewed_at else None, note))
        items += [(rev0 + n, k, field, old, new) for k, (field, old, new) in enumerate(made, 1)]

    # ---------------------------------------------------------- 公告
    a0 = base("announcement", "announcement_id")
    announcements = []          # [id, tid, author, title, content, status, published, expires]
    for tid, state in toilet_state.items():
        if state["operation_status"] == "TemporarilyClosed" and toilet_unit.get(tid) in unit_managers:
            pub = closed_at[tid]
            announcements.append([a0 + len(announcements), tid, rng.choice(unit_managers[toilet_unit[tid]]),
                                  "暫停開放公告", "本廁所因設備維修暫停開放，重新開放時間將另行公告。",
                                  "Published", pub, None])
    for _ in range(N_ANNOUNCE):
        tid = managed_pool.pick()
        author = rng.choice(unit_managers[toilet_unit[tid]])
        title, content = rng.choice(ANNOUNCEMENTS)
        pub = between(max(user_created[author], toilet_created[tid]), END)
        expires = pub + timedelta(days=rng.randint(3, 45)) if rng.random() < 0.7 else None
        age = (END - pub).days
        if age < 30:
            status = "Draft" if rng.random() < 0.2 else "Published"
        else:
            status = "Archived" if rng.random() < 0.7 else "Published"
        announcements.append([a0 + len(announcements), tid, author, title, content, status,
                              None if status == "Draft" else pub, None if status == "Draft" else expires])

    # ---------------------------------------------------------- 檢舉
    rep0 = base("report", "report_id")
    reports = []

    def add_reports(kind: str, target_id: int, author: int, after: datetime, n: int, resolved: bool):
        col = ["toilet", "review", "photo", "reply", "announcement"].index(kind)
        for reporter in rng.sample(user_ids, n + 1):
            if reporter == author or n == 0:
                continue
            n -= 1
            target = [None] * 5
            target[col] = target_id
            reports.append((rep0 + len(reports), reporter, *target, rng.choice(REPORT_REASONS[kind]),
                            "Resolved" if resolved else "Open",
                            ts(between(max(after, user_created[reporter]), END))))

    for rv in reviews:
        if rv[5] == "Hidden":
            add_reports("review", rv[0], rv[2], rv[6], REPORT_THRESHOLD, True)
    for rv in rng.sample(reviews, int(6000 * SCALE)):
        if rv[5] == "Active":
            add_reports("review", rv[0], rv[2], rv[6], rng.choice([1, 1, 2]), False)
    for ph in photos:
        if ph[5] == "Hidden":
            add_reports("photo", ph[0], ph[2], ph[6], REPORT_THRESHOLD, True)
    for ph in rng.sample(photos, 600):
        if ph[5] == "Active":
            add_reports("photo", ph[0], ph[2], ph[6], rng.choice([1, 1, 2]), False)
    for t in new_toilets:
        if t[0] in hidden_toilets:
            add_reports("toilet", t[0], t[3], toilet_created[t[0]], REPORT_THRESHOLD, True)
    for tid in rng.sample(unclaimed, 120):
        add_reports("toilet", tid, -1, toilet_created[tid], rng.choice([1, 1, 2]), False)
    for rp in hidden_replies:
        add_reports("reply", rp[0], rp[2], rp[5], REPORT_THRESHOLD, True)
    for rp in rng.sample(replies, 200):
        if rp[4] == "Active":
            add_reports("reply", rp[0], rp[2], rp[5], 1, False)
    archived = [a for a in announcements if a[5] == "Archived"]
    for an in rng.sample(archived, 5):
        add_reports("announcement", an[0], an[2], an[6], REPORT_THRESHOLD, True)
    for an in rng.sample([a for a in announcements if a[5] == "Published"], 50):
        add_reports("announcement", an[0], an[2], an[6], 1, False)

    # ---------------------------------------------------------- 寫入 PostgreSQL
    for t in new_toilets:                               # 帶入修改後的現況
        st = toilet_state[t[0]]
        t[7], t[11], t[12], t[14] = st["floor_description"], st["description"], st["operation_status"], version[t[0]]
        if t[0] in last_update:
            t[16] = ts(last_update[t[0]])
    copy_rows(cur, "toilet",
              ["toilet_id", "district_id", "category_id", "created_by", "official_no", "toilet_name", "address",
               "floor_description", "latitude", "longitude", "official_grade", "description",
               "operation_status", "visibility_status", "version", "created_at", "updated_at"], new_toilets)
    copy_rows(cur, "toilet_management",
              ["management_id", "toilet_id", "unit_id", "claimed_by", "management_status", "started_at"], new_mgmt)
    copy_rows(cur, "opening_hours", ["toilet_id", "weekday", "period_no", "open_time", "close_time"], new_hours)

    cur.execute("""CREATE TEMP TABLE tmp_toilet (toilet_id BIGINT, floor_description TEXT, description TEXT,
                   operation_status TEXT, version INT, updated_at TIMESTAMPTZ)""")
    copy_rows(cur, "tmp_toilet",
              ["toilet_id", "floor_description", "description", "operation_status", "version", "updated_at"],
              [(tid, st["floor_description"], st["description"], st["operation_status"], version[tid],
                ts(last_update[tid])) for tid, st in toilet_state.items()
               if tid in last_update and tid < t0])
    cur.execute("""UPDATE toilet t SET floor_description = s.floor_description, description = s.description,
                          operation_status = s.operation_status, version = s.version, updated_at = s.updated_at
                   FROM tmp_toilet s WHERE s.toilet_id = t.toilet_id""")
    cur.execute("""CREATE TEMP TABLE tmp_amenity (toilet_id BIGINT, amenity_id BIGINT, availability_status TEXT,
                   updated_by BIGINT, updated_at TIMESTAMPTZ)""")
    copy_rows(cur, "tmp_amenity", ["toilet_id", "amenity_id", "availability_status", "updated_by", "updated_at"],
              [(t, a, s, by, ts(at)) for (t, a), (s, by, at) in amenity_rows.items()])
    cur.execute("""INSERT INTO toilet_amenity (toilet_id, amenity_id, availability_status, updated_by, updated_at)
                   SELECT * FROM tmp_amenity
                   ON CONFLICT (toilet_id, amenity_id) DO UPDATE
                   SET availability_status = EXCLUDED.availability_status,
                       updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at""")

    copy_rows(cur, "review",
              ["review_id", "toilet_id", "account_id", "rating", "content", "review_status", "created_at", "updated_at"],
              ((*r[:6], ts(r[6]), ts(r[7])) for r in reviews))
    copy_rows(cur, "review_reply",
              ["reply_id", "review_id", "replied_by", "content", "reply_status", "created_at", "updated_at"],
              ((*r[:5], ts(r[5]), ts(r[5])) for r in replies))
    copy_rows(cur, "photo",
              ["photo_id", "toilet_id", "uploaded_by", "file_url", "caption", "photo_status", "created_at"],
              ((*p[:6], ts(p[6])) for p in photos))
    copy_rows(cur, "favorite", ["account_id", "toilet_id", "created_at"],
              ((a, t, ts(at)) for (a, t), at in favorites.items()))
    copy_rows(cur, "toilet_revision",
              ["revision_id", "toilet_id", "submitted_by", "revision_type", "revision_status", "reviewed_by",
               "submitted_at", "reviewed_at", "decision_note"], revisions)
    copy_rows(cur, "toilet_revision_item", ["revision_id", "item_no", "field_name", "old_value", "new_value"], items)
    copy_rows(cur, "announcement",
              ["announcement_id", "toilet_id", "authored_by", "title", "content", "announcement_status",
               "published_at", "expires_at"],
              ((*a[:6], ts(a[6]) if a[6] else None, ts(a[7]) if a[7] else None) for a in announcements))
    copy_rows(cur, "report",
              ["report_id", "reported_by", "toilet_id", "review_id", "photo_id", "reply_id", "announcement_id",
               "reason", "report_status", "created_at"], reports)

    for table, col in [("user_account", "account_id"), ("managing_unit", "unit_id"), ("toilet", "toilet_id"),
                       ("toilet_management", "management_id"), ("review", "review_id"),
                       ("review_reply", "reply_id"), ("photo", "photo_id"), ("toilet_revision", "revision_id"),
                       ("announcement", "announcement_id"), ("report", "report_id")]:
        cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}', '{col}'), (SELECT max({col}) FROM {table}))")
    conn.commit()
    # 批次匯入後 VACUUM：建立 visibility map（Index-Only Scan 才不用回表）並合併 GIN pending list
    conn.autocommit = True
    cur.execute("VACUUM ANALYZE")
    print(f"toilet(+user) {len(new_toilets)} / review {len(reviews)} / reply {len(replies)} / photo {len(photos)} / "
          f"favorite {len(favorites)} / revision {len(revisions)} / item {len(items)} / "
          f"announcement {len(announcements)} / report {len(reports)}")

    # ---------------------------------------------------------- MongoDB 行為紀錄
    public = [t for t in all_tids if t not in hidden_toilets]
    public_pool = Pool(public, [toilet_weight[t] for t in public])
    cell = 0.005
    grid = defaultdict(int)
    for t in public:
        lat, lng = toilet_pos[t]
        grid[(int(lat / cell), int(lng / cell))] += 1

    def nearby(lat: float, lng: float, radius: int) -> int:
        k = max(1, round(radius / 550))
        cy, cx = int(lat / cell), int(lng / cell)
        box = sum(grid.get((cy + dy, cx + dx), 0) for dy in range(-k, k + 1) for dx in range(-k, k + 1))
        return round(box * math.pi / 4 * (radius / (k * 550 + 275)) ** 2)

    def event_time() -> datetime:
        day = END - timedelta(days=int(180 * rng.random() ** 1.5))
        hour = rng.choices(range(24), weights=[1, 1, 1, 1, 1, 2, 4, 7, 9, 8, 8, 9, 11, 9, 8, 8, 9, 10, 11, 9, 7, 5, 3, 2])[0]
        return day.replace(hour=hour, minute=rng.randrange(60), second=rng.randrange(60))

    # 缺廁所熱點：搜尋多但附近幾乎沒有結果的地點
    deserts = []
    while len(deserts) < 40:
        lat, lng = toilet_pos[rng.choice(public)]
        lat, lng = lat + rng.uniform(-0.05, 0.05), lng + rng.uniform(-0.05, 0.05)
        if nearby(lat, lng, 1000) <= 1:
            deserts.append((lat, lng))

    docs = []
    for _ in range(N_VIEW):
        aid = user_pool.pick() if rng.random() < 0.6 else None
        tid = local_pool[user_home[aid]].pick() if aid and rng.random() < 0.8 else public_pool.pick()
        docs.append({"type": "view", "ts": event_time(), "account_id": aid, "toilet_id": tid})
    filter_amenities = [amenity_id[n] for n in ("無障礙設施", "親子廁間", "尿布臺", "性別友善", "衛生紙")]
    for _ in range(N_SEARCH):
        aid = user_pool.pick() if rng.random() < 0.6 else None
        if rng.random() < 0.15:
            lat, lng = rng.choice(deserts)
            lat, lng = lat + rng.gauss(0, 0.0015), lng + rng.gauss(0, 0.0015)
        else:
            lat, lng = toilet_pos[public_pool.pick()]
            lat, lng = lat + rng.gauss(0, 0.003), lng + rng.gauss(0, 0.003)
        radius = rng.choice([300, 500, 500, 500, 1000, 1000, 2000])
        filters, shrink = {}, 1.0
        if rng.random() < 0.25:
            filters["amenity_ids"] = rng.sample(filter_amenities, rng.choice([1, 1, 2]))
            shrink *= 0.15 ** len(filters["amenity_ids"])
        if rng.random() < 0.3:
            filters["open_now"] = True
            shrink *= 0.7
        if rng.random() < 0.15:
            filters["min_rating"] = rng.choice([3, 4, 4])
            shrink *= 0.5
        if rng.random() < 0.08:
            filters["category_id"] = rng.randint(1, 10)
            shrink *= 0.15
        docs.append({"type": "search", "ts": event_time(), "account_id": aid,
                     "lat": round(lat, 6), "lng": round(lng, 6), "radius": radius, "q": None,
                     "filters": filters, "result_count": min(300, round(nearby(lat, lng, radius) * shrink))})
    rng.shuffle(docs)
    events_col = MongoClient(MONGO_URL)[MONGO_DB]["events"]
    for i in range(0, len(docs), 20_000):
        events_col.insert_many(docs[i:i + 20_000], ordered=False)
    events_col.create_index([("type", ASCENDING), ("ts", ASCENDING)])
    events_col.create_index([("type", ASCENDING), ("toilet_id", ASCENDING)])
    print(f"mongo events {len(docs)}")


if __name__ == "__main__":
    main()

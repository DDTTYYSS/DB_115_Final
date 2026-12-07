#!/usr/bin/env python3
"""產生 ER diagram（Chen notation，TikZ）：report/figures/er.tex

    python3 report/figures/gen_er.py

圖例：方框 = entity；雙框 = weak entity（主鍵由 owner 的主鍵組成）；菱形 = relationship；
雙菱形 = identifying relationship；圓角長條 = attribute；底線 = key；虛底線 = partial key。
依助教的回饋，entity 上不畫 foreign key，entity 之間的參考一律以 relationship 表示：
這裡的 32 個 relationship 與 db/schema.sql 的 32 個 foreign key 一一對應。
"""
from pathlib import Path

out = []
PITCH = 3.2
X_UATTR, X_U, X_DL, X_M, X_LD, X_DR, X_T, X_TATTR = 1.05, 3.5, 6.5, 10.3, 14.2, 19.1, 22.2, 25.0
LANES = [16.55, 16.80, 17.05, 17.30]
ROW = {name: -5.6 - PITCH * i for i, name in enumerate(
    ["TOILET_MANAGEMENT", "FAVORITE", "TOILET_REVISION", "TOILET_REVISION_ITEM",
     "REVIEW", "REVIEW_REPLY", "PHOTO", "ANNOUNCEMENT", "REPORT"])}
Y_TOP, Y_BOTTOM = -4.9, ROW["REPORT"] - 2.95         # USER_ACCOUNT 與 TOILET 兩個長方框的上下緣
MID_W = 3.6                                          # 中間一欄 entity 的寬度


def tex(s):
    return s.replace("_", r"\_")


def awidth(name):
    return len(name) * 0.118 + 0.34


def entity(key, x, y, w=MID_W, h=0.62, weak=False, label=None):
    style = "weak" if weak else "ent"
    out.append(r"\node[%s,minimum width=%.2fcm,minimum height=%.2fcm] (%s) at (%.2f,%.2f) {%s};"
               % (style, w, h, key, x, y, tex(label or key)))


def attr(name, x, y, key=False, partial=False):
    w = awidth(name)
    text = r"\underline{%s}" % tex(name) if key else tex(name)
    nid = "a%d" % len(out)
    out.append(r"\node[att,minimum width=%.2fcm] (%s) at (%.2f,%.2f) {%s};" % (w, nid, x, y, text))
    if partial:
        out.append(r"\path[draw,line width=0.3pt,dash pattern=on 1.3pt off 0.9pt] (%.2f,%.2f) -- (%.2f,%.2f);"
                   % (x - w / 2 + 0.2, y - 0.125, x + w / 2 - 0.2, y - 0.125))
    return nid


def attr_rows(owner, x, y, names, side, maxw=10.2, shift=0.0):
    """在 entity 上方（side=+1）或下方（side=-1）排一到數列 attribute。names: 'name' / '*key' / '~partial'"""
    total_w = sum(awidth(n.lstrip("*~")) + 0.18 for n in names)
    nrows = max(1, -(-int(total_w * 100) // int(maxw * 100)))      # 無條件進位
    per_row = -(-len(names) // nrows)
    rows = [names[i:i + per_row] for i in range(0, len(names), per_row)]
    x += shift
    for ri, row in enumerate(rows):
        yy = y + side * (0.98 + 0.50 * ri)
        # 外側還有一列（且不只一個 attribute）時，這一列在中央留空隙讓外側的連線通過
        gap = 1.3 if ri + 1 < len(rows) and len(rows[ri + 1]) > 1 else 0.18
        half = len(row) // 2 if len(row) > 1 else 0
        left_w = sum(awidth(n.lstrip("*~")) + 0.18 for n in row[:half]) - (0.18 if half else 0)
        total = sum(awidth(n.lstrip("*~")) + 0.18 for n in row) - 0.18
        cx = x - gap / 2 - left_w if half and len(row) % 2 == 0 else x - total / 2
        for i, n in enumerate(row):
            name = n.lstrip("*~")
            w = awidth(name)
            nid = attr(name, cx + w / 2, yy, key=n.startswith("*"), partial=n.startswith("~"))
            anchor = "north" if side > 0 else "south"
            out.append(r"\draw[al] (%s.%s) -- (%s.%s);" % (nid, "south" if side > 0 else "north", owner, anchor))
            cx += w + (gap if i + 1 == half and len(row) % 2 == 0 else 0.18)


def attr_column(owner, x, y_center, names, owner_side):
    """把 attribute 排成一直行（USER_ACCOUNT 在左邊、TOILET 在右邊）"""
    step = 0.56
    y = y_center + step * (len(names) - 1) / 2
    for n in names:
        nid = attr(n.lstrip("*~"), x, y, key=n.startswith("*"))
        if owner_side == "west":
            out.append(r"\draw[al] (%s.east) -- (%s.west |- %s);" % (nid, owner, nid))
        else:
            out.append(r"\draw[al] (%s.west) -- (%s.east |- %s);" % (nid, owner, nid))
        y -= step


def diamond(key, x, y, ident=False):
    out.append(r"\node[%s] (%s) at (%.2f,%.2f) {%s};" % ("idrel" if ident else "rel", key, x, y, tex(key)))


def card(text, x, y):
    out.append(r"\node[card] at (%.2f,%.2f) {%s};" % (x, y, text))


def hlink(left, right, y, lcard, rcard, lx=None, rx=None):
    """水平連線 left -- right（高度 y），兩端標上 cardinality"""
    a = "(%s.east |- 0,%.2f)" % (left, y) if lx is None else "(%.2f,%.2f)" % (lx, y)
    b = "(%s.west |- 0,%.2f)" % (right, y) if rx is None else "(%.2f,%.2f)" % (rx, y)
    out.append(r"\draw[ln] %s -- %s;" % (a, b))


# ============================================================ 兩個長方框：USER_ACCOUNT、TOILET
uy = (Y_TOP + Y_BOTTOM) / 2
entity("USER_ACCOUNT", X_U, uy, w=2.5, h=Y_TOP - Y_BOTTOM)
entity("TOILET", X_T, uy, w=1.8, h=Y_TOP - Y_BOTTOM)
attr_column("USER_ACCOUNT", X_UATTR, ROW["TOILET_REVISION_ITEM"],
            ["*account_id", "display_name", "email", "password_hash", "account_status", "created_at"], "west")
attr_column("TOILET", X_TATTR, ROW["TOILET_REVISION_ITEM"],
            ["*toilet_id", "official_no", "toilet_name", "address", "floor_description", "latitude", "longitude",
             "description", "official_grade", "operation_status", "visibility_status", "version",
             "created_at", "updated_at"], "east")
U_E, T_W = X_U + 1.25, X_T - 0.9          # USER_ACCOUNT 右緣、TOILET 左緣

# ============================================================ 上方：成員與管理單位、行政區與類別
entity("UNIT_MEMBER", X_U, -1.6, w=2.6, weak=True)
attr_rows("UNIT_MEMBER", X_U, -1.6, ["member_status", "joined_at"], +1)
entity("MANAGING_UNIT", X_M, -1.6)
attr_rows("MANAGING_UNIT", X_M, -1.6,
          ["*unit_id", "unit_name", "contact_email", "verification_status", "created_at"], +1)
diamond("HAS_MEMBER", 6.6, -1.6, ident=True)
out.append(r"\draw[ln] (UNIT_MEMBER.east) -- (HAS_MEMBER.west) (HAS_MEMBER.east) -- (MANAGING_UNIT.west);")
card("N", X_U + 1.5, -1.42); card("1", X_M - MID_W / 2 - 0.2, -1.42)
diamond("HAS_MEMBERSHIP", X_U, -3.25, ident=True)
out.append(r"\draw[ln] (UNIT_MEMBER.south) -- (HAS_MEMBERSHIP.north) (HAS_MEMBERSHIP.south) -- (USER_ACCOUNT.north);")
card("N", X_U + 0.17, -2.12); card("1", X_U + 0.17, -4.68)
diamond("HOLDS", X_M, -3.55)
card("1", X_M + 0.17, -2.12); card("N", X_M + 0.17, ROW["TOILET_MANAGEMENT"] + 0.52)

entity("DISTRICT", X_T - 2.9, -1.6, w=2.2)
attr_rows("DISTRICT", X_T - 2.9, -1.6, ["*district_id", "city_name", "district_name"], +1, maxw=4)
entity("TOILET_CATEGORY", X_T + 2.4, -1.6, w=3.2)
attr_rows("TOILET_CATEGORY", X_T + 2.4, -1.6, ["*category_id", "category_name", "description"], +1, maxw=4)
diamond("CONTAINS", X_T - 1.5, -3.3)
diamond("CLASSIFIES", X_T + 1.5, -3.3)
out.append(r"\draw[ln] (DISTRICT.south) -- (CONTAINS.north) (CONTAINS.south) -- (%.2f,%.2f);" % (X_T - 0.45, Y_TOP))
out.append(r"\draw[ln] (TOILET_CATEGORY.south) -- (CLASSIFIES.north) (CLASSIFIES.south) -- (%.2f,%.2f);" % (X_T + 0.45, Y_TOP))
card("1", X_T - 2.9 + 0.5, -2.15); card("N", X_T - 1.05, Y_TOP + 0.3)
card("1", X_T + 2.4 - 0.5, -2.15); card("N", X_T + 1.05, Y_TOP + 0.3)

# ============================================================ 中間一欄：使用者與廁所之間的資料
MIDDLE = {
    # entity: (weak, attributes, attribute side, 左邊的 relationship, 右邊的 relationship)
    "TOILET_MANAGEMENT": (False, ["*management_id", "management_status", "started_at", "ended_at"], -1,
                          [("CLAIMS", False)], ("HAS_MANAGEMENT", False)),
    "FAVORITE": (True, ["created_at"], +1, [("SAVES", True)], ("SAVED_IN", True)),
    "TOILET_REVISION": (False, ["*revision_id", "revision_type", "revision_status", "submitted_at",
                                "reviewed_at", "decision_note"], +1,
                        [("SUBMITS_REVISION", False), ("REVIEWS_REVISION", False)], ("HAS_REVISION", False)),
    "TOILET_REVISION_ITEM": (True, ["~item_no", "field_name", "old_value", "new_value"], -1, [], None),
    "REVIEW": (False, ["*review_id", "rating", "content", "review_status", "created_at", "updated_at"], +1,
               [("WRITES", False)], ("RECEIVES_REVIEW", False)),
    "REVIEW_REPLY": (False, ["*reply_id", "content", "reply_status", "created_at", "updated_at"], -1,
                     [("REPLIES", False)], None),
    "PHOTO": (False, ["*photo_id", "file_url", "caption", "photo_status", "created_at"], +1,
              [("UPLOADS", False)], ("HAS_PHOTO", False)),
    "ANNOUNCEMENT": (False, ["*announcement_id", "title", "content", "announcement_status",
                             "published_at", "expires_at"], +1,
                     [("AUTHORS", False)], ("HAS_ANNOUNCEMENT", False)),
    "REPORT": (False, ["*report_id", "reason", "report_status", "created_at"], -1,
               [("REPORTS", False)], None),
}
WIDE = {"ANNOUNCEMENT": (11.6, 0.05), "TOILET_REVISION": (12.6, 0.7)}     # attribute 排成一列：(寬度上限, 往右移)
BOX_H = {"TOILET_REVISION": 1.6, "REPORT": 2.1}                           # 連線較多的 entity 畫高一點
for name, (weak, attrs, side, lefts, right) in MIDDLE.items():
    y = ROW[name]
    h = BOX_H.get(name, 0.62)
    entity(name, X_M, y, weak=weak, h=h)
    off = h / 2 - 0.31 + (0.1 if name == "TOILET_REVISION" else 0.0)      # 方框較高時，attribute 要再往外移
    maxw, shift = WIDE.get(name, (10.2, 0.0))
    attr_rows(name, X_M, y + side * off, attrs, side, maxw=maxw, shift=shift)
    for i, (rel, ident) in enumerate(lefts):
        dy = (0.56 - 1.12 * i) if len(lefts) > 1 else 0.0
        diamond(rel, X_DL, y + dy, ident)
        out.append(r"\draw[ln] (%.2f,%.2f) -- (%s.west) (%s.east) -- (%.2f,%.2f);"
                   % (U_E, y + dy, rel, rel, X_M - MID_W / 2, y + dy))
        card("1", U_E + 0.2, y + dy + 0.17); card("N", X_M - MID_W / 2 - 0.2, y + dy + 0.17)
    if right:
        rel, ident = right
        diamond(rel, X_DR, y, ident)
        out.append(r"\draw[ln] (%.2f,%.2f) -- (%s.west) (%s.east) -- (%.2f,%.2f);"
                   % (X_M + MID_W / 2, y, rel, rel, T_W, y))
        card("N", X_M + MID_W / 2 + 0.2, y + 0.17); card("1", T_W - 0.2, y + 0.17)

out.append(r"\draw[ln] (MANAGING_UNIT.south) -- (HOLDS.north) (HOLDS.south) -- (TOILET_MANAGEMENT.north);")

# TOILET_REVISION 1 -- N TOILET_REVISION_ITEM（identifying）
y = ROW["TOILET_REVISION"]
diamond("HAS_ITEM", X_M, y - PITCH / 2 - 0.2, ident=True)
out.append(r"\draw[ln] (TOILET_REVISION.south) -- (HAS_ITEM.north) (HAS_ITEM.south) -- (TOILET_REVISION_ITEM.north);")
card("1", X_M + 0.17, y - 1.02); card("N", X_M + 0.17, ROW["TOILET_REVISION_ITEM"] + 0.52)

# REVIEW 1 -- 1 REVIEW_REPLY
y = ROW["REVIEW"]
diamond("HAS_REPLY", X_M - 0.55, y - PITCH / 2)
out.append(r"\draw[ln] (%.2f,%.2f) -- (HAS_REPLY.north) (HAS_REPLY.south) -- (%.2f,%.2f);"
           % (X_M - 0.55, y - 0.31, X_M - 0.55, ROW["REVIEW_REPLY"] + 0.31))
card("1", X_M - 0.38, y - 0.52); card("1", X_M - 0.38, ROW["REVIEW_REPLY"] + 0.52)

# ============================================================ REPORT 的五種檢舉對象
ry = ROW["REPORT"]
diamond("TARGETED_TOILET", X_DR, ry - 0.75)
out.append(r"\draw[ln] (%.2f,%.2f) -- (TARGETED_TOILET.west) (TARGETED_TOILET.east) -- (%.2f,%.2f);"
           % (X_M + MID_W / 2, ry - 0.75, T_W, ry - 0.75))
card("N", X_M + MID_W / 2 + 0.2, ry - 0.60); card("1", T_W - 0.2, ry - 0.58)
# 由上而下的對象使用由外而內的直線通道，進入 REPORT 的高度由低而高，彼此不交叉
targets = [("REVIEW", "TARGETED_REVIEW", "below"), ("REVIEW_REPLY", "TARGETED_REPLY", "side"),
           ("PHOTO", "TARGETED_PHOTO", "below"), ("ANNOUNCEMENT", "TARGETED_ANNOUNCEMENT", "below")]
for i, (ent, rel, where) in enumerate(targets):
    y = ROW[ent]
    lane = LANES[len(targets) - 1 - i]
    enter_y = ry - 0.30 + 0.32 * i
    card("N", X_M + MID_W / 2 + 0.2, enter_y + 0.15)
    if where == "side":
        dy = y
        diamond(rel, X_LD, dy)
        out.append(r"\draw[ln] (%.2f,%.2f) -- (%s.west);" % (X_M + MID_W / 2, y, rel))
        card("1", X_M + MID_W / 2 + 0.2, y + 0.17)
    else:
        dy = y - PITCH / 2 + 0.3
        diamond(rel, X_LD, dy)
        ex = X_M + MID_W / 2 - 0.25
        out.append(r"\draw[ln] (%.2f,%.2f) |- (%s.west);" % (ex, y - 0.31, rel))
        card("1", ex + 0.17, y - 0.52)
    out.append(r"\draw[ln] (%s.east) -- (%.2f,%.2f) -- (%.2f,%.2f) -- (%.2f,%.2f);"
               % (rel, lane, dy, lane, enter_y, X_M + MID_W / 2, enter_y))

# USER_ACCOUNT 1 -- N TOILET（新增者）：橫跨最下方
cy = ry - 2.45
diamond("CREATES", X_M, cy)
out.append(r"\draw[ln] (%.2f,%.2f) -- (CREATES.west) (CREATES.east) -- (%.2f,%.2f);" % (U_E, cy, T_W, cy))
card("1", U_E + 0.2, cy + 0.17); card("N", T_W - 0.2, cy + 0.17)

# ============================================================ 下方：設施與開放時間
by = Y_BOTTOM - 3.3
entity("TOILET_AMENITY", X_T - 2.9, by, w=3.0, weak=True)
attr_rows("TOILET_AMENITY", X_T - 2.9, by, ["availability_status", "note", "updated_at"], -1)
entity("OPENING_HOURS", X_T + 2.4, by, w=3.0, weak=True)
attr_rows("OPENING_HOURS", X_T + 2.4, by, ["~weekday", "~period_no", "open_time", "close_time"], -1, maxw=3.0)
diamond("HAS_AMENITY", X_T - 1.5, by + 1.75, ident=True)
diamond("HAS_HOURS", X_T + 1.5, by + 1.75, ident=True)
out.append(r"\draw[ln] (%.2f,%.2f) -- (HAS_AMENITY.north) (HAS_AMENITY.south) -- (TOILET_AMENITY.north);" % (X_T - 0.45, Y_BOTTOM))
out.append(r"\draw[ln] (%.2f,%.2f) -- (HAS_HOURS.north) (HAS_HOURS.south) -- (OPENING_HOURS.north);" % (X_T + 0.45, Y_BOTTOM))
card("1", X_T - 1.05, Y_BOTTOM - 0.3); card("N", X_T - 2.9 + 0.95, by + 0.55)
card("1", X_T + 1.05, Y_BOTTOM - 0.3); card("N", X_T + 2.4 - 0.95, by + 0.55)
entity("AMENITY", X_M, by, w=2.2)
attr_rows("AMENITY", X_M, by, ["*amenity_id", "amenity_name", "description"], -1)
diamond("SPECIFIES", X_LD, by, ident=True)
out.append(r"\draw[ln] (AMENITY.east) -- (SPECIFIES.west) (SPECIFIES.east) -- (TOILET_AMENITY.west);")
card("1", X_M + 1.3, by + 0.17); card("N", X_T - 2.9 - 1.7, by + 0.17)
# USER_ACCOUNT 1 -- N TOILET_AMENITY（最近更新者）
diamond("UPDATES", X_DL, by + 1.75)
out.append(r"\draw[ln] (USER_ACCOUNT.south) |- (UPDATES.west) (UPDATES.east) -| (%.2f,%.2f);" % (X_T - 2.9 - 1.0, by + 0.31))
card("1", X_U + 0.17, Y_BOTTOM - 0.3); card("N", X_T - 2.9 - 0.83, by + 0.55)

HEADER = r"""%% 由 gen_er.py 產生，請勿手動修改
\begin{tikzpicture}[x=1cm,y=1cm,
  ent/.style={draw,line width=0.6pt,fill=blue!6,font=\sffamily\bfseries\fontsize{8}{9}\selectfont,inner sep=2pt},
  weak/.style={ent,double,double distance=1.1pt},
  att/.style={draw,line width=0.35pt,shape=rounded rectangle,fill=white,font=\sffamily\fontsize{7}{8}\selectfont,
    inner xsep=1.5pt,inner ysep=1pt,minimum height=0.38cm,text height=5pt,text depth=1.6pt},
  rel/.style={draw,line width=0.5pt,shape=diamond,aspect=2.6,fill=orange!12,
    font=\sffamily\fontsize{6.3}{7}\selectfont,inner sep=0.6pt},
  idrel/.style={rel,double,double distance=1.0pt},
  ln/.style={line width=0.5pt}, al/.style={line width=0.3pt,black!70},
  card/.style={font=\sffamily\bfseries\fontsize{7}{8}\selectfont,inner sep=0pt,text=red!70!black}]
"""
# attribute 的連線先畫（在最下層），所以把節點與線分開排序：先線後節點會被節點蓋住較整齊
lines = [o for o in out if o.startswith(r"\draw")]
nodes = [o for o in out if not o.startswith(r"\draw")]
path = Path(__file__).with_name("er.tex")
path.write_text(HEADER + "\n".join(nodes) + "\n\\begin{scope}[on background layer]\n"
                + "\n".join(lines) + "\n\\end{scope}\n\\end{tikzpicture}\n", encoding="utf-8")
print(f"{path}: {sum(1 for n in nodes if '[rel]' in n or '[idrel]' in n)} relationships")

#!/usr/bin/env python3
"""產生 relational schema diagram（TikZ）：report/figures/schema.tex

每個 relation 一列；主鍵加底線；foreign key 以箭頭指向被參考的主鍵。
指向同一個 relation 的 foreign key 共用一條同色的垂直幹線，避免線條糾結。
資料表定義要與 db/schema.sql 一致；修改 schema 後重新執行本程式即可。

    python3 report/figures/gen_schema.py
"""
from pathlib import Path

# (relation, [(attribute, flags)])；flags: P = primary key，U = unique，->X = 參考 relation X
SCHEMA = [
    ("USER_ACCOUNT", "account_id:P display_name email:U password_hash account_status created_at"),
    ("MANAGING_UNIT", "unit_id:P unit_name:U contact_email verification_status created_at"),
    ("UNIT_MEMBER", "account_id:P:->USER_ACCOUNT unit_id:P:->MANAGING_UNIT member_status joined_at"),
    ("DISTRICT", "district_id:P city_name district_name"),
    ("TOILET_CATEGORY", "category_id:P category_name:U description"),
    ("AMENITY", "amenity_id:P amenity_name:U description"),
    ("TOILET", "toilet_id:P district_id:->DISTRICT category_id:->TOILET_CATEGORY created_by:->USER_ACCOUNT "
               "official_no:U toilet_name address floor_description latitude longitude | description "
               "official_grade operation_status visibility_status version created_at updated_at"),
    ("TOILET_MANAGEMENT", "management_id:P toilet_id:->TOILET unit_id:->MANAGING_UNIT claimed_by:->USER_ACCOUNT "
                          "management_status started_at ended_at"),
    ("TOILET_AMENITY", "toilet_id:P:->TOILET amenity_id:P:->AMENITY availability_status note "
                       "updated_by:->USER_ACCOUNT updated_at"),
    ("OPENING_HOURS", "toilet_id:P:->TOILET weekday:P period_no:P open_time close_time"),
    ("REVIEW", "review_id:P toilet_id:->TOILET account_id:->USER_ACCOUNT rating content review_status "
               "created_at updated_at"),
    ("REVIEW_REPLY", "reply_id:P review_id:U:->REVIEW replied_by:->USER_ACCOUNT content reply_status "
                     "created_at updated_at"),
    ("PHOTO", "photo_id:P toilet_id:->TOILET uploaded_by:->USER_ACCOUNT file_url caption photo_status created_at"),
    ("FAVORITE", "account_id:P:->USER_ACCOUNT toilet_id:P:->TOILET created_at"),
    ("ANNOUNCEMENT", "announcement_id:P toilet_id:->TOILET authored_by:->USER_ACCOUNT title content "
                     "announcement_status published_at expires_at"),
    ("TOILET_REVISION", "revision_id:P toilet_id:->TOILET submitted_by:->USER_ACCOUNT revision_type "
                        "revision_status reviewed_by:->USER_ACCOUNT submitted_at reviewed_at decision_note"),
    ("TOILET_REVISION_ITEM", "revision_id:P:->TOILET_REVISION item_no:P field_name old_value new_value"),
    ("REPORT", "report_id:P reported_by:->USER_ACCOUNT toilet_id:->TOILET review_id:->REVIEW photo_id:->PHOTO "
               "reply_id:->REVIEW_REPLY announcement_id:->ANNOUNCEMENT reason report_status created_at"),
]

# 被參考的 relation 各一種顏色（由內而外排列幹線）
COLORS = {
    "TOILET_REVISION": "8C6D1F", "ANNOUNCEMENT": "7B4FA6", "REVIEW_REPLY": "B5477A", "PHOTO": "2E8B57",
    "REVIEW": "C2571A", "AMENITY": "5C7080", "TOILET_CATEGORY": "8A6D3B", "DISTRICT": "3B7A8A",
    "MANAGING_UNIT": "6B8E23", "TOILET": "C92A2A", "USER_ACCOUNT": "1C5FAD",
}

CW, PAD, BOX_H = 0.118, 0.24, 0.40      # 每個字元的寬度、欄位左右留白、欄位高度（cm）
LABEL_H = 0.30                          # relation 名稱的高度
DROP0, DROP_STEP = 0.11, 0.065          # foreign key 往下拉出的距離
TRUNK0, TRUNK_STEP = 0.30, 0.20         # 幹線與最左邊欄位的距離


def tex(s):
    return s.replace("_", r"\_")


def main():
    out = [r"% 由 gen_schema.py 產生，請勿手動修改", r"\begin{tikzpicture}[x=1cm,y=1cm,",
           r"  attr/.style={draw,line width=0.35pt,font=\ttfamily\fontsize{6.4}{7}\selectfont,inner sep=0pt,text height=4.6pt,text depth=1.8pt,",
           r"    minimum height=%.2fcm,anchor=south west}," % BOX_H,
           r"  rel/.style={font=\sffamily\bfseries\fontsize{6.8}{8}\selectfont,anchor=south west,inner sep=0pt},",
           r"  fk/.style={line width=0.5pt,-{Stealth[length=3.2pt,width=3.6pt]},rounded corners=1.2pt}]"]
    for name, hexcolor in COLORS.items():
        out.append(r"\definecolor{c%s}{HTML}{%s}" % (name.replace("_", ""), hexcolor))

    trunk_x = {name: -(TRUNK0 + TRUNK_STEP * i) for i, name in enumerate(COLORS)}
    pk_y = {}       # relation -> 主鍵欄位垂直中心
    fks = []        # (來源欄位中心 x, 來源欄位底部 y, 往下拉的距離, 目標)
    y = 0.0
    for rel, spec in SCHEMA:
        lines = [line.split() for line in spec.split("|")]
        y -= LABEL_H
        out.append(r"\node[rel] at (0,%.3f) {%s};" % (y + 0.05, tex(rel)))
        drop_no = 0
        rel_fks = []
        indent = 0.0
        for li, attrs in enumerate(lines):
            y -= BOX_H
            x = indent
            for a in attrs:
                parts = a.split(":")
                name, flags = parts[0], parts[1:]
                label = name + (" [UQ]" if "U" in flags else "")
                w = len(label) * CW + PAD
                text = tex(name)
                if "P" in flags:
                    text = r"\underline{%s}" % text
                if "U" in flags:
                    text += " [UQ]"
                out.append(r"\node[attr,minimum width=%.3fcm] at (%.3f,%.3f) {%s};" % (w, x, y, text))
                if li == 0 and x == 0.0:
                    pk_y[rel] = y + BOX_H / 2
                for f in flags:
                    if f.startswith("->"):
                        rel_fks.append((x + w / 2, y, DROP0 + DROP_STEP * drop_no, f[2:]))
                        drop_no += 1
                        if li == 0:
                            indent = x + w + 0.12      # 換行的欄位排在 foreign key 右邊，讓出往下的路徑
                x += w
        # 欄位太多而換行時，foreign key 要拉到最後一行的下方才轉彎
        for sx, sy, drop, target in rel_fks:
            fks.append((sx, sy, y - drop, target))
        y -= DROP0 + DROP_STEP * max(drop_no, 2) + 0.10

    # foreign key：欄位底部 → 往下 → 往左到幹線 → 沿幹線到目標主鍵
    for sx, sy, turn_y, target in fks:
        tx, ty = trunk_x[target], pk_y[target]
        out.append(r"\draw[fk,c%s] (%.3f,%.3f) -- (%.3f,%.3f) -- (%.3f,%.3f) -- (%.3f,%.3f) -- (0,%.3f);"
                   % (target.replace("_", ""), sx, sy, sx, turn_y, tx, turn_y, tx, ty, ty))
    out.append(r"\end{tikzpicture}")
    path = Path(__file__).with_name("schema.tex")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{path}: {len(SCHEMA)} relations, {len(fks)} foreign keys")


if __name__ == "__main__":
    main()

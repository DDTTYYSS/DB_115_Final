"""密碼雜湊、JWT、登入與 Manager 權限的 dependency。"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException

from .config import JWT_EXPIRE_DAYS, JWT_SECRET
from .db import tx


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


def make_token(account_id: int) -> str:
    payload = {"sub": str(account_id),
               "exp": datetime.now(timezone.utc) + timedelta(days=JWT_EXPIRE_DAYS)}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def _decode(authorization: str | None) -> int | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        payload = jwt.decode(authorization[7:].strip(), JWT_SECRET, algorithms=["HS256"])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def optional_account(authorization: str | None = Header(None)) -> int | None:
    """有帶合法 token 回 account_id，否則 None。"""
    return _decode(authorization)


def current_account(authorization: str | None = Header(None)) -> int:
    account_id = _decode(authorization)
    if account_id is None:
        raise HTTPException(401, "請先登入")
    return account_id


# Manager 判定：unit_member 為 Active 且所屬 managing_unit 為 Verified
UNITS_SQL = """
    SELECT mu.unit_id, mu.unit_name
    FROM unit_member um
    JOIN managing_unit mu ON mu.unit_id = um.unit_id
    WHERE um.account_id = %s
      AND um.member_status = 'Active'
      AND mu.verification_status = 'Verified'
    ORDER BY mu.unit_id
"""


def get_units(conn, account_id: int) -> list[dict]:
    return conn.execute(UNITS_SQL, (account_id,)).fetchall()


def account_obj(conn, account_id: int) -> dict:
    row = conn.execute(
        "SELECT account_id, display_name, email, account_status FROM user_account WHERE account_id = %s",
        (account_id,),
    ).fetchone()
    if row is None or row["account_status"] != "Active":
        raise HTTPException(401, "帳號不存在或已停用")
    units = get_units(conn, account_id)
    return {"account_id": row["account_id"], "display_name": row["display_name"],
            "email": row["email"], "is_manager": bool(units), "units": units}


@dataclass
class Manager:
    account_id: int
    unit_ids: list[int]


def require_manager(account_id: int = Depends(current_account)) -> Manager:
    """預先檢查：不是任何已驗證單位的有效成員就提早回 403。

    這是在另一個 transaction 讀的，只用來提早拒絕；寫入路徑一律在自己的 transaction 內
    以 lock_managed 重新確認，不依賴這裡的結果。
    """
    with tx() as conn:
        units = get_units(conn, account_id)
    if not units:
        raise HTTPException(403, "需要管理單位權限")
    return Manager(account_id, [u["unit_id"] for u in units])


def managed_by(conn, toilet_id: int, unit_ids: list[int]) -> dict | None:
    """該廁所目前若由 unit_ids 其中之一管理，回傳那筆 Active 管理關係。"""
    return conn.execute(
        """
        SELECT tm.management_id, tm.unit_id, mu.unit_name
        FROM toilet_management tm
        JOIN managing_unit mu ON mu.unit_id = tm.unit_id
        WHERE tm.toilet_id = %s
          AND tm.management_status = 'Active'
          AND tm.unit_id = ANY(%s::bigint[])
        """,
        (toilet_id, unit_ids),
    ).fetchone()


def require_managed(conn, toilet_id: int, manager: Manager) -> dict:
    """唯讀路徑用（例如 Manager 的公告列表）。寫入路徑請用 lock_managed。"""
    row = managed_by(conn, toilet_id, manager.unit_ids)
    if row is None:
        raise HTTPException(403, "這間廁所不在您的管理範圍內")
    return row


def lock_managed(conn, toilet_id: int, manager: Manager) -> dict:
    """Manager 寫入前，在「同一個 transaction」內持鎖重新確認權限，回傳 Active 的管理關係（含 unit_name）。

    [併行控制]
    1. `SELECT ... FROM toilet FOR SHARE` 鎖住廁所列。認領與解除管理都會先 `UPDATE toilet`
       （version + 1，取得與 FOR SHARE 衝突的列鎖），所以兩者互斥：
       - 解除管理先開始：這裡等它結束，之後重新讀到的管理關係已是 Ended -> 403；
       - 這裡先鎖住：解除管理等這個 transaction 結束，寫入時管理權仍然有效。
       用 FOR SHARE 而不是 FOR UPDATE：多位 Manager 對同一間廁所的回覆、公告彼此可以並行。
    2. 不使用 require_manager 預先讀到的 unit_ids，重新查詢「該帳號在已驗證單位中有 Active 成員資格，
       且該廁所的 Active 管理關係屬於這些單位之一」，並以 FOR SHARE OF um 鎖住成員資格列，
       讓同時進行的停權（unit_member 改為 Inactive）也與寫入互斥。

    鎖的順序固定為「內容列（revision / announcement / review_reply）-> toilet -> toilet_management」：
    呼叫者先鎖自己要改的內容列，再呼叫這個函式。核准建議需要 toilet 的 FOR UPDATE，
    呼叫者會在呼叫前先取得；同一個 transaction 已持有的 FOR UPDATE 包含 FOR SHARE，不會再等待。
    """
    if conn.execute("SELECT toilet_id FROM toilet WHERE toilet_id = %s FOR SHARE",
                    (toilet_id,)).fetchone() is None:
        raise HTTPException(404, "找不到這間廁所")
    row = conn.execute(
        """
        SELECT tm.management_id, tm.unit_id, mu.unit_name
        FROM toilet_management tm
        JOIN managing_unit mu ON mu.unit_id = tm.unit_id
        JOIN unit_member um ON um.unit_id = tm.unit_id
        WHERE tm.toilet_id = %s
          AND tm.management_status = 'Active'
          AND mu.verification_status = 'Verified'
          AND um.account_id = %s
          AND um.member_status = 'Active'
        FOR SHARE OF um
        """,
        (toilet_id, manager.account_id),
    ).fetchone()
    if row is None:
        raise HTTPException(403, "這間廁所不在您的管理範圍內")
    return row

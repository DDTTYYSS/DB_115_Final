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
    row = managed_by(conn, toilet_id, manager.unit_ids)
    if row is None:
        raise HTTPException(403, "這間廁所不在您的管理範圍內")
    return row

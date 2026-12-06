import re

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from ..auth import account_obj, hash_password, make_token, verify_password
from ..db import tx

router = APIRouter(prefix="/auth", tags=["auth"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterBody(BaseModel):
    email: str
    password: str
    display_name: str


class LoginBody(BaseModel):
    email: str
    password: str


@router.post("/register")
def register(body: RegisterBody):
    email = body.email.strip().lower()
    name = body.display_name.strip()
    if not EMAIL_RE.match(email) or len(email) > 255:
        raise HTTPException(400, "Email 格式錯誤")
    if not name or len(name) > 50:
        raise HTTPException(400, "顯示名稱須為 1 到 50 個字")
    if len(body.password) < 6:
        raise HTTPException(400, "密碼至少 6 個字元")
    with tx() as conn:
        try:
            row = conn.execute(
                """
                INSERT INTO user_account (display_name, email, password_hash)
                VALUES (%s, %s, %s)
                RETURNING account_id
                """,
                (name, email, hash_password(body.password)),
            ).fetchone()
        except UniqueViolation:
            raise HTTPException(409, "這個 Email 已經註冊過")
        account = account_obj(conn, row["account_id"])
    return {"token": make_token(account["account_id"]), "account": account}


@router.post("/login")
def login(body: LoginBody):
    with tx() as conn:
        row = conn.execute(
            "SELECT account_id, password_hash, account_status FROM user_account WHERE email = %s",
            (body.email.strip().lower(),),
        ).fetchone()
        if row is None or not verify_password(body.password, row["password_hash"]):
            raise HTTPException(401, "帳號或密碼錯誤")
        if row["account_status"] != "Active":
            raise HTTPException(403, "帳號已停用")
        account = account_obj(conn, row["account_id"])
    return {"token": make_token(account["account_id"]), "account": account}

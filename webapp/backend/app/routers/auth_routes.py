"""注册 / 登录 / 当前用户。用户存 app.web_users（webapp 专用，与正式表无关）。"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import create_token, hash_password, require_user, verify_password
from ..db import get_client

router = APIRouter(prefix="/api/auth", tags=["auth"])

_USERNAME_RE = re.compile(r"^[\w一-龥-]{2,32}$")


class RegisterIn(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=6, max_length=64)


class LoginIn(BaseModel):
    username: str
    password: str


def _table_exists() -> bool:
    return get_client().table_exists("app", "web_users")


@router.post("/register")
def register(body: RegisterIn):
    if not _USERNAME_RE.match(body.username):
        raise HTTPException(400, "用户名限 2-32 位，仅限中文/字母/数字/下划线/连字符")
    client = get_client()
    if not _table_exists():
        raise HTTPException(503, "用户表未初始化（请检查数据库连接）")
    exists = client.query_one(
        "SELECT id FROM app.web_users WHERE username = %s", [body.username]
    )
    if exists:
        raise HTTPException(409, "用户名已存在")
    # 首个注册用户自动成为 admin
    is_first = client.count("app", "web_users") == 0
    role = "admin" if is_first else "user"
    # 注意：query/query_one 不提交事务，写入必须走 execute()
    client.execute(
        "INSERT INTO app.web_users (username, password_hash, role) VALUES (%s, %s, %s)",
        [body.username, hash_password(body.password), role],
    )
    row = client.query_one(
        "SELECT id, role FROM app.web_users WHERE username = %s", [body.username]
    )
    token = create_token(row["id"], body.username, row["role"])
    return {
        "token": token,
        "user": {"user_id": row["id"], "username": body.username, "role": row["role"]},
        "is_first_admin": is_first,
    }


@router.post("/login")
def login(body: LoginIn):
    row = get_client().query_one(
        "SELECT id, username, password_hash, role FROM app.web_users WHERE username = %s",
        [body.username],
    )
    if row is None or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    token = create_token(row["id"], row["username"], row["role"])
    return {
        "token": token,
        "user": {"user_id": row["id"], "username": row["username"], "role": row["role"]},
    }


@router.get("/me")
def me(user: dict = Depends(require_user)):
    return user

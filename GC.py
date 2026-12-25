#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run Auto-Deploy Bot + GitHub Full Inline UI (Multi-Account + File Upload)
===============================================================================
- إصلاح شاشة Workspace Terms of Service (accounts.google.com/v3/signin/speedbump).
- منطق Cloud Run محفوظ مع مرونة أكبر في الخطوة الأولى.
- GitHub: أزرار Inline، حفظ عدة حسابات، تبديل بينها.
- تعديل الملفات: رسالة نصية أو ملف (Document).
"""

import asyncio
import base64
import io
import json
import logging
import os
import re
import signal
import sqlite3
import sys
import threading
import time
import traceback
import tempfile
import shutil
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional, Dict, Any, List
from urllib.parse import urlparse

import aiohttp
from telethon import TelegramClient, events, Button
from telethon.tl.types import DocumentAttributeFilename
from playwright.async_api import (
    async_playwright,
    TimeoutError as PlaywrightTimeoutError,
    expect,
)

# ═══════════════════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════════════════
def _env(key, default=None, required=False):
    v = os.getenv(key, default)
    if required and not v:
        raise RuntimeError(f"[CONFIG] متغير بيئة مفقود: {key}")
    return v

class Config:
    API_ID    = int(_env("API_ID", "0") or 0)
    API_HASH  = _env("API_HASH", required=True)
    BOT_TOKEN = _env("BOT_TOKEN", required=True)
    ADMIN_IDS: List[int] = [int(x) for x in (_env("ADMIN_IDS", "") or "").split(",") if x.strip().isdigit()]

    PORT           = int(_env("PORT", "8080"))
    DATA_DIR       = Path(_env("DATA_DIR", "data")).absolute()
    DB_PATH        = str(DATA_DIR / "bot.db")
    SESSION_NAME   = str(DATA_DIR / "session" / "bot")
    SCREENSHOT_DIR = str(Path(_env("SCREENSHOT_DIR", "screenshots")).absolute())
    LOG_DIR        = str(Path("logs").absolute())

    HEADLESS     = (_env("HEADLESS", "true") or "true").lower() in ("1", "true", "yes")
    MAX_RETRIES  = 1
    WORKER_COUNT = 1
    CLOUD_RUN_IMAGE = _env("CLOUD_RUN_IMAGE", "docker.io/ajndjd2/ahmed-vip1")

    GITHUB_CLIENT_ID = _env("GITHUB_CLIENT_ID", "")

    @classmethod
    def ensure_dirs(cls):
        for p in [cls.DATA_DIR, Path(cls.SESSION_NAME).parent, Path(cls.SCREENSHOT_DIR), Path(cls.LOG_DIR)]:
            p.mkdir(parents=True, exist_ok=True)

def setup_logger() -> logging.Logger:
    log = logging.getLogger("cloudrun-pro")
    if log.handlers: return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", datefmt="%H:%M:%S")
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)
    try:
        Config.ensure_dirs()
        fh = logging.FileHandler(os.path.join(Config.LOG_DIR, "bot.log"), encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except Exception: pass
    return log

logger = setup_logger()

# ═══════════════════════════════════════════════════════════════════════════
# TEMPLATES
# ═══════════════════════════════════════════════════════════════════════════
VLESS_UUID = "aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000"
VLESS_WS_PATH = "/Telegram/@AM2_D3/@AHMAD3214"
VLESS_TEMPLATE = f"vless://{VLESS_UUID}@google.com:443?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none&host={{domain}}&type=ws&sni={{domain}}#%40AHMAD3214"
JSON_TEMPLATE = r'''{"dns":{"fallbackStrategy":"disabledIfAnyMatch","hosts":{},"servers":[{"address":"tcp://8.8.8.8","fakedns":[{"ipPool":"198.18.0.0/15","poolSize":65535}],"queryStrategy":"UseIPv4"}]},"inbounds":[{"listen":"0.0.0.0","port":"1080","protocol":"dokodemo-door","settings":{"network":"tcp,udp","followRedirect":true},"tag":"tun-inbound"},{"listen":"127.0.0.1","port":"10808","protocol":"socks","settings":{"auth":"noauth","udp":true},"tag":"socks-inbound"}],"log":{"loglevel":"warning"},"outbounds":[{"mux":{"enabled":false},"protocol":"vless","proxySettings":{"tag":"AhMed","transportLayer":true},"settings":{"vnext":[{"address":"yt3.ggpht.com","port":443,"users":[{"encryption":"none","flow":"","id":"''' + VLESS_UUID + r'''","level":8}]}]},"streamSettings":{"network":"ws","security":"tls","tlsSettings":{"allowInsecure":true,"serverName":"yt3.ggpht.com"},"wsSettings":{"headers":{"Host":"__DOMAIN__"},"path":"''' + VLESS_WS_PATH + r'''"}},"tag":"VLESS"},{"domainStrategy":"AsIs","protocol":"http","settings":{"servers":[{"address":"57.144.120.4","port":8080}],"headers":{"Host":"yt3.ggpht.com:443","Proxy-Connection":"keep-alive","User-Agent":"FBAV/0.0","X-iorg-bsid":"@AM2_D3"}},"tag":"@AM2_D3"},{"protocol":"freedom","tag":"direct"},{"protocol":"blackhole","tag":"block"}],"policy":{"levels":{"8":{"connIdle":300,"downlinkOnly":1,"handshake":4,"uplinkOnly":1}}},"routing":{"domainStrategy":"AsIs","rules":[{"outboundTag":"direct","protocol":["dns"],"type":"field"},{"inboundTag":["tun-inbound","socks-inbound"],"outboundTag":"VLESS","type":"field"}]}}'''
DARKTUNNEL_BASE_URI = "darktunnel://eyJ0eXBlIjoiVkxFU1MiLCJuYW1lIjoi2YXYrNin2YbZiiDYp9iz2YrYpyDZiCDYp9ir2YrYsSAiLCJ2bGVzc1R1bm5lbENvbmZpZyI6eyJ2MnJheUNvbmZpZyI6eyJob3N0IjoiYWx0MTMueXQzLmdncGh0LmNvbSIsInBvcnQiOjQ0MywidXVpZCI6ImFhYWExMTExLWJiYmItNGNjYy04ZGRkLWVlZWVmZmZmMDAwMCIsInNlcnZlck5hbWVJbmRpY2F0aW9uIjoiYWx0MTMueXQzLmdncGh0LmNvbSIsIndzUGF0aCI6Ii9UZWxlZ3JhbS9AQU0yX0QzL0BBSE1BRDMyMTQiLCJ3c0hlYWRlckhvc3QiOiJhaG1lZC12aXAxLTQxNDAwODYxMjEyMy5ldXJvcGUtd2VzdDEucnVuLmFwcCJ9LCJpbmplY3RDb25maWciOnsiZW5hYmxlZCI6dHJ1ZSwibW9kZSI6IlBST1hZIiwicHJveHlIb3N0IjoiMTU3LjI0MC45LjM5IiwicGF5bG9hZCI6IkNPTk5FQ1QgW2hvc3RdOltwb3J0XSBIVFRQLzEuMVtjcmxmXXgtY29ubmVjdGVkLXRvOiAzNC4xNDMuNzIuMltjcmxmXXByb3h5LWNvbm5lY3Rpb246IGtlZXAtYWxpdmVbY3JsZl1jb25uZWN0aW9uOiBrZWVwLWFsaXZlW2NybGZddXNlci1hZ2VudDogRkJBVi8wLjAgW2NybGZdeC1pb3JnLWJzaWQ6IEBBTTJfRDNbY3JsZl1bY3JsZl0ifX19"

class AccountError(Exception): pass
class GoogleVerifyError(Exception): pass
class TaskCancelledError(Exception): pass
class PageMismatchError(Exception): pass
class GitHubError(Exception): pass

def extract_project_id(url: str) -> Optional[str]:
    m = re.search(r"(qwiklabs-gcp-[\w-]+)", url or "")
    return m.group(1) if m else None

def extract_domain_from_service_url(s: str) -> str:
    s = (s or "").strip()
    if s.startswith(("http://", "https://")): return urlparse(s).netloc.strip()
    return s.replace("http://", "").replace("https://", "").split("/")[0].strip()

def sanitize_filename(s: str) -> str:
    return re.sub(r"[^a-z0-9.\-]+", "_", s.lower()).strip("_") or "config"

def _b64_pad(s: str) -> str: return s + "=" * ((4 - len(s) % 4) % 4) if s else s

def darktunnel_decode(uri: str) -> dict:
    b64 = _b64_pad(uri.split("darktunnel://", 1)[1].strip())
    return json.loads(base64.b64decode(b64.encode("utf-8")).decode("utf-8"))

def darktunnel_encode(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return "darktunnel://" + base64.b64encode(raw).decode("utf-8")

def build_darktunnel_uri_with_host(new_host: str) -> str:
    data = darktunnel_decode(DARKTUNNEL_BASE_URI)
    stack = [data]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            if "wsHeaderHost" in cur: cur["wsHeaderHost"] = new_host
            stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
        elif isinstance(cur, list): stack.extend(v for v in cur if isinstance(v, (dict, list)))
    return darktunnel_encode(data)

# ═══════════════════════════════════════════════════════════════════════════
# DATABASE
# ═══════════════════════════════════════════════════════════════════════════
class Database:
    def __init__(self, path: str):
        self.path, self._lock = path, asyncio.Lock()
        self._init()

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory, _ = sqlite3.Row, c.execute("PRAGMA journal_mode=WAL")
        return c

    @contextmanager
    def _tx(self):
        conn = self._conn()
        try: yield conn; conn.commit()
        except: conn.rollback(); raise
        finally: conn.close()

    def _init(self):
        with self._tx() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT, first_name TEXT, joined_at TEXT,
                    is_blocked INTEGER DEFAULT 0,
                    active_github_id INTEGER
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER, chat_id INTEGER, message_id INTEGER,
                    sso_url TEXT, status TEXT DEFAULT 'pending',
                    project_id TEXT, deploy_url TEXT, error TEXT,
                    created_at TEXT, started_at TEXT, finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS github_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    github_login TEXT NOT NULL,
                    access_token TEXT NOT NULL,
                    linked_at TEXT,
                    UNIQUE(user_id, github_login)
                );
            """)
            try: c.execute("ALTER TABLE tasks ADD COLUMN message_id INTEGER")
            except: pass
            try: c.execute("ALTER TABLE users ADD COLUMN active_github_id INTEGER")
            except: pass

    async def add_user(self, uid, uname, fname):
        async with self._lock:
            with self._tx() as c:
                c.execute(
                    "INSERT INTO users (user_id,username,first_name,joined_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username",
                    (uid, uname, fname, datetime.utcnow().isoformat())
                )

    async def is_blocked(self, uid):
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT is_blocked FROM users WHERE user_id=?", (uid,)).fetchone()
                return bool(r[0]) if r else False

    async def create_task(self, uid, chat_id, msg_id, url):
        async with self._lock:
            with self._tx() as c:
                cur = c.execute(
                    "INSERT INTO tasks (user_id,chat_id,message_id,sso_url,status,created_at) "
                    "VALUES (?,?,?,?, 'pending', ?)",
                    (uid, chat_id, msg_id, url, datetime.utcnow().isoformat())
                )
                return cur.lastrowid

    async def has_active_task(self, uid):
        async with self._lock:
            with self._tx() as c:
                return c.execute(
                    "SELECT 1 FROM tasks WHERE user_id=? AND status IN ('pending','processing') LIMIT 1",
                    (uid,)
                ).fetchone() is not None

    async def next_pending_task(self):
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT * FROM tasks WHERE status='pending' ORDER BY id ASC LIMIT 1").fetchone()
                if not r: return None
                c.execute("UPDATE tasks SET status='processing', started_at=? WHERE id=?",
                          (datetime.utcnow().isoformat(), r["id"]))
                return dict(r)

    async def update_task(self, tid, **fields):
        if not fields: return
        sets, vals = ", ".join(f"{k}=?" for k in fields), list(fields.values()) + [tid]
        async with self._lock:
            with self._tx() as c: c.execute(f"UPDATE tasks SET {sets} WHERE id=?", vals)

    async def get_task_status(self, tid) -> str:
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
                return r["status"] if r else "unknown"

    async def recover_stuck_tasks(self):
        async with self._lock:
            with self._tx() as c:
                return c.execute("UPDATE tasks SET status='pending', started_at=NULL WHERE status='processing'").rowcount

    async def add_github_account(self, uid, login, token):
        async with self._lock:
            with self._tx() as c:
                c.execute(
                    "INSERT INTO github_accounts (user_id,github_login,access_token,linked_at) "
                    "VALUES (?,?,?,?) ON CONFLICT(user_id,github_login) DO UPDATE SET "
                    "access_token=excluded.access_token, linked_at=excluded.linked_at",
                    (uid, login, token, datetime.utcnow().isoformat())
                )
                row = c.execute(
                    "SELECT id FROM github_accounts WHERE user_id=? AND github_login=?",
                    (uid, login)
                ).fetchone()
                if row:
                    c.execute("UPDATE users SET active_github_id=? WHERE user_id=?", (row["id"], uid))

    async def list_github_accounts(self, uid):
        async with self._lock:
            with self._tx() as c:
                rows = c.execute(
                    "SELECT id, github_login, linked_at FROM github_accounts WHERE user_id=? ORDER BY linked_at DESC",
                    (uid,)
                ).fetchall()
                return [dict(r) for r in rows]

    async def get_active_github(self, uid):
        async with self._lock:
            with self._tx() as c:
                r = c.execute(
                    "SELECT ga.id, ga.github_login, ga.access_token FROM users u "
                    "JOIN github_accounts ga ON ga.id = u.active_github_id "
                    "WHERE u.user_id=?",
                    (uid,)
                ).fetchone()
                return dict(r) if r else None

    async def set_active_github(self, uid, account_id):
        async with self._lock:
            with self._tx() as c:
                c.execute("UPDATE users SET active_github_id=? WHERE user_id=?", (account_id, uid))

    async def remove_github_account(self, uid, account_id):
        async with self._lock:
            with self._tx() as c:
                c.execute("DELETE FROM github_accounts WHERE user_id=? AND id=?", (uid, account_id))
                r = c.execute("SELECT id FROM github_accounts WHERE user_id=? ORDER BY linked_at DESC LIMIT 1", (uid,)).fetchone()
                c.execute("UPDATE users SET active_github_id=? WHERE user_id=?", (r["id"] if r else None, uid))

# ═══════════════════════════════════════════════════════════════════════════
# HEALTH SERVER
# ═══════════════════════════════════════════════════════════════════════════
class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
    def log_message(self, *a): pass

def start_health_server():
    try:
        srv = HTTPServer(("0.0.0.0", Config.PORT), _HealthHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    except: pass

Config.ensure_dirs()
client = TelegramClient(Config.SESSION_NAME, Config.API_ID, Config.API_HASH)
db: Optional[Database] = None
_BOT_LOOP: Optional[asyncio.AbstractEventLoop] = None

# ═══════════════════════════════════════════════════════════════════════════
# GITHUB CLIENT
# ═══════════════════════════════════════════════════════════════════════════
GITHUB_API = "https://api.github.com"

class GitHubClient:
    def __init__(self, token: str):
        self.token = token
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def _get(self, url, **kw):
        async with aiohttp.ClientSession(headers=self.headers) as s:
            async with s.get(url, **kw) as r:
                if r.status == 401: raise GitHubError("Token غير صالح.")
                if r.status == 404: raise GitHubError("المستودع أو الملف غير موجود.")
                if r.status == 403: raise GitHubError("تجاوزت حد الطلبات أو لا صلاحية.")
                r.raise_for_status()
                return await r.json()

    async def list_repos(self):
        return await self._get(f"{GITHUB_API}/user/repos?per_page=100&sort=updated")

    async def list_contents(self, owner, repo, path=""):
        url = f"{GITHUB_API}/repos/{owner}/{repo}/contents/{path}".rstrip("/")
        return await self._get(url)

    async def get_file(self, owner, repo, path):
        data = await self._get(f"{GITHUB_API}/repos/{owner}/{repo}/contents/{path}")
        if isinstance(data, list): raise GitHubError("هذا مجلد.")
        if data.get("size", 0) > 1024 * 1024:
            raise GitHubError("الملف أكبر من 1MB.")
        content = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        return content, data["sha"]

    async def put_file(self, owner, repo, path, content, message, sha=None, branch=None):
        payload = {"message": message, "content": base64.b64encode(content.encode()).decode()}
        if sha: payload["sha"] = sha
        if branch: payload["branch"] = branch
        async with aiohttp.ClientSession(headers=self.headers) as s:
            async with s.put(f"{GITHUB_API}/repos/{owner}/{repo}/contents/{path}", json=payload) as r:
                if r.status == 409: raise GitHubError("تعارض SHA.")
                if r.status == 403: raise GitHubError("لا صلاحية كتابة.")
                if r.status == 404: raise GitHubError("المسار غير موجود.")
                r.raise_for_status()
                return await r.json()

    async def delete_file(self, owner, repo, path, sha, message, branch=None):
        payload = {"message": message, "sha": sha}
        if branch: payload["branch"] = branch
        async with aiohttp.ClientSession(headers=self.headers) as s:
            async with s.delete(f"{GITHUB_API}/repos/{owner}/{repo}/contents/{path}", json=payload) as r:
                r.raise_for_status()
                return await r.json()

# ═══════════════════════════════════════════════════════════════════════════
# GITHUB DEVICE FLOW
# ═══════════════════════════════════════════════════════════════════════════
async def github_device_flow_start(chat_id: int, msg_id: int):
    if not Config.GITHUB_CLIENT_ID:
        return await client.edit_message(chat_id, msg_id, "❌ GITHUB_CLIENT_ID غير مضبوط.")
    data = urllib.parse.urlencode({"client_id": Config.GITHUB_CLIENT_ID, "scope": "repo"}).encode()
    req = urllib.request.Request("https://github.com/login/device/code", data=data, headers={"Accept": "application/json"})
    try:
        resp = json.loads(urllib.request.urlopen(req, timeout=15).read())
    except Exception as e:
        return await client.edit_message(chat_id, msg_id, f"❌ فشل: {e}")

    device_code = resp["device_code"]
    user_code   = resp["user_code"]
    verify_url  = resp["verification_uri"]
    interval    = resp.get("interval", 5)
    expires_in  = resp.get("expires_in", 900)

    await client.edit_message(
        chat_id, msg_id,
        f"🔗 **ربط GitHub**\n\n1️⃣ افتح: {verify_url}\n2️⃣ الرمز: `{user_code}`\n3️⃣ وافق\n\n⏳ انتظار...",
        buttons=[[Button.url("🌐 فتح", verify_url)]],
    )
    asyncio.create_task(github_device_flow_poll(chat_id, msg_id, device_code, interval, expires_in))

async def github_device_flow_poll(chat_id, msg_id, device_code, interval, expires_in):
    deadline = time.time() + expires_in
    while time.time() < deadline:
        await asyncio.sleep(interval)
        data = urllib.parse.urlencode({
            "client_id": Config.GITHUB_CLIENT_ID,
            "device_code": device_code,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        }).encode()
        req = urllib.request.Request("https://github.com/login/oauth/access_token", data=data, headers={"Accept": "application/json"})
        try:
            resp = json.loads(urllib.request.urlopen(req, timeout=15).read())
        except Exception:
            continue

        if resp.get("access_token"):
            token = resp["access_token"]
            req2 = urllib.request.Request(f"{GITHUB_API}/user", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
            login = "unknown"
            try:
                login = json.loads(urllib.request.urlopen(req2, timeout=15).read()).get("login", "unknown")
            except Exception: pass
            await db.add_github_account(chat_id, login, token)
            try:
                await client.edit_message(
                    chat_id, msg_id,
                    f"✅ تم الربط! الحساب: `{login}`",
                    buttons=[[Button.inline("📂 لوحة GitHub", data=b"gh_menu")]],
                )
            except Exception: pass
            return

        err = resp.get("error")
        if err == "authorization_pending": continue
        elif err == "slow_down": interval += 5; continue
        elif err == "expired_token":
            try: await client.edit_message(chat_id, msg_id, "⏰ انتهت.", buttons=[[Button.inline("🔁 إعادة", data=b"gh_link")]])
            except: pass
            return
        elif err == "access_denied":
            try: await client.edit_message(chat_id, msg_id, "🚫 رفض.")
            except: pass
            return
        else:
            try: await client.edit_message(chat_id, msg_id, f"❌ {err}")
            except: pass
            return
    try: await client.edit_message(chat_id, msg_id, "⏰ انتهت المهلة.", buttons=[[Button.inline("🔁 إعادة", data=b"gh_link")]])
    except: pass

# ═══════════════════════════════════════════════════════════════════════════
# FLOW CONTEXT (يتعرف على Workspace Terms)
# ═══════════════════════════════════════════════════════════════════════════
class FlowContext:
    def __init__(self, page, chat_id: int, project_id: str, task_id: int, msg_id: int):
        self.page, self.chat_id, self.project_id = page, chat_id, project_id
        self.task_id, self.msg_id, self.authuser = task_id, msg_id, "0"
        self.last_update = 0

    async def check_cancel(self):
        status = await db.get_task_status(self.task_id)
        if status == "cancelled":
            raise TaskCancelledError("تم إلغاء العملية.")

    async def update_status(self, text: str, take_screenshot: bool = True, buttons=None):
        await self.check_cancel()
        if not self.msg_id: return
        if buttons is None:
            buttons = [[Button.inline("❌ إلغاء", data=f"cancel_{self.task_id}".encode())]]
        now = time.time()
        if now - self.last_update < 2:
            await asyncio.sleep(2 - (now - self.last_update))
        if take_screenshot:
            fname = f"status_{self.task_id}_{int(time.time())}.png"
            path = os.path.join(Config.SCREENSHOT_DIR, fname)
            try:
                await self.page.screenshot(path=path, full_page=True)
                await client.edit_message(self.chat_id, self.msg_id, text, file=path, buttons=buttons)
                os.remove(path)
            except Exception:
                try: await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
                except: pass
        else:
            try: await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
            except: pass
        self.last_update = time.time()

    async def verify_page(self, expected_keywords: list, step_name: str):
        for attempt in range(4):
            url = self.page.url.lower()
            content = (await self.page.content()).lower()

            # ✅ صفحة شروط Workspace → ليست خطأ
            if "workspacetermsofservice" in url or "welcome to your new account" in content:
                return

            if "accounts.google.com" in url:
                if "couldn't find your google account" in content or "تعذر العثور على حسابك" in content:
                    raise AccountError("الحساب غير موجود.")
                if "verify it's you" in content or "2-step verification" in content:
                    raise GoogleVerifyError("جوجل تطلب التحقق.")
                await self.page.wait_for_timeout(10000)
                continue

            if any(k in url or k in content for k in expected_keywords):
                return

            logger.info(f"verify_page({step_name}) attempt {attempt+1}: URL={self.page.url}")
            await self.page.wait_for_timeout(8000)

        raise PageMismatchError(f"ليس في صفحة ({step_name}). URL={self.page.url}")

# ═══════════════════════════════════════════════════════════════════════════
# SSO STEPS (مع معالجة Workspace Terms)
# ═══════════════════════════════════════════════════════════════════════════
async def _accept_workspace_terms(flow: FlowContext) -> bool:
    """يضغط على 'I understand' في صفحة Workspace Terms (داخل أي إطار)"""
    for frame in flow.page.frames:
        # جرّب عدة طرق للعثور على الزر
        for selector in [
            "text=I understand",
            "button:has-text('I understand')",
            "text=Agree",
            "button:has-text('Accept')",
        ]:
            try:
                btn = frame.locator(selector).first
                if await btn.is_visible(timeout=1500):
                    await btn.click()
                    return True
            except Exception:
                continue
    return False

async def step1_welcome_screen(flow: FlowContext):
    await flow.update_status("⏳ **[1/9] فتح الرابط...**")
    await flow.page.wait_for_timeout(2000)
    await flow.verify_page(["cloudskillsboost", "console.cloud.google.com", "qwiklabs"], "الترحيب")

    # ✅ إذا كنا في صفحة Workspace Terms
    url = flow.page.url.lower()
    content = (await flow.page.content()).lower()
    if "workspacetermsofservice" in url or "welcome to your new account" in content:
        await flow.update_status("📜 **[1/9] قبول شروط Workspace...**")
        await asyncio.sleep(2)
        clicked = await _accept_workspace_terms(flow)
        if not clicked:
            # جرّب Enter كخطة بديلة
            try:
                await flow.page.keyboard.press("Enter")
            except Exception:
                pass
        await flow.page.wait_for_load_state("domcontentloaded", timeout=30000)
        await flow.page.wait_for_timeout(3000)

    await flow.update_status("👋 **[2/9] تجاوز الترحيب...**")
    try:
        await flow.page.wait_for_selector("button, a[role='button'], [role='button']", timeout=10000)
    except Exception:
        pass
    await flow.page.keyboard.press("Enter")
    try:
        btn = flow.page.locator("text='I understand'")
        if await btn.is_visible(timeout=3000):
            await btn.click()
    except Exception:
        pass

async def step2_tos_and_country(flow: FlowContext):
    await flow.update_status("📜 **[3/9] قبول الشروط...**")
    try:
        agree = flow.page.get_by_role("button", name=re.compile("Agree and continue", re.I))
        await agree.wait_for(state="visible", timeout=20000)
        boxes = flow.page.get_by_role("checkbox")
        await boxes.nth(0).click()
        await asyncio.sleep(1)
        if await boxes.count() > 1:
            await boxes.nth(1).click()
        await agree.click()
        await flow.page.wait_for_load_state("domcontentloaded", timeout=30000)
        await flow.page.wait_for_timeout(3000)
    except Exception:
        pass

async def step3_enable_api(flow: FlowContext):
    await flow.update_status(f"🔌 **[4/9] فحص API...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await flow.page.wait_for_timeout(8000)
    await flow.verify_page(["run.googleapis.com", "cloud console", "apis"], "تفعيل API")
    enable = flow.page.get_by_role("button", name=re.compile("Enable", re.I))
    manage = flow.page.get_by_role("button", name=re.compile("Manage", re.I))
    disable_txt = flow.page.get_by_text(re.compile("Disable API", re.I))
    try:
        await expect(enable.or_(manage)).to_be_visible(timeout=25000)
        if await enable.is_visible():
            await enable.click()
            await expect(manage.or_(disable_txt)).to_be_visible(timeout=120000)
        elif await manage.is_visible():
            await flow.update_status("⏩ **[4/9] API مفعل مسبقاً.**")
    except Exception as e:
        raise Exception(f"فشل تفعيل API: {e}")

async def step4_create_cloud_run(flow: FlowContext):
    await flow.update_status(f"🚀 **[5/9] إنشاء الخدمة...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/run/create?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await flow.page.wait_for_timeout(10000)
    await flow.verify_page(["cloud run", "container image url", "create"], "إنشاء الخدمة")
    try:
        label = flow.page.get_by_text("Container Image URL").first
        await label.click()
        await flow.page.wait_for_timeout(500)
        await flow.page.keyboard.type(Config.CLOUD_RUN_IMAGE, delay=40)
    except Exception as e:
        raise Exception(f"فشل إدخال رابط الحاوية: {e}")
    await flow.page.wait_for_timeout(4000)
    try:
        await flow.page.get_by_role("radio", name="Allow public access").click()
        await flow.page.get_by_role("radio", name="Instance-based").click()
        try: await flow.page.get_by_role("button", name="Hide").click(timeout=2000)
        except: pass
        await flow.page.keyboard.press("End")
        await flow.page.wait_for_timeout(2000)
        await flow.page.get_by_role("button", name="Create").click(force=True)
    except Exception as e:
        raise Exception(f"فشل إعداد الخدمة: {e}")

async def step5_get_deployed_url(flow: FlowContext) -> str:
    await flow.update_status(f"⏳ **[6/9] انتظار النشر...**\n📦 `{flow.project_id}`")
    loc = flow.page.locator('a[href*="run.app"]')
    await loc.wait_for(state="visible", timeout=360000)
    href = await loc.get_attribute("href")
    if not href: raise Exception("لم أستطع قراءة الرابط.")
    return href

async def retry_step(flow: FlowContext, name: str, fn):
    last = None
    for i in range(Config.MAX_RETRIES):
        try: return await fn(flow)
        except (AccountError, GoogleVerifyError, TaskCancelledError, PageMismatchError) as e: raise e
        except Exception as e:
            last = e
            if i < Config.MAX_RETRIES - 1:
                await flow.update_status(f"⚠️ إعادة ({i+1})...\n`{str(e)[:100]}`")
                await asyncio.sleep(2)
    raise last

async def send_outputs(chat_id: int, domain: str):
    await client.send_message(chat_id, f"🔗 **VLESS:**\n`{VLESS_TEMPLATE.format(domain=domain)}`")
    try:
        bio = io.BytesIO(JSON_TEMPLATE.replace("__DOMAIN__", domain).encode("utf-8"))
        bio.name = f"v2ray-{sanitize_filename(domain)}.json"
        await client.send_file(chat_id, bio, force_document=True, attributes=[DocumentAttributeFilename(bio.name)], caption="📄 JSON")
    except: pass
    try:
        bio = io.BytesIO(build_darktunnel_uri_with_host(domain).encode("utf-8"))
        bio.name = f"زين و اسيا مجاني - {sanitize_filename(domain)}.dark"
        await client.send_file(chat_id, bio, force_document=True, attributes=[DocumentAttributeFilename(bio.name)], caption="🌑 DarkTunnel")
    except: pass

async def process_task(task: Dict[str, Any]):
    tid, chat_id, msg_id = task["id"], task["chat_id"], task["message_id"]
    project = extract_project_id(task["sso_url"])
    temp_dir, context, flow = None, None, None
    if not project:
        await client.edit_message(chat_id, msg_id, "❌ الرابط لا يحتوي Project ID.")
        await db.update_task(tid, status="failed", error="no_project_id")
        return
    await db.update_task(tid, project_id=project)
    try:
        temp_dir = tempfile.mkdtemp()
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=temp_dir,
                headless=Config.HEADLESS,
                args=[
                    '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage',
                    '--disable-blink-features=AutomationControlled', '--disable-infobars',
                    '--window-size=1920,1080'
                ],
                viewport={'width': 1920, 'height': 1080}, locale='en-US'
            )
            page = context.pages[0] if context.pages else await context.new_page()
            flow = FlowContext(page, chat_id, project, tid, msg_id)
            await flow.update_status("⏳ **تحضير المتصفح...**")
            await asyncio.sleep(3)
            await page.goto(task["sso_url"], wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(4000)
            await retry_step(flow, "welcome", step1_welcome_screen)
            await retry_step(flow, "tos", step2_tos_and_country)
            await retry_step(flow, "enable_api", step3_enable_api)
            await retry_step(flow, "create_run", step4_create_cloud_run)
            deploy_url = await retry_step(flow, "get_url", step5_get_deployed_url)
            domain = extract_domain_from_service_url(deploy_url)
            await flow.update_status(f"✅ **[9/9] تم النشر!**\n\n🌐 `{domain}`\n\n⏳ إرسال الملفات...", buttons=[])
            await send_outputs(chat_id, domain)
            await db.update_task(tid, status="done", deploy_url=deploy_url, finished_at=datetime.utcnow().isoformat())
    except TaskCancelledError:
        logger.info(f"Task #{tid} cancelled.")
        if flow: await flow.update_status("🛑 تم الإلغاء.", take_screenshot=False, buttons=[])
    except PageMismatchError as pme:
        logger.warning(f"Task #{tid} mismatch: {pme}")
        btn = [[Button.inline("🔁 إعادة", data=f"retry_{tid}".encode())]]
        if flow: await flow.update_status(f"🚫 **صفحة غير متوقعة:**\n\n{str(pme)[:300]}", buttons=btn)
        await db.update_task(tid, status="failed", error="page_mismatch", finished_at=datetime.utcnow().isoformat())
    except GoogleVerifyError as gve:
        btn = [[Button.inline("🔁 إعادة", data=f"retry_{tid}".encode())]]
        if flow: await flow.update_status(f"🚫 **حماية جوجل:**\n\n{str(gve)}", buttons=btn)
        await db.update_task(tid, status="failed", error="google_verify", finished_at=datetime.utcnow().isoformat())
    except AccountError as ae:
        if flow: await flow.update_status(f"🚫 **فشل الدخول:**\n\n{str(ae)}", buttons=[])
        await db.update_task(tid, status="failed", error=str(ae), finished_at=datetime.utcnow().isoformat())
    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        btn = [[Button.inline("🔁 إعادة", data=f"retry_{tid}".encode())]]
        if flow: await flow.update_status(f"❌ **فشل:**\n\n`{str(e)[:400]}`", buttons=btn)
        await db.update_task(tid, status="failed", error=str(e)[:1000], finished_at=datetime.utcnow().isoformat())
    finally:
        if context:
            try: await context.close()
            except: pass
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

async def worker():
    while True:
        try:
            task = await db.next_pending_task()
            if not task:
                await asyncio.sleep(3); continue
            await process_task(task)
        except asyncio.CancelledError: break
        except Exception: await asyncio.sleep(5)

# ═══════════════════════════════════════════════════════════════════════════
# GITHUB UI
# ═══════════════════════════════════════════════════════════════════════════
_ui_state: Dict[int, Dict[str, Any]] = {}
def _state(uid: int) -> Dict[str, Any]: return _ui_state.setdefault(uid, {})

async def _require_active(uid: int):
    return await db.get_active_github(uid)

async def render_github_home(event_or_uid, edit: bool = True):
    if hasattr(event_or_uid, "sender_id"):
        uid, chat_id = event_or_uid.sender_id, event_or_uid.chat_id
    else:
        uid = chat_id = event_or_uid

    acc = await db.get_active_github(uid)
    accounts = await db.list_github_accounts(uid)
    lines = ["📂 **لوحة GitHub**\n"]
    if acc:
        lines.append(f"👤 النشط: `{acc['github_login']}`")
        lines.append(f"🔢 الحسابات: {len(accounts)}\n")
    else:
        lines.append("⚠️ لا حساب مرتبط.\n")
    buttons = []
    if acc:
        buttons.append([Button.inline("📁 مستودعاتي", data=b"gh_repos")])
        buttons.append([Button.inline("➕ إضافة حساب", data=b"gh_link"),
                        Button.inline("🔄 تبديل", data=b"gh_switch")])
        buttons.append([Button.inline("❌ فصل النشط", data=b"gh_unlink_active")])
    else:
        buttons.append([Button.inline("➕ ربط GitHub", data=b"gh_link")])
        if accounts: buttons.append([Button.inline("🔄 تبديل", data=b"gh_switch")])
    text = "\n".join(lines)
    if edit and hasattr(event_or_uid, "edit"):
        try: return await event_or_uid.edit(text, buttons=buttons)
        except: pass
    await client.send_message(chat_id, text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"gh_menu"))
async def cb_gh_menu(event):
    await event.answer()
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_link"))
async def cb_gh_link(event):
    await event.answer("جاري...")
    await event.edit("⏳ جاري طلب رمز الربط...")
    await github_device_flow_start(event.chat_id, event.message_id)

@client.on(events.CallbackQuery(data=b"gh_switch"))
async def cb_gh_switch(event):
    uid = event.sender_id
    accounts = await db.list_github_accounts(uid)
    if not accounts: return await event.answer("لا حسابات.", alert=True)
    buttons = [[Button.inline(f"👤 {a['github_login']}", data=f"gh_use_{a['id']}".encode())] for a in accounts]
    buttons.append([Button.inline("🔙 رجوع", data=b"gh_menu")])
    await event.edit("🔄 **اختر الحساب:**", buttons=buttons)

@client.on(events.CallbackQuery(pattern=r"^gh_use_(\d+)$"))
async def cb_gh_use(event):
    await db.set_active_github(event.sender_id, int(event.pattern_match.group(1)))
    await event.answer("تم ✅")
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_unlink_active"))
async def cb_gh_unlink_active(event):
    uid = event.sender_id
    acc = await db.get_active_github(uid)
    if not acc: return await event.answer("لا حساب نشط.", alert=True)
    await db.remove_github_account(uid, acc["id"])
    await event.answer(f"فُصل {acc['github_login']}")
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_repos"))
async def cb_gh_repos(event):
    uid = event.sender_id
    acc = await _require_active(uid)
    if not acc: return await event.answer("اربط حساباً.", alert=True)
    gh = GitHubClient(acc["access_token"])
    try: repos = await gh.list_repos()
    except GitHubError as e:
        return await event.edit(f"❌ {e}", buttons=[[Button.inline("🔙 رجوع", data=b"gh_menu")]])
    if not repos:
        return await event.edit("لا مستودعات.", buttons=[[Button.inline("🔙 رجوع", data=b"gh_menu")]])
    _state(uid)["repos"] = repos
    _state(uid)["repos_offset"] = 0
    await _render_repos_page(event)

async def _render_repos_page(event):
    uid = event.sender_id
    repos = _state(uid).get("repos", [])
    off = _state(uid).get("repos_offset", 0)
    buttons = []
    for i, r in enumerate(repos[off:off+25], start=off):
        icon = "🔒" if r["private"] else "🌐"
        buttons.append([Button.inline(f"{icon} {r['full_name']}", data=f"gh_repo_{i}".encode())])
    if off + 25 < len(repos):
        buttons.append([Button.inline("➡️ المزيد", data=b"gh_repos_more")])
    buttons.append([Button.inline("🔙 رجوع", data=b"gh_menu")])
    await event.edit(f"📁 **مستودعاتك ({len(repos)}):**", buttons=buttons)

@client.on(events.CallbackQuery(data=b"gh_repos_more"))
async def cb_gh_repos_more(event):
    _state(event.sender_id)["repos_offset"] = _state(event.sender_id).get("repos_offset", 0) + 25
    await _render_repos_page(event)

@client.on(events.CallbackQuery(pattern=r"^gh_repo_(\d+)$"))
async def cb_gh_repo(event):
    uid = event.sender_id
    idx = int(event.pattern_match.group(1))
    repos = _state(uid).get("repos", [])
    if idx >= len(repos): return await event.answer("انتهى.", alert=True)
    _state(uid)["repo"] = repos[idx]["full_name"]
    _state(uid)["path"] = ""
    await show_contents(event, repos[idx]["full_name"], "", edit=True)

async def show_contents(event, repo_full, path, edit=True):
    uid = event.sender_id
    acc = await _require_active(uid)
    if not acc: return await event.answer("اربط حساباً.", alert=True)
    gh = GitHubClient(acc["access_token"])
    owner, repo = repo_full.split("/", 1)
    try: items = await gh.list_contents(owner, repo, path)
    except GitHubError as e:
        return await event.edit(f"❌ {e}", buttons=[[Button.inline("🔙 رجوع", data=b"gh_repos")]])
    if isinstance(items, dict): items = [items]
    _state(uid)["current_items"] = items
    _state(uid)["path"] = path
    title = f"📂 `{repo_full}/{path}`" if path else f"📂 `{repo_full}`"
    lines = [title, f"عناصر: {len(items)}\n"]
    buttons = []
    for i, it in enumerate(items[:30]):
        icon = "📁" if it["type"] == "dir" else "📄"
        size = it.get("size", 0)
        label = f"{icon} {it['name']}" + (f" ({size}B)" if it["type"] == "file" else "")
        buttons.append([Button.inline(label, data=f"gh_{'dir' if it['type']=='dir' else 'file'}_{i}".encode())])
    if len(items) > 30: lines.append(f"\n... و {len(items)-30}")
    if path: buttons.append([Button.inline("⬆️ أعلى", data=b"gh_up")])
    buttons.append([Button.inline("🔙 المستودعات", data=b"gh_repos"), Button.inline("🏠 الرئيسية", data=b"gh_menu")])
    text = "\n".join(lines)
    if edit:
        try: await event.edit(text, buttons=buttons)
        except: pass
    else:
        await client.send_message(event.chat_id, text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"gh_up"))
async def cb_gh_up(event):
    uid = event.sender_id
    path = _state(uid).get("path", "")
    repo = _state(uid).get("repo")
    if not repo: return await event.answer("لا مستودع.", alert=True)
    new_path = "/".join(path.split("/")[:-1]) if path else ""
    _state(uid)["path"] = new_path
    await show_contents(event, repo, new_path, edit=True)

@client.on(events.CallbackQuery(pattern=r"^gh_dir_(\d+)$"))
async def cb_gh_dir(event):
    uid = event.sender_id
    idx = int(event.pattern_match.group(1))
    items = _state(uid).get("current_items", [])
    if idx >= len(items): return await event.answer("انتهى.", alert=True)
    it = items[idx]
    repo = _state(uid).get("repo")
    path = _state(uid).get("path", "")
    new_path = f"{path}/{it['name']}" if path else it["name"]
    await show_contents(event, repo, new_path, edit=True)

@client.on(events.CallbackQuery(pattern=r"^gh_file_(\d+)$"))
async def cb_gh_file(event):
    uid = event.sender_id
    idx = int(event.pattern_match.group(1))
    items = _state(uid).get("current_items", [])
    if idx >= len(items): return await event.answer("انتهى.", alert=True)
    it = items[idx]
    acc = await _require_active(uid)
    gh = GitHubClient(acc["access_token"])
    repo = _state(uid)["repo"]
    owner, rname = repo.split("/", 1)
    path = _state(uid).get("path", "")
    full_path = f"{path}/{it['name']}" if path else it["name"]
    try: content, sha = await gh.get_file(owner, rname, full_path)
    except GitHubError as e:
        return await event.edit(f"❌ {e}", buttons=[[Button.inline("🔙 رجوع", data=b"gh_repos")]])
    _state(uid)["current_file"] = {"repo": repo, "path": full_path, "sha": sha}
    preview = content[:1500]
    text = f"📄 **{repo}/{full_path}**\n\n```\n{preview}\n```"
    if len(content) > 1500: text += f"\n\n... ({len(content)} حرف)"
    buttons = [
        [Button.inline("✏️ تعديل", data=b"gh_edit"), Button.inline("🗑️ حذف", data=b"gh_delete")],
        [Button.inline("🔙 رجوع", data=b"gh_back_to_dir"), Button.inline("🏠 الرئيسية", data=b"gh_menu")],
    ]
    await event.edit(text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"gh_back_to_dir"))
async def cb_gh_back_to_dir(event):
    uid = event.sender_id
    repo = _state(uid).get("repo")
    path = _state(uid).get("path", "")
    if repo: await show_contents(event, repo, path, edit=True)

@client.on(events.CallbackQuery(data=b"gh_edit"))
async def cb_gh_edit(event):
    uid = event.sender_id
    cf = _state(uid).get("current_file")
    if not cf: return await event.answer("لا ملف.", alert=True)
    _state(uid)["awaiting"] = "edit_content"
    await event.edit(
        f"✏️ **أرسل المحتوى الجديد** لـ `{cf['repo']}/{cf['path']}`\n\n"
        f"• رسالة نصية → تُحفظ كما هي\n"
        f"• ملف (Document) → يُرفع كاستبدال كامل\n\n"
        f"أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"gh_cancel_await")]],
    )

@client.on(events.CallbackQuery(data=b"gh_cancel_await"))
async def cb_gh_cancel_await(event):
    uid = event.sender_id
    _state(uid).pop("awaiting", None)
    _state(uid).pop("current_file", None)
    await event.answer("أُلغي.")
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_delete"))
async def cb_gh_delete(event):
    uid = event.sender_id
    cf = _state(uid).get("current_file")
    if not cf: return await event.answer("لا ملف.", alert=True)
    buttons = [[Button.inline("✅ نعم", data=b"gh_confirm_delete"), Button.inline("❌ لا", data=b"gh_back_to_dir")]]
    await event.edit(f"⚠️ حذف `{cf['repo']}/{cf['path']}`؟", buttons=buttons)

@client.on(events.CallbackQuery(data=b"gh_confirm_delete"))
async def cb_gh_confirm_delete(event):
    uid = event.sender_id
    cf = _state(uid).pop("current_file", None)
    if not cf: return await event.answer("لا ملف.", alert=True)
    acc = await _require_active(uid)
    gh = GitHubClient(acc["access_token"])
    owner, repo = cf["repo"].split("/", 1)
    try: await gh.delete_file(owner, repo, cf["path"], cf["sha"], f"Delete {cf['path']} via bot")
    except GitHubError as e:
        return await event.edit(f"❌ {e}", buttons=[[Button.inline("🔙 رجوع", data=b"gh_back_to_dir")]])
    await event.edit(f"🗑️ حُذف `{cf['repo']}/{cf['path']}`.", buttons=[[Button.inline("🏠 الرئيسية", data=b"gh_menu")]])

# ═══════════════════════════════════════════════════════════════════════════
# EDIT CONTENT HELPERS + TEXT + FILE HANDLERS
# ═══════════════════════════════════════════════════════════════════════════
async def _do_edit_content(event, content: str):
    uid = event.sender_id
    st = _state(uid)
    cf = st.pop("current_file", None)
    st.pop("awaiting", None)
    if not cf:
        return await event.reply("❌ انتهت صلاحية التعديل. أعد فتح الملف.")
    acc = await _require_active(uid)
    if not acc:
        return await event.reply("❌ اربط حساب GitHub أولاً.")
    gh = GitHubClient(acc["access_token"])
    owner, repo = cf["repo"].split("/", 1)
    try:
        await gh.put_file(
            owner, repo, cf["path"], content,
            f"Edit {cf['path']} via bot", sha=cf["sha"]
        )
        await event.reply(
            f"✅ **تم تحديث الملف!**\n`{cf['repo']}/{cf['path']}`\n📦 {len(content)} حرف",
            buttons=[
                [Button.inline("📂 العودة", data=b"gh_back_to_dir"),
                 Button.inline("🏠 الرئيسية", data=b"gh_menu")],
            ],
        )
    except GitHubError as e:
        await event.reply(f"❌ فشل التحديث: {e}")

@client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith("/")))
async def on_text(event):
    uid = event.sender_id
    st = _state(uid)

    if st.get("awaiting") == "edit_content":
        return await _do_edit_content(event, event.raw_text)

    sso = None
    for token in event.raw_text.strip().split():
        if extract_project_id(token):
            sso = token; break
    if not sso: return
    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))
    if await db.is_blocked(u.id): return await event.reply("🚫 محظور.")
    if await db.has_active_task(u.id): return await event.reply("⏳ مهمة قيد المعالجة.")
    msg = await event.reply(f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n⏳ البدء...")
    await db.create_task(u.id, event.chat_id, msg.id, sso)

@client.on(events.NewMessage(func=lambda e: e.is_private and e.document))
async def on_file(event):
    uid = event.sender_id
    st = _state(uid)

    if st.get("awaiting") != "edit_content":
        return

    cf = st.get("current_file")
    if not cf:
        return await event.reply("❌ لا يوجد ملف هدف محدد.")

    file_size = event.document.size if event.document else 0
    if file_size > 1024 * 1024:
        st.pop("awaiting", None)
        st.pop("current_file", None)
        return await event.reply(
            f"❌ الملف كبير جداً ({file_size // 1024} KB).\nحد Contents API هو 1MB."
        )

    try:
        raw = await event.download_media(bytes)
        content = raw.decode("utf-8", errors="replace")
    except Exception as e:
        return await event.reply(f"❌ فشل تحميل الملف: {e}")

    await event.reply(f"📥 استُلم الملف ({len(content)} حرف). جاري الرفع إلى GitHub...")
    await _do_edit_content(event, content)

# ═══════════════════════════════════════════════════════════════════════════
# /start, /cancel, Callbacks
# ═══════════════════════════════════════════════════════════════════════════
@client.on(events.NewMessage(pattern=r"^/start$"))
async def cmd_start(event):
    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))
    await event.respond(
        f"👋 أهلاً {u.first_name or 'صديقي'}!\nأرسل رابط SSO أو افتح لوحة GitHub.",
        buttons=[[Button.inline("📂 لوحة GitHub", data=b"gh_menu")]],
    )

@client.on(events.NewMessage(pattern=r"^/cancel$"))
async def cmd_cancel(event):
    st = _state(event.sender_id)
    st.pop("awaiting", None); st.pop("current_file", None)
    await event.reply("أُلغي.", buttons=[[Button.inline("📂 لوحة GitHub", data=b"gh_menu")]])

@client.on(events.CallbackQuery(pattern=r"^cancel_(\d+)$"))
async def on_cancel_button(event):
    await db.update_task(int(event.pattern_match.group(1)), status="cancelled")
    await event.edit("🛑 أُرسل الإلغاء...", buttons=None)

@client.on(events.CallbackQuery(pattern=r"^retry_(\d+)$"))
async def on_retry_button(event):
    tid = int(event.pattern_match.group(1))
    await event.edit("🔄 إعادة...")
    await db.update_task(tid, status="pending", error=None, started_at=None)
    await event.edit("✅ جُدولت من جديد.")

# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
async def main():
    global db, _BOT_LOOP
    Config.ensure_dirs()
    _BOT_LOOP = asyncio.get_running_loop()
    db = Database(Config.DB_PATH)
    await db.recover_stuck_tasks()
    start_health_server()
    await client.start(bot_token=Config.BOT_TOKEN)
    logger.info("✅ Bot online")
    workers = [asyncio.create_task(worker())]
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try: loop.add_signal_handler(sig, stop_event.set)
        except: pass
    run_task = asyncio.create_task(client.run_until_disconnected())
    stop_task = asyncio.create_task(stop_event.wait())
    try: await asyncio.wait({run_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in workers: w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        try: await client.disconnect()
        except: pass

if __name__ == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
    except Exception: traceback.print_exc()
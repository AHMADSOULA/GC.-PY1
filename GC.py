#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run Auto-Deploy Bot — 6 Steps + No Screenshots + Country + Duration + Used URL Block
===========================================================================================
- 6 خطوات فقط.
- بدون صور أثناء العمل، فقط رسالة نصية تتغير.
- صورة + رسالة عند حدوث خطأ أو رابط مستخدم مسبقاً أو حساب محذوف.
- عند النجاح: VLESS + مدة الاستغراق + الدولة.
- منع إعادة استخدام رابط SSO مستخدم.
- GitHub للأدمن فقط، حفظ الحسابات في ملف github_accounts.json + قاعدة البيانات.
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
    GITHUB_ACCOUNTS_FILE = str(Path(_env("GITHUB_ACCOUNTS_FILE", "github_accounts.json")).absolute())
    SESSION_NAME   = str(DATA_DIR / "session" / "bot")
    SCREENSHOT_DIR = str(Path(_env("SCREENSHOT_DIR", "screenshots")).absolute())
    LOG_DIR        = str(Path("logs").absolute())

    HEADLESS     = (_env("HEADLESS", "true") or "true").lower() in ("1", "true", "yes")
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
# VLESS & HELPERS
# ═══════════════════════════════════════════════════════════════════════════
VLESS_UUID = "aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000"
VLESS_TEMPLATE = (
    "vless://{uuid}@google.com:443"
    "?security=tls"
    "&sni=youtubei.googleapis.com"
    "&allowInsecure=0"
    "&type=ws"
    "&host={host}"
    "&path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214"
    "&encryption=none"
    "#%40AHMAD3214"
)

REGION_COUNTRY = {
    "us-central1": "الولايات المتحدة (Iowa)",
    "us-east1": "الولايات المتحدة (South Carolina)",
    "us-east4": "الولايات المتحدة (Virginia)",
    "us-west1": "الولايات المتحدة (Oregon)",
    "us-west2": "الولايات المتحدة (Los Angeles)",
    "us-west3": "الولايات المتحدة (Salt Lake City)",
    "us-west4": "الولايات المتحدة (Las Vegas)",
    "europe-west1": "بلجيكا",
    "europe-west2": "المملكة المتحدة (London)",
    "europe-west3": "ألمانيا (Frankfurt)",
    "europe-west4": "هولندا",
    "europe-west6": "سويسرا",
    "europe-central2": "بولندا",
    "asia-east1": "تايوان",
    "asia-east2": "هونغ كونغ",
    "asia-northeast1": "اليابان (Tokyo)",
    "asia-northeast2": "اليابان (Osaka)",
    "asia-northeast3": "كوريا الجنوبية",
    "asia-south1": "الهند (Mumbai)",
    "asia-southeast1": "سنغافورة",
    "asia-southeast2": "إندونيسيا",
    "australia-southeast1": "أستراليا (Sydney)",
    "me-central1": "قطر",
    "me-west1": "إسرائيل",
    "africa-south1": "جنوب أفريقيا",
}

class AccountError(Exception): pass
class AccountDeletedError(Exception): pass
class GoogleVerifyError(Exception): pass
class TaskCancelledError(Exception): pass
class PageMismatchError(Exception): pass
class ServiceExistsError(Exception): pass
class GitHubError(Exception): pass

def extract_project_id(url: str) -> Optional[str]:
    m = re.search(r"(qwiklabs-gcp-[\w-]+)", url or "")
    return m.group(1) if m else None

def extract_domain_from_service_url(s: str) -> str:
    s = (s or "").strip()
    if s.startswith(("http://", "https://")): return urlparse(s).netloc.strip()
    return s.replace("http://", "").replace("https://", "").split("/")[0].strip()

def extract_region_from_host(host: str) -> str:
    m = re.search(r"\.([a-z0-9-]+)\.run\.app", host or "")
    return m.group(1) if m else "غير معروف"

def country_from_region(region: str) -> str:
    return REGION_COUNTRY.get(region, region or "غير معروف")

# ═══════════════════════════════════════════════════════════════════════════
# JSON STORAGE (ملف حفظ حسابات GitHub)
# ═══════════════════════════════════════════════════════════════════════════
class GitHubStore:
    """يحفظ حسابات GitHub في ملف JSON: {user_id: [{login, token, linked_at, active}, ...]}"""
    def __init__(self, path: str):
        self.path = path
        self._lock = asyncio.Lock()
        self._data: Dict[str, List[Dict[str, Any]]] = {}
        self._load()

    def _load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            else:
                self._data = {}
        except Exception as e:
            logger.warning(f"فشل تحميل {self.path}: {e}")
            self._data = {}

    def _save_sync(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            logger.error(f"فشل حفظ {self.path}: {e}")

    async def save(self):
        async with self._lock:
            self._save_sync()

    async def add_account(self, uid: int, login: str, token: str):
        async with self._lock:
            key = str(uid)
            accounts = self._data.setdefault(key, [])
            existing = next((a for a in accounts if a["login"].lower() == login.lower()), None)
            if existing:
                existing["token"] = token
                existing["linked_at"] = datetime.utcnow().isoformat()
            else:
                accounts.append({
                    "login": login,
                    "token": token,
                    "linked_at": datetime.utcnow().isoformat(),
                })
            # اجعله النشط
            for a in accounts:
                a["active"] = (a["login"].lower() == login.lower())
            self._save_sync()

    async def list_accounts(self, uid: int) -> List[Dict[str, Any]]:
        return list(self._data.get(str(uid), []))

    async def get_active(self, uid: int) -> Optional[Dict[str, Any]]:
        accs = self._data.get(str(uid), [])
        if not accs: return None
        active = next((a for a in accs if a.get("active")), accs[-1])
        return active

    async def set_active(self, uid: int, login: str):
        async with self._lock:
            accs = self._data.get(str(uid), [])
            for a in accs:
                a["active"] = (a["login"].lower() == login.lower())
            self._save_sync()

    async def remove_account(self, uid: int, login: str):
        async with self._lock:
            key = str(uid)
            accs = self._data.get(key, [])
            accs = [a for a in accs if a["login"].lower() != login.lower()]
            if accs and not any(a.get("active") for a in accs):
                accs[-1]["active"] = True
            self._data[key] = accs
            self._save_sync()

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
                    is_blocked INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER, chat_id INTEGER, message_id INTEGER,
                    sso_url TEXT, status TEXT DEFAULT 'pending',
                    project_id TEXT, deploy_url TEXT, error TEXT,
                    created_at TEXT, started_at TEXT, finished_at TEXT
                );
                CREATE TABLE IF NOT EXISTS used_urls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sso_url TEXT UNIQUE,
                    project_id TEXT,
                    used_at TEXT,
                    deploy_url TEXT
                );
            """)
            try: c.execute("ALTER TABLE tasks ADD COLUMN message_id INTEGER")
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

    async def is_url_used(self, url: str) -> bool:
        async with self._lock:
            with self._tx() as c:
                return c.execute("SELECT 1 FROM used_urls WHERE sso_url=?", (url,)).fetchone() is not None

    async def mark_url_used(self, url: str, project_id: str, deploy_url: str = ""):
        async with self._lock:
            with self._tx() as c:
                c.execute(
                    "INSERT OR IGNORE INTO used_urls (sso_url, project_id, used_at, deploy_url) VALUES (?,?,?,?)",
                    (url, project_id, datetime.utcnow().isoformat(), deploy_url)
                )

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
gh_store: Optional[GitHubStore] = None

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
            # حفظ في الملف + قاعدة البيانات
            await gh_store.add_account(chat_id, login, token)
            try:
                await client.edit_message(
                    chat_id, msg_id,
                    f"✅ تم الربط! الحساب: `{login}`\n💾 تم حفظه في `github_accounts.json`",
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
# FLOW CONTEXT
# ═══════════════════════════════════════════════════════════════════════════
class FlowContext:
    def __init__(self, page, chat_id: int, project_id: str, task_id: int, msg_id: int):
        self.page, self.chat_id, self.project_id = page, chat_id, project_id
        self.task_id, self.msg_id = task_id, msg_id
        self.last_update = 0

    async def check_cancel(self):
        status = await db.get_task_status(self.task_id)
        if status == "cancelled":
            raise TaskCancelledError("تم إلغاء العملية.")

    async def update_status(self, text: str, buttons=None):
        await self.check_cancel()
        if not self.msg_id: return
        if buttons is None:
            buttons = [[Button.inline("❌ إلغاء", data=f"cancel_{self.task_id}".encode())]]
        try:
            await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
        except Exception:
            pass

    async def send_error_photo(self, text: str, buttons=None):
        try:
            path = os.path.join(Config.SCREENSHOT_DIR, f"err_{self.task_id}_{int(time.time())}.png")
            await self.page.screenshot(path=path, full_page=False)
            await client.send_message(self.chat_id, text, file=path, buttons=buttons)
            os.remove(path)
        except Exception:
            try:
                await client.send_message(self.chat_id, text, buttons=buttons)
            except Exception:
                pass

    async def verify_page(self, expected_keywords: list, step_name: str):
        for attempt in range(3):
            url = self.page.url.lower()
            content = (await self.page.content()).lower()

            # ✅ اكتشاف الحساب المحذوف / شاشة إدخال البريد
            if "accounts.google.com/v3/signin/identifier" in url or "accounts.google.com/signin/v2/identifier" in url:
                raise AccountDeletedError("الحساب محذوف أو غير موجود. الرابط لا يحتوي على جلسة صالحة.")

            if "workspacetermsofservice" in url or "welcome to your new account" in content:
                return

            if "accounts.google.com" in url:
                if "couldn't find your google account" in content or "تعذر العثور على حسابك" in content:
                    raise AccountDeletedError("الحساب محذوف أو غير موجود.")
                if "verify it's you" in content or "2-step verification" in content:
                    raise GoogleVerifyError("جوجل تطلب التحقق.")
                await self.page.wait_for_timeout(5000)
                continue

            if any(k in url or k in content for k in expected_keywords):
                return

            logger.info(f"verify_page({step_name}) attempt {attempt+1}: URL={self.page.url}")
            await self.page.wait_for_timeout(5000)

        raise PageMismatchError(f"ليس في صفحة ({step_name}). URL={self.page.url}")

# ═══════════════════════════════════════════════════════════════════════════
# 6 خطوات SSO
# ═══════════════════════════════════════════════════════════════════════════
async def _accept_workspace_terms(flow: FlowContext) -> bool:
    for frame in flow.page.frames:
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

async def step1_open_and_welcome(flow: FlowContext):
    await flow.update_status("⏳ **[1/6] فتح الرابط وتجاوز الترحيب...**")
    await flow.page.wait_for_timeout(1500)
    await flow.verify_page(["cloudskillsboost", "console.cloud.google.com", "qwiklabs"], "الترحيب")

    url = flow.page.url.lower()
    content = (await flow.page.content()).lower()
    if "workspacetermsofservice" in url or "welcome to your new account" in content:
        clicked = await _accept_workspace_terms(flow)
        if not clicked:
            try: await flow.page.keyboard.press("Enter")
            except Exception: pass
        await flow.page.wait_for_load_state("domcontentloaded", timeout=20000)

    try:
        await flow.page.wait_for_selector("button, a[role='button'], [role='button']", timeout=6000)
    except Exception:
        pass
    await flow.page.keyboard.press("Enter")
    try:
        btn = flow.page.locator("text='I understand'")
        if await btn.is_visible(timeout=2000):
            await btn.click()
    except Exception:
        pass

async def step2_accept_tos(flow: FlowContext):
    await flow.update_status("📜 **[2/6] قبول الشروط...**")
    try:
        agree = flow.page.get_by_role("button", name=re.compile("Agree and continue", re.I))
        await agree.wait_for(state="visible", timeout=12000)
        boxes = flow.page.get_by_role("checkbox")
        await boxes.nth(0).click()
        await asyncio.sleep(0.5)
        if await boxes.count() > 1:
            await boxes.nth(1).click()
        await agree.click()
        await flow.page.wait_for_load_state("domcontentloaded", timeout=20000)
    except Exception:
        pass

async def step3_enable_api(flow: FlowContext):
    await flow.update_status(f"🔌 **[3/6] تفعيل Cloud Run API...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await flow.page.wait_for_timeout(5000)
    await flow.verify_page(["run.googleapis.com", "cloud console", "apis"], "تفعيل API")
    enable = flow.page.get_by_role("button", name=re.compile("Enable", re.I))
    manage = flow.page.get_by_role("button", name=re.compile("Manage", re.I))
    disable_txt = flow.page.get_by_text(re.compile("Disable API", re.I))
    try:
        await expect(enable.or_(manage)).to_be_visible(timeout=20000)
        if await enable.is_visible():
            await enable.click()
            await expect(manage.or_(disable_txt)).to_be_visible(timeout=120000)
        elif await manage.is_visible():
            pass
    except Exception as e:
        raise Exception(f"فشل تفعيل API: {e}")

async def step4_create_service(flow: FlowContext):
    await flow.update_status(f"🚀 **[4/6] إنشاء الخدمة...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/run/create?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await flow.page.wait_for_timeout(7000)
    await flow.verify_page(["cloud run", "container image url", "create"], "إنشاء الخدمة")

    try:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text or "service already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً في هذا المشروع.")
    except ServiceExistsError:
        raise
    except Exception:
        pass

    try:
        label = flow.page.get_by_text("Container Image URL").first
        await label.click(timeout=15000)
        await flow.page.wait_for_timeout(500)
        await flow.page.keyboard.type(Config.CLOUD_RUN_IMAGE, delay=35)
    except PlaywrightTimeoutError:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")
        raise Exception("فشل الوصول إلى حقل Container Image URL.")
    except Exception as e:
        raise Exception(f"فشل إدخال رابط الحاوية: {e}")

    await flow.page.wait_for_timeout(5000)

    try:
        radio = flow.page.get_by_role("radio", name=re.compile("Instance-based", re.I))
        if await radio.is_visible(timeout=3000):
            await radio.click()
    except Exception:
        try:
            el = flow.page.get_by_text(re.compile("Instance-based", re.I)).first
            if await el.is_visible(timeout=2000):
                await el.click()
        except Exception:
            pass

    try:
        await flow.page.get_by_role("radio", name="Allow public access").click(timeout=4000)
    except Exception:
        pass

    try:
        await flow.page.get_by_role("button", name="Hide").click(timeout=1500)
    except Exception:
        pass

    await flow.page.keyboard.press("End")
    await flow.page.wait_for_timeout(1500)
    try:
        await flow.page.get_by_role("button", name="Create").click(force=True)
    except Exception as e:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")
        raise Exception(f"فشل الضغط على Create: {e}")

    await flow.page.wait_for_timeout(3000)
    try:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")
    except ServiceExistsError:
        raise
    except Exception:
        pass

async def step5_wait_deploy(flow: FlowContext) -> str:
    await flow.update_status(f"⏳ **[5/6] انتظار النشر...**\n📦 `{flow.project_id}`")
    loc = flow.page.locator('a[href*="run.app"]')
    await loc.wait_for(state="visible", timeout=360000)
    href = await loc.get_attribute("href")
    if not href: raise Exception("لم أستطع قراءة الرابط.")
    return href

async def step6_finalize(flow: FlowContext, deploy_url: str):
    await flow.update_status("✅ **[6/6] اكتمل النشر! جاري التحقق...**")
    await asyncio.sleep(1)

# ═══════════════════════════════════════════════════════════════════════════
# VLESS + Result
# ═══════════════════════════════════════════════════════════════════════════
async def send_result(chat_id: int, host: str, duration: float):
    vless = VLESS_TEMPLATE.format(uuid=VLESS_UUID, host=host)
    region = extract_region_from_host(host)
    country = country_from_region(region)
    mins, secs = divmod(int(duration), 60)
    dur_str = f"{mins}د {secs}ث" if mins else f"{secs}ث"
    await client.send_message(
        chat_id,
        f"✅ **تم النشر بنجاح!**\n\n"
        f"⏱ **المدة:** {dur_str}\n"
        f"🌍 **الدولة/المنطقة:** {country} (`{region}`)\n\n"
        f"🔗 **VLESS:**\n`{vless}`",
    )

# ═══════════════════════════════════════════════════════════════════════════
# PROCESS TASK
# ═══════════════════════════════════════════════════════════════════════════
async def process_task(task: Dict[str, Any]):
    tid, chat_id, msg_id = task["id"], task["chat_id"], task["message_id"]
    sso_url = task["sso_url"]
    project = extract_project_id(sso_url)
    temp_dir, context, flow = None, None, None
    start_time = time.time()

    if not project:
        await client.edit_message(chat_id, msg_id, "❌ الرابط لا يحتوي Project ID.")
        await db.update_task(tid, status="failed", error="no_project_id")
        return

    if await db.is_url_used(sso_url):
        await client.edit_message(chat_id, msg_id, "⚠️ هذا الرابط مستخدم من قبل!")
        await client.send_message(
            chat_id,
            f"🚫 **الرابط مستخدم من قبل!**\n\n"
            f"📦 `{project}`\n\n"
            f"لا يمكن إعادة النشر على نفس المشروع. أرسل رابط SSO جديد.",
        )
        await db.update_task(tid, status="failed", error="url_already_used", finished_at=datetime.utcnow().isoformat())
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

            await page.goto(sso_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(3000)

            await step1_open_and_welcome(flow)
            await step2_accept_tos(flow)
            await step3_enable_api(flow)
            await step4_create_service(flow)
            deploy_url = await step5_wait_deploy(flow)
            await step6_finalize(flow, deploy_url)

            host = extract_domain_from_service_url(deploy_url)
            duration = time.time() - start_time

            await db.mark_url_used(sso_url, project, deploy_url)
            await send_result(chat_id, host, duration)
            await db.update_task(tid, status="done", deploy_url=deploy_url, finished_at=datetime.utcnow().isoformat())

    except TaskCancelledError:
        logger.info(f"Task #{tid} cancelled.")
        if flow: await flow.update_status("🛑 تم الإلغاء.", buttons=[])
    except AccountDeletedError as ade:
        logger.warning(f"Task #{tid} account deleted: {ade}")
        if flow:
            await flow.send_error_photo(
                f"🚫 **الحساب محذوف أو غير موجود!**\n\n"
                f"📦 المشروع: `{project}`\n"
                f"🔍 السبب: {str(ade)}\n\n"
                f"💡 الرابط يحتوي على جلسة منتهية أو حساب محذوف. اطلب رابط SSO جديد."
            )
        await db.update_task(tid, status="failed", error="account_deleted", finished_at=datetime.utcnow().isoformat())
    except ServiceExistsError as see:
        logger.warning(f"Task #{tid} service exists: {see}")
        if flow:
            await flow.send_error_photo(
                f"⚠️ **الخدمة موجودة مسبقاً!**\n\n"
                f"📦 المشروع: `{project}`\n"
                f"🚫 توجد خدمة Cloud Run بنفس الاسم في هذا المشروع.\n\n"
                f"💡 استخدم مشروعاً جديداً أو رابط SSO آخر."
            )
        await db.update_task(tid, status="failed", error="service_exists", finished_at=datetime.utcnow().isoformat())
    except PageMismatchError as pme:
        logger.warning(f"Task #{tid} mismatch: {pme}")
        if flow: await flow.send_error_photo(f"🚫 **صفحة غير متوقعة:**\n{str(pme)[:300]}")
        await db.update_task(tid, status="failed", error="page_mismatch", finished_at=datetime.utcnow().isoformat())
    except GoogleVerifyError as gve:
        if flow: await flow.send_error_photo(f"🚫 **حماية جوجل:**\n{str(gve)}")
        await db.update_task(tid, status="failed", error="google_verify", finished_at=datetime.utcnow().isoformat())
    except AccountError as ae:
        if flow: await flow.send_error_photo(f"🚫 **فشل الدخول:**\n{str(ae)}")
        await db.update_task(tid, status="failed", error=str(ae), finished_at=datetime.utcnow().isoformat())
    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        if flow: await flow.send_error_photo(f"❌ **فشل:**\n`{str(e)[:400]}`")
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
                await asyncio.sleep(2); continue
            await process_task(task)
        except asyncio.CancelledError: break
        except Exception: await asyncio.sleep(3)

# ═══════════════════════════════════════════════════════════════════════════
# ADMIN CHECK
# ═══════════════════════════════════════════════════════════════════════════
async def is_admin(uid: int) -> bool:
    if Config.ADMIN_IDS:
        return uid in Config.ADMIN_IDS
    async with db._lock:
        with db._tx() as c:
            row = c.execute("SELECT user_id FROM users ORDER BY rowid ASC LIMIT 1").fetchone()
            return row is not None and row["user_id"] == uid

# ═══════════════════════════════════════════════════════════════════════════
# GITHUB UI (للأدمن فقط) — يقرأ من gh_store (JSON)
# ═══════════════════════════════════════════════════════════════════════════
_ui_state: Dict[int, Dict[str, Any]] = {}
def _state(uid: int) -> Dict[str, Any]: return _ui_state.setdefault(uid, {})

async def _require_active(uid: int):
    acc = await gh_store.get_active(uid)
    if not acc: return None
    return {"github_login": acc["login"], "access_token": acc["token"]}

async def render_github_home(event_or_uid, edit: bool = True):
    if hasattr(event_or_uid, "sender_id"):
        uid, chat_id = event_or_uid.sender_id, event_or_uid.chat_id
    else:
        uid = chat_id = event_or_uid

    if not await is_admin(uid):
        if hasattr(event_or_uid, "answer"):
            return await event_or_uid.answer("هذه الخدمة للمشرف فقط.", alert=True)
        return await client.send_message(chat_id, "🚫 هذه الخدمة للمشرف فقط.")

    acc = await gh_store.get_active(uid)
    accounts = await gh_store.list_accounts(uid)
    lines = ["📂 **لوحة GitHub (أدمن)**\n"]
    if acc:
        lines.append(f"👤 النشط: `{acc['login']}`")
        lines.append(f"🔢 الحسابات: {len(accounts)}")
        lines.append(f"💾 محفوظة في: `github_accounts.json`\n")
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
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    await event.answer("جاري...")
    await event.edit("⏳ جاري طلب رمز الربط...")
    await github_device_flow_start(event.chat_id, event.message_id)

@client.on(events.CallbackQuery(data=b"gh_switch"))
async def cb_gh_switch(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    accounts = await gh_store.list_accounts(uid)
    if not accounts: return await event.answer("لا حسابات.", alert=True)
    buttons = [[Button.inline(f"👤 {a['login']}", data=f"gh_use_{a['login']}".encode())] for a in accounts]
    buttons.append([Button.inline("🔙 رجوع", data=b"gh_menu")])
    await event.edit("🔄 **اختر الحساب:**", buttons=buttons)

@client.on(events.CallbackQuery(pattern=r"^gh_use_(.+)$"))
async def cb_gh_use(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    login = event.pattern_match.group(1).decode("utf-8")
    await gh_store.set_active(event.sender_id, login)
    await event.answer("تم ✅")
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_unlink_active"))
async def cb_gh_unlink_active(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    acc = await gh_store.get_active(uid)
    if not acc: return await event.answer("لا حساب نشط.", alert=True)
    await gh_store.remove_account(uid, acc["login"])
    await event.answer(f"فُصل {acc['login']}")
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_repos"))
async def cb_gh_repos(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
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
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["repos_offset"] = _state(event.sender_id).get("repos_offset", 0) + 25
    await _render_repos_page(event)

@client.on(events.CallbackQuery(pattern=r"^gh_repo_(\d+)$"))
async def cb_gh_repo(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    idx = int(event.pattern_match.group(1))
    repos = _state(uid).get("repos", [])
    if idx >= len(repos): return await event.answer("انتهى.", alert=True)
    _state(uid)["repo"] = repos[idx]["full_name"]
    _state(uid)["path"] = ""
    await show_contents(event, repos[idx]["full_name"], "", edit=True)

async def show_contents(event, repo_full, path, edit=True):
    uid = event.sender_id
    if not await is_admin(uid):
        return await event.answer("للمشرف فقط.", alert=True)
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
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    path = _state(uid).get("path", "")
    repo = _state(uid).get("repo")
    if not repo: return await event.answer("لا مستودع.", alert=True)
    new_path = "/".join(path.split("/")[:-1]) if path else ""
    _state(uid)["path"] = new_path
    await show_contents(event, repo, new_path, edit=True)

@client.on(events.CallbackQuery(pattern=r"^gh_dir_(\d+)$"))
async def cb_gh_dir(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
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
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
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
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    repo = _state(uid).get("repo")
    path = _state(uid).get("path", "")
    if repo: await show_contents(event, repo, path, edit=True)

@client.on(events.CallbackQuery(data=b"gh_edit"))
async def cb_gh_edit(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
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
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    cf = _state(uid).get("current_file")
    if not cf: return await event.answer("لا ملف.", alert=True)
    buttons = [[Button.inline("✅ نعم", data=b"gh_confirm_delete"), Button.inline("❌ لا", data=b"gh_back_to_dir")]]
    await event.edit(f"⚠️ حذف `{cf['repo']}/{cf['path']}`؟", buttons=buttons)

@client.on(events.CallbackQuery(data=b"gh_confirm_delete"))
async def cb_gh_confirm_delete(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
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
    if not await is_admin(uid):
        return await event.reply("🚫 للمشرف فقط.")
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

    if await db.is_url_used(sso):
        await event.reply(
            f"🚫 **الرابط مستخدم من قبل!**\n📦 `{extract_project_id(sso)}`\n\n"
            f"لا يمكن إعادة النشر على نفس المشروع. أرسل رابط SSO جديد.",
        )
        return

    msg = await event.reply(f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n⏳ البدء...")
    await db.create_task(u.id, event.chat_id, msg.id, sso)

@client.on(events.NewMessage(func=lambda e: e.is_private and e.document))
async def on_file(event):
    uid = event.sender_id
    if not await is_admin(uid):
        return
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
    await event.reply(f"📥 استُلم الملف ({len(content)} حرف). جاري الرفع...")
    await _do_edit_content(event, content)

# ═══════════════════════════════════════════════════════════════════════════
# /start, /cancel, Callbacks
# ═══════════════════════════════════════════════════════════════════════════
@client.on(events.NewMessage(pattern=r"^/start$"))
async def cmd_start(event):
    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))

    buttons = []
    if await is_admin(u.id):
        buttons = [[Button.inline("📂 لوحة GitHub (أدمن)", data=b"gh_menu")]]

    await event.respond(
        f"👋 أهلاً {u.first_name or 'صديقي'}!\nأرسل رابط SSO للنشر التلقائي.",
        buttons=buttons if buttons else None,
    )

@client.on(events.NewMessage(pattern=r"^/cancel$"))
async def cmd_cancel(event):
    st = _state(event.sender_id)
    st.pop("awaiting", None); st.pop("current_file", None)
    if await is_admin(event.sender_id):
        await event.reply("أُلغي.", buttons=[[Button.inline("📂 لوحة GitHub", data=b"gh_menu")]])
    else:
        await event.reply("أُلغي.")

@client.on(events.CallbackQuery(pattern=r"^cancel_(\d+)$"))
async def on_cancel_button(event):
    await db.update_task(int(event.pattern_match.group(1)), status="cancelled")
    await event.edit("🛑 أُرسل الإلغاء...", buttons=None)

# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
async def main():
    global db, gh_store
    Config.ensure_dirs()
    db = Database(Config.DB_PATH)
    gh_store = GitHubStore(Config.GITHUB_ACCOUNTS_FILE)
    await db.recover_stuck_tasks()
    start_health_server()
    await client.start(bot_token=Config.BOT_TOKEN)
    logger.info("✅ Bot online")
    logger.info(f"💾 GitHub accounts file: {Config.GITHUB_ACCOUNTS_FILE}")
    logger.info(f"👑 ADMIN_IDS = {Config.ADMIN_IDS or 'غير مضبوط (أول مستخدم يصبح أدمن)'}")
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
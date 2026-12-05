#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run Auto-Deploy Bot — PRO (Fixed)
=======================================
الإصلاحات:
- ✅ تصحيح sqlite3 async context bug (السبب الرئيسي)
- ✅ WAL mode + check_same_thread=False
- ✅ استرجاع المهام العالقة عند بدء التشغيل
- ✅ معالجة SIGTERM (إيقاف نظيف على Railway)
- ✅ مسار session مطلق وآمن
- ✅ تحقق من API_ID عند البداية
- ✅ تسجيل أوضح + استقرار أعلى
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
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional, Dict, Any, List
from urllib.parse import urlparse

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

    ADMIN_IDS: List[int] = [
        int(x) for x in (_env("ADMIN_IDS", "") or "").split(",") if x.strip().isdigit()
    ]

    PORT           = int(_env("PORT", "8080"))
    DATA_DIR       = Path(_env("DATA_DIR", "data")).absolute()
    DB_PATH        = str(DATA_DIR / "bot.db")
    SESSION_NAME   = str(DATA_DIR / "session" / "bot")
    SCREENSHOT_DIR = str(Path(_env("SCREENSHOT_DIR", "screenshots")).absolute())
    LOG_DIR        = str(Path("logs").absolute())

    HEADLESS     = (_env("HEADLESS", "true") or "true").lower() in ("1", "true", "yes")
    MAX_RETRIES  = int(_env("MAX_RETRIES", "3"))
    WORKER_COUNT = int(_env("WORKER_COUNT", "1"))

    CLOUD_RUN_IMAGE = _env("CLOUD_RUN_IMAGE", "docker.io/ajndjd2/ahmed-vip1")

    @classmethod
    def ensure_dirs(cls):
        for p in [cls.DATA_DIR, Path(cls.SESSION_NAME).parent,
                  Path(cls.SCREENSHOT_DIR), Path(cls.LOG_DIR)]:
            p.mkdir(parents=True, exist_ok=True)


# ═══════════════════════════════════════════════════════════════════════════
# LOGGER
# ═══════════════════════════════════════════════════════════════════════════
def setup_logger() -> logging.Logger:
    log = logging.getLogger("cloudrun-pro")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)
    try:
        Config.ensure_dirs()
        fh = logging.FileHandler(os.path.join(Config.LOG_DIR, "bot.log"), encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except Exception:
        pass
    return log


logger = setup_logger()

# ═══════════════════════════════════════════════════════════════════════════
# TEMPLATES
# ═══════════════════════════════════════════════════════════════════════════
VLESS_UUID    = "aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000"
VLESS_WS_PATH = "/Telegram/@AM2_D3/@AHMAD3214"

VLESS_TEMPLATE = (
    f"vless://{VLESS_UUID}@google.com:443"
    f"?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none"
    "&host={domain}&type=ws&sni={domain}#%40AHMAD3214"
)

JSON_TEMPLATE = r'''{
  "dns": {
    "fallbackStrategy": "disabledIfAnyMatch",
    "hosts": {},
    "servers": [
      {
        "address": "tcp://8.8.8.8",
        "fakedns": [{"ipPool": "198.18.0.0/15", "poolSize": 65535}],
        "queryStrategy": "UseIPv4"
      }
    ]
  },
  "inbounds": [
    {
      "listen": "0.0.0.0", "port": "1080", "protocol": "dokodemo-door",
      "settings": {"network": "tcp,udp", "followRedirect": true},
      "tag": "tun-inbound"
    },
    {
      "listen": "127.0.0.1", "port": "10808", "protocol": "socks",
      "settings": {"auth": "noauth", "udp": true},
      "tag": "socks-inbound"
    }
  ],
  "log": {"loglevel": "warning"},
  "outbounds": [
    {
      "mux": {"enabled": false},
      "protocol": "vless",
      "proxySettings": {"tag": "AhMed", "transportLayer": true},
      "settings": {
        "vnext": [{
          "address": "yt3.ggpht.com", "port": 443,
          "users": [{"encryption": "none", "flow": "", "id": "''' + VLESS_UUID + r'''", "level": 8}]
        }]
      },
      "streamSettings": {
        "network": "ws", "security": "tls",
        "tlsSettings": {"allowInsecure": true, "serverName": "yt3.ggpht.com"},
        "wsSettings": {
          "headers": {"Host": "__DOMAIN__"},
          "path": "''' + VLESS_WS_PATH + r'''"
        }
      },
      "tag": "VLESS"
    },
    {
      "domainStrategy": "AsIs", "protocol": "http",
      "settings": {
        "servers": [{"address": "57.144.120.4", "port": 8080}],
        "headers": {
          "Host": "yt3.ggpht.com:443", "Proxy-Connection": "keep-alive",
          "User-Agent": "FBAV/0.0", "X-iorg-bsid": "@AM2_D3"
        }
      },
      "tag": "@AM2_D3"
    },
    {"protocol": "freedom",   "tag": "direct"},
    {"protocol": "blackhole", "tag": "block"}
  ],
  "policy": {"levels": {"8": {"connIdle": 300, "downlinkOnly": 1, "handshake": 4, "uplinkOnly": 1}}},
  "routing": {
    "domainStrategy": "AsIs",
    "rules": [
      {"outboundTag": "direct", "protocol": ["dns"], "type": "field"},
      {"inboundTag": ["tun-inbound", "socks-inbound"], "outboundTag": "VLESS", "type": "field"}
    ]
  }
}'''

DARKTUNNEL_BASE_URI = "darktunnel://eyJ0eXBlIjoiVkxFU1MiLCJuYW1lIjoi2YXYrNin2YbZiiDYp9iz2YrYpyDZiCDYp9ir2YrYsSAiLCJ2bGVzc1R1bm5lbENvbmZpZyI6eyJ2MnJheUNvbmZpZyI6eyJob3N0IjoiYWx0MTMueXQzLmdncGh0LmNvbSIsInBvcnQiOjQ0MywidXVpZCI6ImFhYWExMTExLWJiYmItNGNjYy04ZGRkLWVlZWVmZmZmMDAwMCIsInNlcnZlck5hbWVJbmRpY2F0aW9uIjoiYWx0MTMueXQzLmdncGh0LmNvbSIsIndzUGF0aCI6Ii9UZWxlZ3JhbS9AQU0yX0QzL0BBSE1BRDMyMTQiLCJ3c0hlYWRlckhvc3QiOiJhaG1lZC12aXAxLTQxNDAwODYxMjEyMy5ldXJvcGUtd2VzdDEucnVuLmFwcCJ9LCJpbmplY3RDb25maWciOnsiZW5hYmxlZCI6dHJ1ZSwibW9kZSI6IlBST1hZIiwicHJveHlIb3N0IjoiMTU3LjI0MC45LjM5IiwicGF5bG9hZCI6IkNPTk5FQ1QgW2hvc3RdOltwb3J0XSBIVFRQLzEuMVtjcmxmXXgtY29ubmVjdGVkLXRvOiAzNC4xNDMuNzIuMltjcmxmXXByb3h5LWNvbm5lY3Rpb246IGtlZXAtYWxpdmVbY3JsZl1jb25uZWN0aW9uOiBrZWVwLWFsaXZlW2NybGZddXNlci1hZ2VudDogRkJBVi8wLjAgW2NybGZdeC1pb3JnLWJzaWQ6IEBBTTJfRDNbY3JsZl1bY3JsZl0ifX19"

# ═══════════════════════════════════════════════════════════════════════════
# DATABASE  (✅ مصحح: معاملات متزامنة داخل قفل async)
# ═══════════════════════════════════════════════════════════════════════════
class Database:
    def __init__(self, path: str):
        self.path  = path
        self._lock = asyncio.Lock()
        self._init()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        return c

    @contextmanager
    def _tx(self):
        """معاملة متزامنة — يجب استدعاؤها داخل async lock."""
        conn = self._conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            try: conn.rollback()
            except Exception: pass
            raise
        finally:
            conn.close()

    def _init(self):
        with self._tx() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT, first_name TEXT,
                    joined_at TEXT, is_blocked INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER, chat_id INTEGER, sso_url TEXT,
                    status TEXT DEFAULT 'pending',
                    project_id TEXT, deploy_url TEXT, error TEXT,
                    created_at TEXT, started_at TEXT, finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
                CREATE INDEX IF NOT EXISTS idx_tasks_user   ON tasks(user_id);
            """)

    # ────────── عمليات async ──────────
    async def add_user(self, uid, uname, fname):
        async with self._lock:
            with self._tx() as c:
                c.execute("""INSERT INTO users (user_id,username,first_name,joined_at)
                             VALUES (?,?,?,?)
                             ON CONFLICT(user_id) DO UPDATE SET
                               username=excluded.username, first_name=excluded.first_name""",
                          (uid, uname, fname, datetime.utcnow().isoformat()))

    async def is_blocked(self, uid) -> bool:
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT is_blocked FROM users WHERE user_id=?", (uid,)).fetchone()
                return bool(r and r["is_blocked"])

    async def set_blocked(self, uid, blocked):
        async with self._lock:
            with self._tx() as c:
                c.execute("UPDATE users SET is_blocked=? WHERE user_id=?",
                          (1 if blocked else 0, uid))

    async def create_task(self, uid, chat_id, url) -> int:
        async with self._lock:
            with self._tx() as c:
                cur = c.execute(
                    """INSERT INTO tasks (user_id,chat_id,sso_url,status,created_at)
                       VALUES (?,?,?, 'pending', ?)""",
                    (uid, chat_id, url, datetime.utcnow().isoformat()))
                return cur.lastrowid

    async def has_active_task(self, uid) -> bool:
        async with self._lock:
            with self._tx() as c:
                r = c.execute(
                    """SELECT 1 FROM tasks WHERE user_id=?
                       AND status IN ('pending','processing') LIMIT 1""",
                    (uid,)).fetchone()
                return r is not None

    async def next_pending_task(self) -> Optional[Dict[str, Any]]:
        async with self._lock:
            with self._tx() as c:
                r = c.execute(
                    "SELECT * FROM tasks WHERE status='pending' ORDER BY id ASC LIMIT 1"
                ).fetchone()
                if not r:
                    return None
                c.execute("UPDATE tasks SET status='processing', started_at=? WHERE id=?",
                          (datetime.utcnow().isoformat(), r["id"]))
                return dict(r)

    async def update_task(self, tid, **fields):
        if not fields:
            return
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [tid]
        async with self._lock:
            with self._tx() as c:
                c.execute(f"UPDATE tasks SET {sets} WHERE id=?", vals)

    async def stats(self) -> Dict[str, int]:
        async with self._lock:
            with self._tx() as c:
                return {
                    "users":   c.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                    "tasks":   c.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
                    "ok":      c.execute("SELECT COUNT(*) FROM tasks WHERE status='done'").fetchone()[0],
                    "failed":  c.execute("SELECT COUNT(*) FROM tasks WHERE status='failed'").fetchone()[0],
                    "pending": c.execute(
                        "SELECT COUNT(*) FROM tasks WHERE status IN ('pending','processing')"
                    ).fetchone()[0],
                }

    async def all_user_ids(self) -> List[int]:
        async with self._lock:
            with self._tx() as c:
                return [r[0] for r in c.execute(
                    "SELECT user_id FROM users WHERE is_blocked=0").fetchall()]

    async def recover_stuck_tasks(self) -> int:
        """استرجاع المهام العالقة في 'processing' بعد إعادة تشغيل الخدمة."""
        async with self._lock:
            with self._tx() as c:
                cur = c.execute(
                    "UPDATE tasks SET status='pending', started_at=NULL "
                    "WHERE status='processing'")
                return cur.rowcount


# ═══════════════════════════════════════════════════════════════════════════
# HEALTH SERVER (Railway)
# ═══════════════════════════════════════════════════════════════════════════
class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok","service":"cloudrun-bot"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass


def start_health_server():
    try:
        srv = HTTPServer(("0.0.0.0", Config.PORT), _HealthHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        logger.info(f"Health server on :{Config.PORT}")
    except Exception as e:
        logger.warning(f"Health server failed: {e}")


# ═══════════════════════════════════════════════════════════════════════════
# UTILITIES
# ═══════════════════════════════════════════════════════════════════════════
def extract_project_id(url: str) -> Optional[str]:
    m = re.search(r"(qwiklabs-gcp-[\w-]+)", url or "")
    return m.group(1) if m else None


def extract_domain_from_service_url(s: str) -> str:
    s = (s or "").strip()
    if s.startswith(("http://", "https://")):
        return urlparse(s).netloc.strip()
    return s.replace("http://", "").replace("https://", "").split("/")[0].strip()


def sanitize_filename(s: str) -> str:
    return re.sub(r"[^a-z0-9.\-]+", "_", s.lower()).strip("_") or "config"


def _b64_pad(s: str) -> str:
    return s + "=" * ((4 - len(s) % 4) % 4) if s else s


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
            if "wsHeaderHost" in cur:
                cur["wsHeaderHost"] = new_host
            stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
        elif isinstance(cur, list):
            stack.extend(v for v in cur if isinstance(v, (dict, list)))
    return darktunnel_encode(data)


def build_vless(domain: str) -> str:
    return VLESS_TEMPLATE.format(domain=domain)


def build_json(domain: str) -> str:
    return JSON_TEMPLATE.replace("__DOMAIN__", domain)


# ═══════════════════════════════════════════════════════════════════════════
# STEALTH BROWSER
# ═══════════════════════════════════════════════════════════════════════════
STEALTH_JS = r"""
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'plugins',   { get: () => [1,2,3,4,5] });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US','en'] });
window.chrome = window.chrome || {};
window.chrome.runtime = window.chrome.runtime || {};
const _query = window.navigator.permissions.query;
window.navigator.permissions.query = (p) => (
  p.name === 'notifications'
    ? Promise.resolve({ state: Notification.permission })
    : _query(p)
);
const _getParam = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function (p) {
  if (p === 37445) return 'Intel Inc.';
  if (p === 37446) return 'Intel Iris OpenGL Engine';
  return _getParam.apply(this, [p]);
};
"""


class BrowserManager:
    _pw      = None
    _browser = None
    _lock: Optional[asyncio.Lock] = None  # lazy init لتجنب مشاكل loop binding

    @classmethod
    def _get_lock(cls):
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        return cls._lock

    @classmethod
    async def _get(cls):
        async with cls._get_lock():
            if cls._browser is None or not cls._browser.is_connected():
                if cls._browser:
                    try: await cls._browser.close()
                    except Exception: pass
                if cls._pw:
                    try: await cls._pw.stop()
                    except Exception: pass
                cls._pw = await async_playwright().start()
                cls._browser = await cls._pw.chromium.launch(
                    headless=Config.HEADLESS,
                    args=[
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-blink-features=AutomationControlled",
                        "--disable-features=IsolateOrigins,site-per-process",
                        "--disable-gpu",
                        "--window-size=1366,768",
                        "--single-process" if os.getenv("RAILWAY_ENVIRONMENT") else "--no-zygote",
                    ],
                )
                logger.info("Browser launched (stealth)")
            return cls._browser

    @classmethod
    async def new_context(cls):
        browser = await cls._get()
        ctx = await browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/125.0.0.0 Safari/537.36"),
            locale="en-US",
            timezone_id="America/New_York",
        )
        await ctx.add_init_script(STEALTH_JS)
        return ctx

    @classmethod
    async def close(cls):
        if cls._browser:
            try: await cls._browser.close()
            except Exception: pass
        if cls._pw:
            try: await cls._pw.stop()
            except Exception: pass
        cls._browser = None
        cls._pw = None


# ═══════════════════════════════════════════════════════════════════════════
# TELEGRAM CLIENT & DB
# ═══════════════════════════════════════════════════════════════════════════
Config.ensure_dirs()

client = TelegramClient(Config.SESSION_NAME, Config.API_ID, Config.API_HASH)
db: Optional[Database] = None  # يُنشأ في main()


# ═══════════════════════════════════════════════════════════════════════════
# FLOW CONTEXT
# ═══════════════════════════════════════════════════════════════════════════
class FlowContext:
    def __init__(self, page, chat_id: int, project_id: str, task_id: int, authuser: str = "0"):
        self.page       = page
        self.chat_id    = chat_id
        self.project_id = project_id
        self.task_id    = task_id
        self.authuser   = authuser


async def handle_error(flow: FlowContext, step_name: str, error_msg):
    logger.error(f"[{step_name}] {error_msg}")
    shot_path = None
    try:
        fname = f"err_{flow.task_id}_{int(time.time())}_{sanitize_filename(step_name)}.png"
        shot_path = os.path.join(Config.SCREENSHOT_DIR, fname)
        await flow.page.screenshot(path=shot_path, full_page=True)
        safe = str(error_msg)[:900]
        await client.send_file(
            flow.chat_id, shot_path,
            caption=f"❌ خطأ في مرحلة: **{step_name}**\n\n`{safe}`")
    except Exception as e:
        logger.error(f"Failed to send screenshot: {e}")
        try:
            await client.send_message(flow.chat_id, f"❌ خطأ: {str(error_msg)[:900]}")
        except Exception:
            pass
    finally:
        if shot_path and os.path.exists(shot_path):
            try: os.remove(shot_path)
            except Exception: pass


# ═══════════════════════════════════════════════════════════════════════════
# SSO STEPS
# ═══════════════════════════════════════════════════════════════════════════
async def step1_welcome_screen(flow: FlowContext):
    page = flow.page
    await page.wait_for_load_state("networkidle", timeout=60000)
    await page.wait_for_timeout(2000)
    await page.keyboard.press("Enter")
    try:
        btn = page.locator("text='I understand'")
        if await btn.is_visible(timeout=3000):
            await btn.click()
    except Exception:
        pass
    await page.wait_for_load_state("networkidle", timeout=60000)


async def step2_tos_and_country(flow: FlowContext):
    page = flow.page
    try:
        agree = page.get_by_role("button", name="Agree and continue")
        await agree.wait_for(state="visible", timeout=10000)
        boxes = page.get_by_role("checkbox")
        await boxes.nth(0).click()
        await asyncio.sleep(1)
        await boxes.nth(1).click()
        await agree.click()
        await page.wait_for_load_state("domcontentloaded", timeout=60000)
    except Exception:
        logger.info("TOS page not shown — skipping.")


async def step3_enable_api(flow: FlowContext):
    page = flow.page
    url = (f"https://console.cloud.google.com/apis/library/run.googleapis.com"
           f"?project={flow.project_id}&authuser={flow.authuser}")
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)

    enable  = page.get_by_role("button", name="Enable")
    manage  = page.get_by_role("button", name="Manage")
    disable = page.get_by_text("Disable API")

    try:
        await expect(enable.or_(manage)).to_be_visible(timeout=20000)
        if await enable.is_visible():
            await enable.click()
            await expect(manage.or_(disable)).to_be_visible(timeout=90000)
    except Exception as e:
        raise Exception(f"فشل تفعيل Cloud Run API: {e}")


async def step4_create_cloud_run(flow: FlowContext):
    page = flow.page
    url = (f"https://console.cloud.google.com/run/create"
           f"?project={flow.project_id}&authuser={flow.authuser}")
    await page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(5000)

    try:
        label = page.get_by_text("Container Image URL").first
        await label.click()
        await page.wait_for_timeout(500)
        await page.keyboard.type(Config.CLOUD_RUN_IMAGE, delay=40)
    except Exception as e:
        raise Exception(f"فشل إدخال رابط الحاوية: {e}")

    await page.wait_for_timeout(3000)
    try:
        await page.get_by_role("radio", name="Allow public access").click()
        await page.get_by_role("radio", name="Instance-based").click()
        try:
            await page.get_by_role("button", name="Hide").click(timeout=2000)
        except Exception:
            pass
        await page.keyboard.press("End")
        await page.wait_for_timeout(1000)
        await page.get_by_role("button", name="Create").click(force=True)
    except Exception as e:
        raise Exception(f"فشل إعداد/إنشاء الخدمة: {e}")


async def step5_get_deployed_url(flow: FlowContext) -> str:
    page = flow.page
    loc = page.locator('a[href*="run.app"]')
    await loc.wait_for(state="visible", timeout=180000)
    href = await loc.get_attribute("href")
    if not href:
        raise Exception("لم أستطع قراءة رابط الخدمة المنشورة.")
    return href


async def retry_step(flow: FlowContext, name: str, fn):
    last = None
    for i in range(Config.MAX_RETRIES):
        try:
            return await fn(flow)
        except Exception as e:
            last = e
            logger.warning(f"[retry {i+1}/{Config.MAX_RETRIES}] {name}: {e}")
            await asyncio.sleep(2 * (i + 1))
    raise last


# ═══════════════════════════════════════════════════════════════════════════
# OUTPUT
# ═══════════════════════════════════════════════════════════════════════════
async def send_outputs(chat_id: int, domain: str):
    try:
        await client.send_message(chat_id, f"🔗 **VLESS:**\n`{build_vless(domain)}`")
    except Exception as e:
        logger.warning(f"VLESS send failed: {e}")

    try:
        payload = build_json(domain)
        bio = io.BytesIO(payload.encode("utf-8"))
        fname = f"v2ray-{sanitize_filename(domain)}.json"
        bio.name = fname
        await client.send_file(chat_id, bio, force_document=True,
                               attributes=[DocumentAttributeFilename(fname)],
                               caption=f"📄 JSON — `{domain}`")
    except Exception as e:
        logger.warning(f"JSON send failed: {e}")

    try:
        uri = build_darktunnel_uri_with_host(domain)
        bio = io.BytesIO(uri.encode("utf-8"))
        fname = f"زين و اسيا مجاني - {sanitize_filename(domain)}.dark"
        bio.name = fname
        await client.send_file(chat_id, bio, force_document=True,
                               attributes=[DocumentAttributeFilename(fname)],
                               caption=f"🌑 DarkTunnel — `{domain}`")
    except Exception as e:
        logger.warning(f"DarkTunnel send failed: {e}")


# ═══════════════════════════════════════════════════════════════════════════
# TASK PROCESSOR
# ═══════════════════════════════════════════════════════════════════════════
async def process_task(task: Dict[str, Any]):
    tid     = task["id"]
    chat_id = task["chat_id"]
    sso_url = task["sso_url"]
    project = extract_project_id(sso_url)

    if not project:
        await client.send_message(chat_id, "❌ الرابط لا يحتوي على Project ID صالح.")
        await db.update_task(tid, status="failed", error="no_project_id",
                             finished_at=datetime.utcnow().isoformat())
        return

    await db.update_task(tid, project_id=project)
    await client.send_message(chat_id,
        f"⚙️ بدء المعالجة…\n📦 `{project}`\n🆔 #{tid}")

    ctx = None
    flow = None
    try:
        ctx  = await BrowserManager.new_context()
        page = await ctx.new_page()
        flow = FlowContext(page, chat_id, project, tid)

        await retry_step(flow, "welcome",    step1_welcome_screen)
        await retry_step(flow, "tos",        step2_tos_and_country)
        await retry_step(flow, "enable_api", step3_enable_api)
        await retry_step(flow, "create_run", step4_create_cloud_run)
        deploy_url = await retry_step(flow, "get_url", step5_get_deployed_url)

        domain = extract_domain_from_service_url(deploy_url)
        logger.info(f"Task #{tid} → deployed: {domain}")

        await send_outputs(chat_id, domain)
        await client.send_message(chat_id,
            f"✅ **تم النشر**\n🌐 `{domain}`\n🆔 #{tid}")
        await db.update_task(tid, status="done", deploy_url=deploy_url,
                             finished_at=datetime.utcnow().isoformat())
    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        if flow:
            await handle_error(flow, "process", e)
        await db.update_task(tid, status="failed", error=str(e)[:1000],
                             finished_at=datetime.utcnow().isoformat())
    finally:
        if ctx:
            try: await ctx.close()
            except Exception: pass


# ═══════════════════════════════════════════════════════════════════════════
# WORKER
# ═══════════════════════════════════════════════════════════════════════════
async def worker(name: int):
    logger.info(f"Worker-{name} started")
    while True:
        try:
            task = await db.next_pending_task()
            if not task:
                await asyncio.sleep(3)
                continue
            logger.info(f"Worker-{name} → task #{task['id']}")
            try:
                await process_task(task)
            except Exception as e:
                logger.exception(f"Worker-{name} task crashed")
                try:
                    await db.update_task(task["id"], status="failed",
                                         error=str(e)[:1000],
                                         finished_at=datetime.utcnow().isoformat())
                except Exception:
                    pass
        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Worker loop error")
            await asyncio.sleep(5)


# ═══════════════════════════════════════════════════════════════════════════
# HANDLERS
# ═══════════════════════════════════════════════════════════════════════════
WELCOME_TEXT = (
    "👋 أهلاً {name}!\n\n"
    "🤖 **Cloud Run PRO**\n"
    "أرسل رابط SSO من Qwiklabs وسأتولى الباقي.\n\n"
    "🔗 الصيغة:\n`https://www.cloudskillsboost.google/...qwiklabs-gcp-xxxx...`"
)

HELP_TEXT = (
    "📖 **الأوامر**\n"
    "/start  — بدء\n/help   — مساعدة\n"
    "/stats  — إحصائيات (مشرف)\n"
    "/broadcast <نص> (مشرف)\n"
    "/block <id> | /unblock <id> (مشرف)\n"
)


@client.on(events.NewMessage(pattern=r"^/start$"))
async def cmd_start(event):
    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))
    btns = [[Button.url("📢 القناة", "https://t.me/AM2_D3")]]
    if u.id in Config.ADMIN_IDS:
        btns.append([Button.inline("📊 إحصائيات", b"stats")])
    await event.respond(WELCOME_TEXT.format(name=u.first_name or "صديقي"), buttons=btns)


@client.on(events.NewMessage(pattern=r"^/help$"))
async def cmd_help(event):
    await event.respond(HELP_TEXT)


@client.on(events.NewMessage(pattern=r"^/stats$"))
async def cmd_stats(event):
    if event.sender_id not in Config.ADMIN_IDS:
        return await event.respond("⛔ غير مصرح.")
    s = await db.stats()
    await event.respond(
        f"📊 **الإحصائيات**\n\n"
        f"👥 المستخدمون: {s['users']}\n"
        f"📋 المهام: {s['tasks']}\n"
        f"✅ ناجحة: {s['ok']}\n"
        f"❌ فاشلة: {s['failed']}\n"
        f"⏳ معلقة: {s['pending']}")


@client.on(events.NewMessage(pattern=r"^/broadcast(?:\s+(.+))?$"))
async def cmd_broadcast(event):
    if event.sender_id not in Config.ADMIN_IDS:
        return
    m = event.pattern_match.group(1)
    if not m:
        return await event.respond("الاستخدام: `/broadcast نص الرسالة`")
    ids = await db.all_user_ids()
    ok = fail = 0
    for uid in ids:
        try:
            await client.send_message(uid, m); ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.15)
    await event.respond(f"📢 ✅ {ok} | ❌ {fail}")


@client.on(events.NewMessage(pattern=r"^/block\s+(\d+)$"))
async def cmd_block(event):
    if event.sender_id not in Config.ADMIN_IDS:
        return
    await db.set_blocked(int(event.pattern_match.group(1)), True)
    await event.respond(f"🚫 محظور: `{event.pattern_match.group(1)}`")


@client.on(events.NewMessage(pattern=r"^/unblock\s+(\d+)$"))
async def cmd_unblock(event):
    if event.sender_id not in Config.ADMIN_IDS:
        return
    await db.set_blocked(int(event.pattern_match.group(1)), False)
    await event.respond(f"✅ رُفع الحظر: `{event.pattern_match.group(1)}`")


@client.on(events.CallbackQuery(data=b"stats"))
async def cb_stats(event):
    if event.sender_id not in Config.ADMIN_IDS:
        return await event.answer("غير مصرح", alert=True)
    s = await db.stats()
    await event.edit(f"📊 المستخدمون: {s['users']}\n"
                     f"📋 المهام: {s['tasks']}\n"
                     f"✅ {s['ok']} | ❌ {s['failed']} | ⏳ {s['pending']}")


@client.on(events.NewMessage(
    func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith("/")))
async def on_sso_message(event):
    text = event.raw_text.strip()
    sso = None
    for token in text.split():
        if extract_project_id(token):
            sso = token
            break
    if not sso:
        return

    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))

    if await db.is_blocked(u.id):
        return await event.reply("🚫 أنت محظور.")

    if await db.has_active_task(u.id):
        return await event.reply("⏳ لديك مهمة قيد المعالجة. انتظر.")

    tid = await db.create_task(u.id, event.chat_id, sso)
    project = extract_project_id(sso)
    await event.reply(
        f"✅ **تم الاستلام!**\n📦 `{project}`\n🆔 #{tid}\n⏳ قريباً…")


# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
async def main():
    global db

    # تحقق مبكر
    if not Config.API_ID or Config.API_ID == 0:
        logger.error("❌ API_ID غير مضبوط. أضف API_ID في متغيرات البيئة.")
        sys.exit(1)
    if not Config.ADMIN_IDS:
        logger.warning("⚠️ ADMIN_IDS فارغ — أوامر المشرف معطلة. أضف ID حسابك.")

    Config.ensure_dirs()
    db = Database(Config.DB_PATH)

    # استرجاع المهام العالقة
    try:
        n = await db.recover_stuck_tasks()
        if n:
            logger.info(f"♻️ استُرجع {n} مهمة عالقة إلى الطابور")
    except Exception as e:
        logger.warning(f"recover_stuck_tasks failed: {e}")

    start_health_server()

    # بدء Telegram
    await client.start(bot_token=Config.BOT_TOKEN)
    me = await client.get_me()
    logger.info(f"✅ Bot online: @{me.username}")

    for admin in Config.ADMIN_IDS:
        try:
            await client.send_message(admin, "🚀 Bot started successfully.")
        except Exception:
            pass

    # Workers
    workers = [asyncio.create_task(worker(i)) for i in range(Config.WORKER_COUNT)]
    logger.info(f"{Config.WORKER_COUNT} worker(s) running")

    # إيقاف نظيف على SIGTERM/SIGINT (Railway)
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, AttributeError):
            pass

    run_task = asyncio.create_task(client.run_until_disconnected())
    stop_task = asyncio.create_task(stop_event.wait())

    try:
        done, pending = await asyncio.wait(
            {run_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
            try: await p
            except (asyncio.CancelledError, Exception): pass
    finally:
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        await BrowserManager.close()
        try: await client.disconnect()
        except Exception: pass
        logger.info("🛑 Shutdown complete.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
    except Exception:
        traceback.print_exc()
        sys.exit(1)

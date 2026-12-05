#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run Auto-Deploy Bot — ULTIMATE PRO (Smart Login)
======================================================
- ✅ فحص ذكي لصفحة الدخول (يضغط Next ويطلب الباسورد قبل الحكم على الحساب).
- ✅ كشف دقيق لرسالة "Verify it's you" وزر إعادة المحاولة.
- ✅ إغلاق المتصفح وتدمير الجلسة بالكامل عند إعادة المحاولة.
- ✅ تطبيق كل تقنيات التخفي لمنع حظر الـ IP.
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
# CONFIG & LOGGER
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
# TEMPLATES & UTILS
# ═══════════════════════════════════════════════════════════════════════════
VLESS_UUID = "aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000"
VLESS_WS_PATH = "/Telegram/@AM2_D3/@AHMAD3214"
VLESS_TEMPLATE = f"vless://{VLESS_UUID}@google.com:443?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214&security=tls&encryption=none&host={{domain}}&type=ws&sni={{domain}}#%40AHMAD3214"
JSON_TEMPLATE = r'''{"dns":{"fallbackStrategy":"disabledIfAnyMatch","hosts":{},"servers":[{"address":"tcp://8.8.8.8","fakedns":[{"ipPool":"198.18.0.0/15","poolSize":65535}],"queryStrategy":"UseIPv4"}]},"inbounds":[{"listen":"0.0.0.0","port":"1080","protocol":"dokodemo-door","settings":{"network":"tcp,udp","followRedirect":true},"tag":"tun-inbound"},{"listen":"127.0.0.1","port":"10808","protocol":"socks","settings":{"auth":"noauth","udp":true},"tag":"socks-inbound"}],"log":{"loglevel":"warning"},"outbounds":[{"mux":{"enabled":false},"protocol":"vless","proxySettings":{"tag":"AhMed","transportLayer":true},"settings":{"vnext":[{"address":"yt3.ggpht.com","port":443,"users":[{"encryption":"none","flow":"","id":"''' + VLESS_UUID + r'''","level":8}]}]},"streamSettings":{"network":"ws","security":"tls","tlsSettings":{"allowInsecure":true,"serverName":"yt3.ggpht.com"},"wsSettings":{"headers":{"Host":"__DOMAIN__"},"path":"''' + VLESS_WS_PATH + r'''"}},"tag":"VLESS"},{"domainStrategy":"AsIs","protocol":"http","settings":{"servers":[{"address":"57.144.120.4","port":8080}],"headers":{"Host":"yt3.ggpht.com:443","Proxy-Connection":"keep-alive","User-Agent":"FBAV/0.0","X-iorg-bsid":"@AM2_D3"}},"tag":"@AM2_D3"},{"protocol":"freedom","tag":"direct"},{"protocol":"blackhole","tag":"block"}],"policy":{"levels":{"8":{"connIdle":300,"downlinkOnly":1,"handshake":4,"uplinkOnly":1}}},"routing":{"domainStrategy":"AsIs","rules":[{"outboundTag":"direct","protocol":["dns"],"type":"field"},{"inboundTag":["tun-inbound","socks-inbound"],"outboundTag":"VLESS","type":"field"}]}}'''
DARKTUNNEL_BASE_URI = "darktunnel://eyJ0eXBlIjoiVkxFU1MiLCJuYW1lIjoi2YXYrNin2YbZiiDYp9iz2YrYpyDZiCDYp9ir2YrYsSAiLCJ2bGVzc1R1bm5lbENvbmZpZyI6eyJ2MnJheUNvbmZpZyI6eyJob3N0IjoiYWx0MTMueXQzLmdncGh0LmNvbSIsInBvcnQiOjQ0MywidXVpZCI6ImFhYWExMTExLWJiYmItNGNjYy04ZGRkLWVlZWVmZmZmMDAwMCIsInNlcnZlck5hbWVJbmRpY2F0aW9uIjoiYWx0MTMueXQzLmdncGh0LmNvbSIsIndzUGF0aCI6Ii9UZWxlZ3JhbS9AQU0yX0QzL0BBSE1BRDMyMTQiLCJ3c0hlYWRlckhvc3QiOiJhaG1lZC12aXAxLTQxNDAwODYxMjEyMy5ldXJvcGUtd2VzdDEucnVuLmFwcCJ9LCJpbmplY3RDb25maWciOnsiZW5hYmxlZCI6dHJ1ZSwibW9kZSI6IlBST1hZIiwicHJveHlIb3N0IjoiMTU3LjI0MC45LjM5IiwicGF5bG9hZCI6IkNPTk5FQ1QgW2hvc3RdOltwb3J0XSBIVFRQLzEuMVtjcmxmXXgtY29ubmVjdGVkLXRvOiAzNC4xNDMuNzIuMltjcmxmXXByb3h5LWNvbm5lY3Rpb246IGtlZXAtYWxpdmVbY3JsZl1jb25uZWN0aW9uOiBrZWVwLWFsaXZlW2NybGZddXNlci1hZ2VudDogRkJBVi8wLjAgW2NybGZdeC1pb3JnLWJzaWQ6IEBBTTJfRDNbY3JsZl1bY3JsZl0ifX19"

class AccountError(Exception): pass
class GoogleVerifyError(Exception): pass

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
                CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, joined_at TEXT, is_blocked INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, chat_id INTEGER, message_id INTEGER, sso_url TEXT, status TEXT DEFAULT 'pending', project_id TEXT, deploy_url TEXT, error TEXT, created_at TEXT, started_at TEXT, finished_at TEXT);
            """)
            try: c.execute("ALTER TABLE tasks ADD COLUMN message_id INTEGER")
            except: pass

    async def add_user(self, uid, uname, fname):
        async with self._lock:
            with self._tx() as c: c.execute("INSERT INTO users (user_id,username,first_name,joined_at) VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET username=excluded.username", (uid, uname, fname, datetime.utcnow().isoformat()))

    async def is_blocked(self, uid):
        async with self._lock:
            with self._tx() as c: return bool(c.execute("SELECT is_blocked FROM users WHERE user_id=?", (uid,)).fetchone()[0])

    async def set_blocked(self, uid, blocked):
        async with self._lock:
            with self._tx() as c: c.execute("UPDATE users SET is_blocked=? WHERE user_id=?", (1 if blocked else 0, uid))

    async def create_task(self, uid, chat_id, msg_id, url):
        async with self._lock:
            with self._tx() as c:
                cur = c.execute("INSERT INTO tasks (user_id,chat_id,message_id,sso_url,status,created_at) VALUES (?,?,?,?, 'pending', ?)", (uid, chat_id, msg_id, url, datetime.utcnow().isoformat()))
                return cur.lastrowid

    async def has_active_task(self, uid):
        async with self._lock:
            with self._tx() as c: return c.execute("SELECT 1 FROM tasks WHERE user_id=? AND status IN ('pending','processing') LIMIT 1", (uid,)).fetchone() is not None

    async def next_pending_task(self):
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT * FROM tasks WHERE status='pending' ORDER BY id ASC LIMIT 1").fetchone()
                if not r: return None
                c.execute("UPDATE tasks SET status='processing', started_at=? WHERE id=?", (datetime.utcnow().isoformat(), r["id"]))
                return dict(r)

    async def update_task(self, tid, **fields):
        if not fields: return
        sets, vals = ", ".join(f"{k}=?" for k in fields), list(fields.values()) + [tid]
        async with self._lock:
            with self._tx() as c: c.execute(f"UPDATE tasks SET {sets} WHERE id=?", vals)

    async def recover_stuck_tasks(self):
        async with self._lock:
            with self._tx() as c: return c.execute("UPDATE tasks SET status='pending', started_at=NULL WHERE status='processing'").rowcount

# ═══════════════════════════════════════════════════════════════════════════
# HEALTH SERVER & ADVANCED STEALTH BROWSER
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

STEALTH_JS = r"""
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
window.chrome = { runtime: {} };
const originalQuery = window.navigator.permissions.query;
window.navigator.permissions.query = (parameters) => (
    parameters.name === 'notifications' ?
        Promise.resolve({ state: Notification.permission }) :
        originalQuery(parameters)
);
const getParameter = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function(parameter) {
    if (parameter === 37445) return 'Intel Inc.';
    if (parameter === 37446) return 'Intel Iris OpenGL Engine';
    return getParameter(parameter);
};
"""

class BrowserManager:
    _pw, _browser, _lock = None, None, None
    @classmethod
    def _get_lock(cls):
        if cls._lock is None: cls._lock = asyncio.Lock()
        return cls._lock
        
    @classmethod
    async def _get(cls):
        async with cls._get_lock():
            if cls._browser is None or not cls._browser.is_connected():
                if cls._browser:
                    try: await cls._browser.close()
                    except: pass
                if cls._pw:
                    try: await cls._pw.stop()
                    except: pass
                cls._pw = await async_playwright().start()
                cls._browser = await cls._pw.chromium.launch(
                    headless=Config.HEADLESS, 
                    args=[
                        "--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", 
                        "--disable-gpu", "--disable-blink-features=AutomationControlled",
                        "--disable-infobars", "--window-position=0,0", "--ignore-certificate-errors", "--window-size=1920,1080"
                    ]
                )
            return cls._browser

    @classmethod
    async def new_context(cls):
        browser = await cls._get()
        ctx = await browser.new_context(
            viewport={"width": 1920, "height": 1080}, 
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="en-US", timezone_id="America/New_York", device_scale_factor=1, is_mobile=False, has_touch=False
        )
        await ctx.add_init_script(STEALTH_JS)
        return ctx

    @classmethod
    async def full_restart(cls):
        logger.info("🔄 إعادة تشغيل المتصفح (تفريغ الذاكرة)...")
        if cls._browser:
            try: await cls._browser.close()
            except Exception: pass
        if cls._pw:
            try: await cls._pw.stop()
            except Exception: pass
        cls._browser, cls._pw = None, None
        await asyncio.sleep(2)

Config.ensure_dirs()
client = TelegramClient(Config.SESSION_NAME, Config.API_ID, Config.API_HASH)
db: Optional[Database] = None

waiting_for_password: Dict[int, asyncio.Queue] = {}

# ═══════════════════════════════════════════════════════════════════════════
# FLOW CONTEXT
# ═══════════════════════════════════════════════════════════════════════════
class FlowContext:
    def __init__(self, page, chat_id: int, project_id: str, task_id: int, msg_id: int):
        self.page, self.chat_id, self.project_id = page, chat_id, project_id
        self.task_id, self.msg_id, self.authuser = task_id, msg_id, "0"
        self.last_update = 0

    async def update_status(self, text: str, take_screenshot: bool = True, buttons=None):
        if not self.msg_id: return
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

    async def ask_password(self) -> str:
        q = asyncio.Queue()
        waiting_for_password[self.chat_id] = q
        await client.send_message(self.chat_id, "🔐 **جوجل تطلب كلمة المرور لهذا الحساب.**\n\n⏳ يرجى إرسال كلمة المرور الآن (لديك دقيقتان):")
        try:
            return await asyncio.wait_for(q.get(), timeout=120)
        except asyncio.TimeoutError:
            raise Exception("انتهى وقت الانتظار (دقيقتان). يرجى إرسال رابط SSO جديد.")
        finally:
            waiting_for_password.pop(self.chat_id, None)

# ═══════════════════════════════════════════════════════════════════════════
# SSO STEPS
# ═══════════════════════════════════════════════════════════════════════════
async def step0_handle_login(flow: FlowContext):
    """يتحقق من صفحة الدخول بذكاء ولا يتوقف إلا إذا تأكد أن الحساب محذوف فعلاً"""
    page = flow.page
    if "accounts.google.com" not in page.url:
        return

    await flow.update_status("🔍 **جاري فحص صفحة الدخول...**")
    await page.wait_for_timeout(3000)

    # 1. هل الحساب محذوف فعلاً؟ (نبحث عن نص الخطأ الصريح)
    if await page.locator("text='Couldn't find your Google Account'").count() > 0 or \
       await page.locator("text='تعذر العثور على حسابك في Google'").count() > 0:
        raise AccountError("الحساب غير موجود أو تم حذفه من Qwiklabs.")

    # 2. هل جوجل تطلب التحقق (Verify it's you)؟
    content = (await page.content()).lower()
    if "verify it's you" in content or "2-step verification" in content:
        raise GoogleVerifyError("جوجل تطلب التحقق من الهوية.")

    # 3. إذا كانت صفحة الإيميل، نضغط على Next
    next_btn = page.locator("#identifierNext, button:has-text('Next'), button:has-text('التالي')")
    if await next_btn.count() > 0 and await next_btn.first.is_visible():
        await flow.update_status("👉 **جاري الضغط على (التالي)...**")
        await next_btn.first.click()
        await page.wait_for_timeout(5000)
        
    # 4. إذا ظهرت صفحة كلمة المرور، نطلبها من المستخدم
    pwd_input = page.locator("input[type='password']")
    if await pwd_input.count() > 0 and await pwd_input.first.is_visible():
        pwd = await flow.ask_password()
        await flow.update_status("🔐 **جاري إدخال كلمة المرور والتحقق...**")
        await pwd_input.first.fill(pwd)
        
        pwd_next_btn = page.locator("#passwordNext, button:has-text('Next'), button:has-text('التالي')")
        if await pwd_next_btn.count() > 0:
            await pwd_next_btn.first.click()
        else:
            await page.keyboard.press("Enter")
            
        await page.wait_for_timeout(8000)

        # التحقق من الأخطاء بعد إدخال الباسورد
        content = (await page.content()).lower()
        if "verify it's you" in content or "2-step verification" in content:
            raise GoogleVerifyError("جوجل تطلب التحقق من الهوية (Verify it's you).")
        if "wrong password" in content or "كلمة المرور غير صحيحة" in content:
            raise AccountError("كلمة المرور غير صحيحة.")

async def step1_welcome_screen(flow: FlowContext):
    await flow.update_status("⏳ **[1/9] جاري فتح الرابط والتحقق...**")
    await flow.page.wait_for_timeout(3000)
    
    await flow.update_status("👋 **[2/9] جاري تجاوز شاشة الترحيب...**")
    await flow.page.wait_for_timeout(10000)
    await flow.page.keyboard.press("Enter")
    try:
        btn = flow.page.locator("text='I understand'")
        if await btn.is_visible(timeout=3000): await btn.click()
    except: pass

async def step2_tos_and_country(flow: FlowContext):
    await flow.update_status("📜 **[3/9] جاري قبول الشروط والأحكام...**")
    await flow.page.wait_for_timeout(10000)
    try:
        agree = flow.page.get_by_role("button", name=re.compile("Agree and continue", re.I))
        await agree.wait_for(state="visible", timeout=10000)
        boxes = flow.page.get_by_role("checkbox")
        await boxes.nth(0).click()
        await asyncio.sleep(1)
        if await boxes.count() > 1: await boxes.nth(1).click()
        await agree.click()
        await flow.page.wait_for_load_state("networkidle", timeout=60000)
        await flow.page.wait_for_timeout(6000)
    except Exception: pass

async def step3_enable_api(flow: FlowContext):
    await flow.update_status(f"🔌 **[4/9] جاري فحص Cloud Run API...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={flow.project_id}"
    await flow.page.goto(url, wait_until="networkidle", timeout=90000)
    await flow.page.wait_for_timeout(10000)

    enable = flow.page.get_by_role("button", name=re.compile("Enable", re.I))
    manage = flow.page.get_by_role("button", name=re.compile("Manage", re.I))
    disable_txt = flow.page.get_by_text(re.compile("Disable API", re.I))

    try:
        await expect(enable.or_(manage)).to_be_visible(timeout=25000)
        if await enable.is_visible():
            await enable.click()
            await expect(manage.or_(disable_txt)).to_be_visible(timeout=120000)
        elif await manage.is_visible():
            await flow.update_status("⏩ **[4/9] الـ API مفعل مسبقاً، جاري التخطي...**")
    except Exception as e:
        raise Exception(f"فشل تفعيل API: {e}")

async def step4_create_cloud_run(flow: FlowContext):
    await flow.update_status(f"🚀 **[5/9] جاري إنشاء الخدمة...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/run/create?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await flow.page.wait_for_timeout(15000)

    try:
        label = flow.page.get_by_text("Container Image URL").first
        await label.click()
        await flow.page.wait_for_timeout(500)
        await flow.page.keyboard.type(Config.CLOUD_RUN_IMAGE, delay=40)
    except Exception as e:
        raise Exception(f"فشل إدخال رابط الحاوية: {e}")

    await flow.page.wait_for_timeout(6000)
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
    await flow.update_status(f"⏳ **[6/9] جاري انتظار النشر واستخراج الرابط...**\n📦 `{flow.project_id}`")
    loc = flow.page.locator('a[href*="run.app"]')
    await loc.wait_for(state="visible", timeout=180000)
    href = await loc.get_attribute("href")
    if not href: raise Exception("لم أستطع قراءة الرابط.")
    return href

async def retry_step(flow: FlowContext, name: str, fn):
    last = None
    for i in range(Config.MAX_RETRIES):
        try: return await fn(flow)
        except (AccountError, GoogleVerifyError) as ae: raise ae
        except Exception as e:
            last = e
            if i < Config.MAX_RETRIES - 1:
                await flow.update_status(f"⚠️ **خطأ مؤقت، إعادة محاولة ({i+1})...**\n`{str(e)[:100]}`")
                await asyncio.sleep(2)
    raise last

# ═══════════════════════════════════════════════════════════════════════════
# OUTPUT & TASK PROCESSOR
# ═══════════════════════════════════════════════════════════════════════════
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
    ctx, flow = None, None

    if not project:
        await client.edit_message(chat_id, msg_id, "❌ الرابط لا يحتوي على Project ID.")
        await db.update_task(tid, status="failed", error="no_project_id")
        return

    await db.update_task(tid, project_id=project)

    try:
        ctx = await BrowserManager.new_context()
        page = await ctx.new_page()
        flow = FlowContext(page, chat_id, project, tid, msg_id)

        await flow.update_status("⏳ **جاري تحضير المتصفح...**")
        await asyncio.sleep(5) 
        
        await page.goto(task["sso_url"], wait_until="networkidle", timeout=90000)
        await asyncio.sleep(3) 
        
        # الفحص الذكي لصفحة الدخول
        await step0_handle_login(flow)
        
        await retry_step(flow, "welcome", step1_welcome_screen)
        await retry_step(flow, "tos", step2_tos_and_country)
        await retry_step(flow, "enable_api", step3_enable_api)
        await retry_step(flow, "create_run", step4_create_cloud_run)
        deploy_url = await retry_step(flow, "get_url", step5_get_deployed_url)

        domain = extract_domain_from_service_url(deploy_url)
        
        await flow.update_status(f"✅ **[9/9] تم النشر بنجاح!**\n\n🌐 `{domain}`\n\n⏳ جاري إرسال الملفات...")
        await send_outputs(chat_id, domain)
        await db.update_task(tid, status="done", deploy_url=deploy_url, finished_at=datetime.utcnow().isoformat())
    
    except GoogleVerifyError as gve:
        logger.warning(f"Task #{tid} hit Google Verify wall.")
        btn = [[Button.inline("🔁 إعادة المحاولة (مسح الجلسة)", data=f"retry_{tid}".encode())]]
        if flow: await flow.update_status(f"🚫 **حماية جوجل (Verify it's you):**\n\n{str(gve)}", buttons=btn)
        await db.update_task(tid, status="failed", error="google_verify", finished_at=datetime.utcnow().isoformat())
    
    except AccountError as ae:
        logger.error(f"Account issue: {ae}")
        if flow: await flow.update_status(f"🚫 **فشل الدخول:**\n\n{str(ae)}")
        await db.update_task(tid, status="failed", error=str(ae), finished_at=datetime.utcnow().isoformat())
    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        if flow: await flow.update_status(f"❌ **فشل البوت:**\n\n`{str(e)[:400]}`")
        await db.update_task(tid, status="failed", error=str(e)[:1000], finished_at=datetime.utcnow().isoformat())
    finally:
        if ctx:
            try: await ctx.close()
            except: pass
        await BrowserManager.full_restart()

# ═══════════════════════════════════════════════════════════════════════════
# WORKER & HANDLERS
# ═══════════════════════════════════════════════════════════════════════════
async def worker():
    while True:
        try:
            task = await db.next_pending_task()
            if not task:
                await asyncio.sleep(3); continue
            await process_task(task)
        except asyncio.CancelledError: break
        except Exception: await asyncio.sleep(5)

@client.on(events.CallbackQuery(pattern=r"^retry_(\d+)$"))
async def on_retry_button(event):
    tid = int(event.pattern_match.group(1))
    await event.edit("🔄 **جاري مسح الجلسة وتدمير المتصفح...**")
    await BrowserManager.full_restart()
    await db.update_task(tid, status="pending", error=None, started_at=None)
    await event.edit("✅ **تم مسح الجلسة. جاري إعادة المحاولة من جديد...**")

@client.on(events.NewMessage(func=lambda e: e.is_private and e.chat_id in waiting_for_password))
async def on_password_received(event):
    if event.chat_id in waiting_for_password:
        await waiting_for_password[event.chat_id].put(event.raw_text.strip())
        await event.reply("✅ **تم استلام كلمة المرور. جاري المتابعة...**")
        return

@client.on(events.NewMessage(pattern=r"^/start$"))
async def cmd_start(event):
    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))
    await event.respond(f"👋 أهلاً {u.first_name or 'صديقي'}!\nأرسل رابط SSO من Qwiklabs.")

@client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith("/")))
async def on_sso_message(event):
    sso = None
    for token in event.raw_text.strip().split():
        if extract_project_id(token):
            sso = token; break
    if not sso: return

    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))

    if await db.is_blocked(u.id): return await event.reply("🚫 أنت محظور.")
    if await db.has_active_task(u.id): return await event.reply("⏳ لديك مهمة قيد المعالجة.")

    msg = await event.reply(f"✅ **تم استلام الرابط!**\n📦 `{extract_project_id(sso)}`\n⏳ جاري البدء...")
    await db.create_task(u.id, event.chat_id, msg.id, sso)

# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
async def main():
    global db
    Config.ensure_dirs()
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
        await BrowserManager.full_restart()
        try: await client.disconnect()
        except: pass

if __name__ == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
    except Exception: traceback.print_exc()

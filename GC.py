#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run Auto-Deploy Bot — FIXED & HARDENED
============================================
- انتظار ذكي لصفحة الترحيب (I understand / أفهم ذلك) مع التمرير للأسفل.
- فحص سريع لنافذة الشروط المنبثقة: يفعلها إن ظهرت، ويتخطاها فوراً إن لم تظهر.
- استخراج Project Number و Project ID من لوحة التحكم وإرسالهما إلى تليجرام.
- تخطي Cloud Run API فوراً إذا كان مفعلاً مسبقاً، أو تفعيله ثم المتابعة.
"""

import asyncio
import base64
import io
import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)
from telethon import Button, TelegramClient, events
from telethon.tl.types import DocumentAttributeFilename


# ═══════════════════════════════════════════════════════════════════════════
# CONFIG & LOGGER
# ═══════════════════════════════════════════════════════════════════════════
def _env(key: str, default: Optional[str] = None, required: bool = False) -> Optional[str]:
    v = os.getenv(key, default)
    if required and not v:
        raise RuntimeError(f"[CONFIG] متغير بيئة مفقود: {key}")
    return v


class Config:
    API_ID = int(_env("API_ID", "0") or 0)
    API_HASH = _env("API_HASH", required=True)
    BOT_TOKEN = _env("BOT_TOKEN", required=True)
    ADMIN_IDS: List[int] = [
        int(x) for x in (_env("ADMIN_IDS", "") or "").split(",") if x.strip().isdigit()
    ]

    PORT = int(_env("PORT", "8080") or "8080")
    DATA_DIR = Path(_env("DATA_DIR", "data") or "data").absolute()
    DB_PATH = str(DATA_DIR / "bot.db")
    SESSION_NAME = str(DATA_DIR / "session" / "bot")
    SCREENSHOT_DIR = str(Path(_env("SCREENSHOT_DIR", "screenshots") or "screenshots").absolute())
    LOG_DIR = str(Path("logs").absolute())

    HEADLESS = (_env("HEADLESS", "true") or "true").lower() in ("1", "true", "yes")
    MAX_RETRIES = max(1, int(_env("MAX_RETRIES", "2") or "2"))
    WORKER_COUNT = 1
    CLOUD_RUN_IMAGE = _env("CLOUD_RUN_IMAGE", "docker.io/ajndjd2/ahmed-vip1")

    @classmethod
    def ensure_dirs(cls) -> None:
        for p in [
            cls.DATA_DIR,
            Path(cls.SESSION_NAME).parent,
            Path(cls.SCREENSHOT_DIR),
            Path(cls.LOG_DIR),
        ]:
            p.mkdir(parents=True, exist_ok=True)


def setup_logger() -> logging.Logger:
    log = logging.getLogger("cloudrun-pro")
    if log.handlers:
        return log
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
    except Exception:
        pass
    return log


logger = setup_logger()

# ═══════════════════════════════════════════════════════════════════════════
# TEMPLATES & UTILS
# ═══════════════════════════════════════════════════════════════════════════
VLESS_UUID = "aaaa1111-bbbb-4ccc-8ddd-eeeeffff0000"
VLESS_WS_PATH = "/Telegram/@AM2_D3/@AHMAD3214"
VLESS_TEMPLATE = (
    f"vless://{VLESS_UUID}@google.com:443?path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214"
    f"&security=tls&encryption=none&host={{domain}}&type=ws&sni={{domain}}#%40AHMAD3214"
)
JSON_TEMPLATE = (
    r'{"dns":{"fallbackStrategy":"disabledIfAnyMatch","hosts":{},"servers":[{"address":"tcp://8.8.8.8","fakedns":[{"ipPool":"198.18.0.0/15","poolSize":65535}],"queryStrategy":"UseIPv4"}]},"inbounds":[{"listen":"0.0.0.0","port":"1080","protocol":"dokodemo-door","settings":{"network":"tcp,udp","followRedirect":true},"tag":"tun-inbound"},{"listen":"127.0.0.1","port":"10808","protocol":"socks","settings":{"auth":"noauth","udp":true},"tag":"socks-inbound"}],"log":{"loglevel":"warning"},"outbounds":[{"mux":{"enabled":false},"protocol":"vless","proxySettings":{"tag":"AhMed","transportLayer":true},"settings":{"vnext":[{"address":"yt3.ggpht.com","port":443,"users":[{"encryption":"none","flow":"","id":"'
    + VLESS_UUID
    + r'","level":8}]}]},"streamSettings":{"network":"ws","security":"tls","tlsSettings":{"allowInsecure":true,"serverName":"yt3.ggpht.com"},"wsSettings":{"headers":{"Host":"__DOMAIN__"},"path":"'
    + VLESS_WS_PATH
    + r'"}},"tag":"VLESS"},{"domainStrategy":"AsIs","protocol":"http","settings":{"servers":[{"address":"57.144.120.4","port":8080}],"headers":{"Host":"yt3.ggpht.com:443","Proxy-Connection":"keep-alive","User-Agent":"FBAV/0.0","X-iorg-bsid":"@AM2_D3"}},"tag":"@AM2_D3"},{"protocol":"freedom","tag":"direct"},{"protocol":"blackhole","tag":"block"}],"policy":{"levels":{"8":{"connIdle":300,"downlinkOnly":1,"handshake":4,"uplinkOnly":1}}},"routing":{"domainStrategy":"AsIs","rules":[{"outboundTag":"direct","protocol":["dns"],"type":"field"},{"inboundTag":["tun-inbound","socks-inbound"],"outboundTag":"VLESS","type":"field"}]}}'
)
DARKTUNNEL_BASE_URI = (
    "darktunnel://eyJ0eXBlIjoiVkxFU1MiLCJuYW1lIjoi2YXYrNin2YbZiiDYp9iz2YrYpyDZiCDYp9ir2YrYsSAiLCJ2bGVzc1R1bm5lbENvbmZpZyI6eyJ2MnJheUNvbmZpZyI6eyJob3N0IjoiYWx0MTMueXQzLmdncGh0LmNvbSIsInBvcnQiOjQ0MywidXVpZCI6ImFhYWExMTExLWJiYmItNGNjYy04ZGRkLWVlZWVmZmZmMDAwMCIsInNlcnZlck5hbWVJbmRpY2F0aW9uIjoiYWx0MTMueXQzLmdncGh0LmNvbSIsIndzUGF0aCI6Ii9UZWxlZ3JhbS9AQU0yX0QzL0BBSE1BRDMyMTQiLCJ3c0hlYWRlckhvc3QiOiJhaG1lZC12aXAxLTQxNDAwODYxMjEyMy5ldXJvcGUtd2VzdDEucnVuLmFwcCJ9LCJpbmplY3RDb25maWciOnsiZW5hYmxlZCI6dHJ1ZSwibW9kZSI6IlBST1hZIiwicHJveHlIb3N0IjoiMTU3LjI0MC45LjM5IiwicGF5bG9hZCI6IkNPTk5FQ1QgW2hvc3RdOltwb3J0XSBIVFRQLzEuMVtjcmxmXXgtY29ubmVjdGVkLXRvOiAzNC4xNDMuNzIuMltjcmxmXXByb3h5LWNvbm5lY3Rpb246IGtlZXAtYWxpdmVbY3JsZl1jb25uZWN0aW9uOiBrZWVwLWFsaXZlW2NybGZddXNlci1hZ2VudDogRkJBVi8wLjAgW2NybGZdeC1pb3JnLWJzaWQ6IEBBTTJfRDNbY3JsZl1bY3JsZl0ifX19"
)


class AccountError(Exception):
    pass


class GoogleVerifyError(Exception):
    pass


class TaskCancelledError(Exception):
    pass


class PageMismatchError(Exception):
    pass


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
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init(self):
        with self._tx() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    joined_at TEXT,
                    is_blocked INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    chat_id INTEGER,
                    message_id INTEGER,
                    sso_url TEXT,
                    status TEXT DEFAULT 'pending',
                    project_id TEXT,
                    deploy_url TEXT,
                    error TEXT,
                    created_at TEXT,
                    started_at TEXT,
                    finished_at TEXT
                );
                """
            )
            try:
                c.execute("ALTER TABLE tasks ADD COLUMN message_id INTEGER")
            except Exception:
                pass

    async def add_user(self, uid, uname, fname):
        async with self._lock:
            with self._tx() as c:
                c.execute(
                    """
                    INSERT INTO users (user_id, username, first_name, joined_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET username = excluded.username
                    """,
                    (uid, uname, fname, datetime.utcnow().isoformat()),
                )

    async def is_blocked(self, uid) -> bool:
        async with self._lock:
            with self._tx() as c:
                row = c.execute("SELECT is_blocked FROM users WHERE user_id=?", (uid,)).fetchone()
                return bool(row["is_blocked"]) if row else False

    async def create_task(self, uid, chat_id, msg_id, url):
        async with self._lock:
            with self._tx() as c:
                cur = c.execute(
                    """
                    INSERT INTO tasks (user_id, chat_id, message_id, sso_url, status, created_at)
                    VALUES (?, ?, ?, ?, 'pending', ?)
                    """,
                    (uid, chat_id, msg_id, url, datetime.utcnow().isoformat()),
                )
                return cur.lastrowid

    async def has_active_task(self, uid) -> bool:
        async with self._lock:
            with self._tx() as c:
                return (
                    c.execute(
                        "SELECT 1 FROM tasks WHERE user_id=? AND status IN ('pending','processing') LIMIT 1",
                        (uid,),
                    ).fetchone()
                    is not None
                )

    async def next_pending_task(self):
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT * FROM tasks WHERE status='pending' ORDER BY id ASC LIMIT 1").fetchone()
                if not r:
                    return None
                c.execute(
                    "UPDATE tasks SET status='processing', started_at=? WHERE id=?",
                    (datetime.utcnow().isoformat(), r["id"]),
                )
                return dict(r)

    async def update_task(self, tid, **fields):
        if not fields:
            return
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [tid]
        async with self._lock:
            with self._tx() as c:
                c.execute(f"UPDATE tasks SET {sets} WHERE id=?", vals)

    async def get_task_status(self, tid) -> str:
        async with self._lock:
            with self._tx() as c:
                r = c.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
                return r["status"] if r else "unknown"

    async def recover_stuck_tasks(self):
        async with self._lock:
            with self._tx() as c:
                return c.execute(
                    "UPDATE tasks SET status='pending', started_at=NULL WHERE status='processing'"
                ).rowcount


# ═══════════════════════════════════════════════════════════════════════════
# HEALTH SERVER
# ═══════════════════════════════════════════════════════════════════════════
class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, *a):
        pass


def start_health_server():
    try:
        srv = HTTPServer(("0.0.0.0", Config.PORT), _HealthHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    except Exception:
        pass


Config.ensure_dirs()
client = TelegramClient(Config.SESSION_NAME, Config.API_ID, Config.API_HASH)
db: Optional[Database] = None


# ═══════════════════════════════════════════════════════════════════════════
# FLOW CONTEXT
# ═══════════════════════════════════════════════════════════════════════════
class FlowContext:
    def __init__(self, page, chat_id: int, project_id: str, task_id: int, msg_id: int):
        self.page = page
        self.chat_id = chat_id
        self.project_id = project_id
        self.task_id = task_id
        self.msg_id = msg_id
        self.authuser = "0"
        self.last_update = 0.0

    async def check_cancel(self):
        status = await db.get_task_status(self.task_id)
        if status == "cancelled":
            raise TaskCancelledError("تم إلغاء العملية بواسطة المستخدم.")

    async def update_status(self, text: str, take_screenshot: bool = True, buttons=None):
        await self.check_cancel()
        if not self.msg_id:
            return

        if buttons is None:
            buttons = [[Button.inline("❌ إلغاء العملية", data=f"cancel_{self.task_id}".encode())]]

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
                try:
                    await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
                except Exception:
                    pass
        else:
            try:
                await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
            except Exception:
                pass
        self.last_update = time.time()

    async def verify_page(self, expected_keywords: list, step_name: str):
        await self.check_cancel()
        url = self.page.url.lower()
        content = (await self.page.content()).lower()

        if "accounts.google.com" in url:
            if "couldn't find your google account" in content or "تعذر العثور على حسابك" in content:
                raise AccountError("الحساب غير موجود أو تم حذفه من Qwiklabs.")
            if "verify it's you" in content or "2-step verification" in content:
                raise GoogleVerifyError("جوجل تطلب التحقق من الهوية (Verify it's you).")
            if "welcome to your new account" not in content and "مرحباً بك في حسابك الجديد" not in content:
                raise AccountError("توقف البوت عند واجهة Google Sign in. الرابط منتهي أو الحساب به مشكلة.")

        if not any(k in url or k in content for k in expected_keywords):
            raise PageMismatchError(
                f"البوت ليس في صفحة ({step_name}) المتوقعة. قد يكون الرابط انتهت صلاحيته."
            )


# ═══════════════════════════════════════════════════════════════════════════
# SSO STEPS
# ═══════════════════════════════════════════════════════════════════════════
async def step1_welcome_screen(flow: FlowContext):
    await flow.update_status("⏳ **[1/9] جاري فتح الرابط وانتظار التحويل...**")
    try:
        await flow.page.wait_for_load_state("domcontentloaded", timeout=35000)
    except PlaywrightTimeoutError:
        pass

    for _ in range(15):
        await flow.check_cancel()
        cur_url = flow.page.url.lower()
        if "accounts.google.com" in cur_url or "console.cloud.google.com" in cur_url:
            break
        await asyncio.sleep(1)

    await flow.page.wait_for_timeout(1500)
    await flow.verify_page(
        [
            "cloudskillsboost",
            "skills.google",
            "qwiklabs",
            "console.cloud.google.com",
            "welcome to your new account",
            "مرحباً بك في حسابك الجديد",
        ],
        "الترحيب",
    )

    await flow.update_status("👋 **[2/9] جاري تجاوز شاشة الترحيب (I understand)...**")
    try:
        await flow.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(0.8)

        input_btn = flow.page.locator('input[value*="understand" i], input[value*="أفهم" i]').first
        if await input_btn.is_visible(timeout=5000):
            await input_btn.scroll_into_view_if_needed()
            await input_btn.click()
            return

        btn = (
            flow.page.locator('input[type="submit"], button, [role="button"]')
            .filter(
                has_text=re.compile(
                    r"i understand|أفهم ذلك|continue|متابعة|next|التالي|agree", re.I
                )
            )
            .first
        )
        if await btn.is_visible(timeout=5000):
            await btn.scroll_into_view_if_needed()
            await btn.click()
            return
    except Exception as e:
        logger.warning(f"ملاحظة في شاشة الترحيب: {e}")

    await flow.page.keyboard.press("Enter")


async def step2_tos_and_extract_info(flow: FlowContext):
    await flow.update_status("📜 **[3/9] جاري الدخول إلى Google Cloud وفحص النافذة المنبثقة...**")

    # انتظار الوصول إلى console.cloud.google.com بمرونة
    for _ in range(30):
        await flow.check_cancel()
        if "console.cloud.google.com" in flow.page.url.lower():
            break
        await asyncio.sleep(1)

    try:
        await flow.page.wait_for_load_state("domcontentloaded", timeout=20000)
    except PlaywrightTimeoutError:
        pass

    await flow.page.wait_for_timeout(1500)

    # 1. فحص سريع للنافذة المنبثقة (مهلة قصيرة: 8 ثوانٍ)؛ إن لم تظهر يتم تخطيها فوراً
    agree = flow.page.get_by_role(
        "button", name=re.compile(r"agree and continue|agree", re.I)
    ).first
    try:
        await agree.wait_for(state="visible", timeout=8000)
        boxes = flow.page.get_by_role("checkbox")
        count = await boxes.count()
        for i in range(count):
            cb = boxes.nth(i)
            if await cb.is_visible():
                try:
                    await cb.check(force=True)
                except Exception:
                    await cb.click(force=True)
                await asyncio.sleep(0.3)

        await asyncio.sleep(0.5)
        await agree.click(force=True)
        logger.info("✅ ظهرت نافذة الشروط وتم قبولها.")
        await flow.page.wait_for_timeout(1500)
    except PlaywrightTimeoutError:
        logger.info("⏭️ لم تظهر نافذة الشروط المنبثقة، تم التخطي فوراً.")
    except Exception as e:
        logger.warning(f"⏭️ تخطي نافذة الشروط بعد تنبيه: {e}")

    # 2. استخراج Project Number و Project ID وإرسالهما إلى تليجرام
    try:
        body_text = await flow.page.inner_text("body")
        num_match = re.search(r"Project number\s*[:\n\r\s]*(\d{6,})", body_text, re.I)
        proj_number = num_match.group(1).strip() if num_match else "غير متوفر"

        info_msg = (
            f"📊 **بيانات المشروع (Google Cloud):**\n\n"
            f"🆔 **Project ID:** `{flow.project_id}`\n"
            f"🔢 **Project Number:** `{proj_number}`"
        )
        await client.send_message(flow.chat_id, info_msg)
        logger.info(f"تم إرسال بيانات المشروع: ID={flow.project_id}, Number={proj_number}")
    except Exception as e:
        logger.warning(f"تعذر استخراج أو إرسال Project Number: {e}")


async def step3_enable_api(flow: FlowContext):
    await flow.update_status(f"🔌 **[4/9] جاري فحص وتفعيل Cloud Run API...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await flow.page.wait_for_timeout(2500)

    await flow.verify_page(["run.googleapis.com", "cloud console", "cloud run"], "تفعيل API")

    enable_btn = flow.page.get_by_role("button", name=re.compile(r"^\s*enable\s*$", re.I)).first
    manage_btn = flow.page.get_by_role("button", name=re.compile(r"^\s*manage\s*$", re.I)).first
    already_enabled_txt = flow.page.get_by_text(
        re.compile(r"api enabled|disable api", re.I)
    ).first

    # التحقق السريع أولاً هل الـ API مفعّل مسبقاً لتخطيه فوراً
    for _ in range(10):
        await flow.check_cancel()
        if await manage_btn.is_visible() or await already_enabled_txt.is_visible():
            await flow.update_status("⏩ **[4/9] Cloud Run API مفعّل مسبقاً، تم التخطي فوراً...**")
            return
        if await enable_btn.is_visible():
            break
        await asyncio.sleep(1)

    if await enable_btn.is_visible():
        await enable_btn.click()
        # انتظار قصير لمعرفة هل بدأ التفعيل أو تم بالفعل، دون تعليق طويل
        for _ in range(25):
            await flow.check_cancel()
            if await manage_btn.is_visible() or await already_enabled_txt.is_visible():
                break
            await asyncio.sleep(1)
    else:
        await flow.update_status("⏩ **[4/9] تم تخطي خطوة تفعيل الـ API والمتابعة...**")


async def step4_create_cloud_run(flow: FlowContext):
    await flow.update_status(f"🚀 **[5/9] جاري إنشاء خدمة Cloud Run...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/run/create?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=60000)
    await flow.page.wait_for_timeout(3000)

    await flow.verify_page(["cloud run", "container image", "service name"], "إنشاء الخدمة")

    try:
        img_input = flow.page.locator(
            'input[aria-label*="Container image" i], input[placeholder*="Container" i], input[type="text"]'
        ).first
        if await img_input.is_visible(timeout=15000):
            await img_input.click()
            await img_input.fill("")
            await img_input.fill(Config.CLOUD_RUN_IMAGE)
        else:
            label = flow.page.get_by_text(re.compile(r"container image url", re.I)).first
            await label.click()
            await flow.page.wait_for_timeout(500)
            await flow.page.keyboard.type(Config.CLOUD_RUN_IMAGE, delay=35)
    except Exception as e:
        raise Exception(f"فشل إدخال رابط الحاوية: {e}")

    await flow.page.wait_for_timeout(1500)
    try:
        allow_auth = flow.page.get_by_role(
            "radio", name=re.compile(r"allow unauthenticated|allow public access", re.I)
        ).first
        if await allow_auth.is_visible(timeout=5000):
            await allow_auth.click()

        instance_billing = flow.page.get_by_role(
            "radio", name=re.compile(r"instance-based", re.I)
        ).first
        if await instance_billing.is_visible(timeout=5000):
            await instance_billing.click()

        create_btn = flow.page.get_by_role("button", name=re.compile(r"^create$", re.I)).first
        await create_btn.scroll_into_view_if_needed()
        await create_btn.click()
    except Exception as e:
        raise Exception(f"فشل إعداد الخدمة أو الضغط على إنشاء: {e}")


async def step5_get_deployed_url(flow: FlowContext) -> str:
    await flow.update_status(
        f"⏳ **[6/9] جاري انتظار النشر واستخراج الرابط...**\n📦 `{flow.project_id}`"
    )
    loc = flow.page.locator('a[href*="run.app"]').first
    await loc.wait_for(state="visible", timeout=180000)
    href = await loc.get_attribute("href")
    if not href:
        raise Exception("لم أستطع قراءة الرابط.")
    return href


async def retry_step(flow: FlowContext, name: str, fn):
    last = None
    for i in range(Config.MAX_RETRIES):
        try:
            return await fn(flow)
        except (AccountError, GoogleVerifyError, TaskCancelledError, PageMismatchError):
            raise
        except Exception as e:
            last = e
            if i < Config.MAX_RETRIES - 1:
                await flow.update_status(
                    f"⚠️ **خطأ مؤقت في ({name})، إعادة محاولة ({i+1})...**\n`{str(e)[:120]}`"
                )
                await asyncio.sleep(2)
    raise last


# ═══════════════════════════════════════════════════════════════════════════
# OUTPUT & TASK PROCESSOR
# ═══════════════════════════════════════════════════════════════════════════
async def send_outputs(chat_id: int, domain: str):
    await client.send_message(
        chat_id, f"🔗 **VLESS:**\n`{VLESS_TEMPLATE.format(domain=domain)}`"
    )
    try:
        bio = io.BytesIO(JSON_TEMPLATE.replace("__DOMAIN__", domain).encode("utf-8"))
        bio.name = f"v2ray-{sanitize_filename(domain)}.json"
        await client.send_file(
            chat_id,
            bio,
            force_document=True,
            attributes=[DocumentAttributeFilename(bio.name)],
            caption="📄 JSON",
        )
    except Exception:
        pass
    try:
        bio = io.BytesIO(build_darktunnel_uri_with_host(domain).encode("utf-8"))
        bio.name = f"زين و اسيا مجاني - {sanitize_filename(domain)}.dark"
        await client.send_file(
            chat_id,
            bio,
            force_document=True,
            attributes=[DocumentAttributeFilename(bio.name)],
            caption="🌑 DarkTunnel",
        )
    except Exception:
        pass


async def process_task(task: Dict[str, Any]):
    tid, chat_id, msg_id = task["id"], task["chat_id"], task["message_id"]
    project = extract_project_id(task["sso_url"])
    temp_dir, context, flow = None, None, None

    if not project:
        await client.edit_message(chat_id, msg_id, "❌ الرابط لا يحتوي على Project ID.")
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
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-infobars",
                    "--window-size=1920,1080",
                ],
                viewport={"width": 1920, "height": 1080},
                locale="en-US",
            )

            page = context.pages[0] if context.pages else await context.new_page()
            flow = FlowContext(page, chat_id, project, tid, msg_id)

            await flow.update_status("⏳ **جاري تحضير المتصفح...**")
            await asyncio.sleep(1.5)

            await page.goto(task["sso_url"], wait_until="domcontentloaded", timeout=90000)
            await asyncio.sleep(1.5)

            await retry_step(flow, "welcome", step1_welcome_screen)
            await retry_step(flow, "tos_and_info", step2_tos_and_extract_info)
            await retry_step(flow, "enable_api", step3_enable_api)
            await retry_step(flow, "create_run", step4_create_cloud_run)
            deploy_url = await retry_step(flow, "get_url", step5_get_deployed_url)

            domain = extract_domain_from_service_url(deploy_url)

            await flow.update_status(
                f"✅ **[9/9] تم النشر بنجاح!**\n\n🌐 `{domain}`\n\n⏳ جاري إرسال الملفات...",
                buttons=[],
            )
            await send_outputs(chat_id, domain)
            await db.update_task(
                tid,
                status="done",
                deploy_url=deploy_url,
                finished_at=datetime.utcnow().isoformat(),
            )

    except TaskCancelledError:
        logger.info(f"Task #{tid} was cancelled.")
        if flow:
            await flow.update_status("🛑 **تم إلغاء العملية.**", take_screenshot=False, buttons=[])

    except PageMismatchError as pme:
        logger.warning(f"Task #{tid} page mismatch: {pme}")
        if flow:
            await flow.update_status(
                f"🚫 **الرابط انتهت صلاحيته أو غير صالح:**\n\n{str(pme)}", buttons=[]
            )
        await db.update_task(
            tid, status="failed", error="page_mismatch", finished_at=datetime.utcnow().isoformat()
        )

    except GoogleVerifyError as gve:
        logger.warning(f"Task #{tid} hit Google Verify wall.")
        btn = [[Button.inline("🔁 إعادة المحاولة (مسح الجلسة)", data=f"retry_{tid}".encode())]]
        if flow:
            await flow.update_status(
                f"🚫 **حماية جوجل (Verify it's you):**\n\n{str(gve)}", buttons=btn
            )
        await db.update_task(
            tid, status="failed", error="google_verify", finished_at=datetime.utcnow().isoformat()
        )

    except AccountError as ae:
        logger.error(f"Account issue: {ae}")
        if flow:
            await flow.update_status(f"🚫 **فشل الدخول:**\n\n{str(ae)}", buttons=[])
        await db.update_task(
            tid, status="failed", error=str(ae), finished_at=datetime.utcnow().isoformat()
        )

    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        if flow:
            await flow.update_status(f"❌ **فشل البوت:**\n\n`{str(e)[:400]}`", buttons=[])
        await db.update_task(
            tid, status="failed", error=str(e)[:1000], finished_at=datetime.utcnow().isoformat()
        )

    finally:
        if context:
            try:
                await context.close()
            except Exception:
                pass
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
            logger.info("🗑️ تم حذف مجلد الجلسة المؤقت لتفريغ الذاكرة.")


# ═══════════════════════════════════════════════════════════════════════════
# WORKER & HANDLERS
# ═══════════════════════════════════════════════════════════════════════════
async def worker():
    while True:
        try:
            task = await db.next_pending_task()
            if not task:
                await asyncio.sleep(3)
                continue
            await process_task(task)
        except asyncio.CancelledError:
            break
        except Exception:
            await asyncio.sleep(5)


@client.on(events.CallbackQuery(pattern=r"^cancel_(\d+)$"))
async def on_cancel_button(event):
    tid = int(event.pattern_match.group(1))
    await db.update_task(tid, status="cancelled")
    await event.edit(
        "🛑 **تم إرسال أمر الإلغاء. سيتم إغلاق المتصفح وتوقف العملية فوراً...**", buttons=None
    )


@client.on(events.CallbackQuery(pattern=r"^retry_(\d+)$"))
async def on_retry_button(event):
    tid = int(event.pattern_match.group(1))
    await event.edit("🔄 **جاري مسح الجلسة وتدمير المتصفح...**")
    await db.update_task(tid, status="pending", error=None, started_at=None)
    await event.edit("✅ **تم مسح الجلسة. جاري إعادة المحاولة من جديد...**")


@client.on(events.NewMessage(pattern=r"^/start$"))
async def cmd_start(event):
    u = await event.get_sender()
    await db.add_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))
    await event.respond(f"👋 أهلاً {u.first_name or 'صديقي'}!\nأرسل رابط SSO من Qwiklabs.")


@client.on(
    events.NewMessage(
        func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith("/")
    )
)
async def on_sso_message(event):
    sso = None
    for token in event.raw_text.strip().split():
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
        return await event.reply("⏳ لديك مهمة قيد المعالجة.")

    msg = await event.reply(
        f"✅ **تم استلام الرابط!**\n📦 `{extract_project_id(sso)}`\n⏳ جاري البدء..."
    )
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
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except Exception:
            pass

    run_task = asyncio.create_task(client.run_until_disconnected())
    stop_task = asyncio.create_task(stop_event.wait())

    try:
        await asyncio.wait({run_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        try:
            await client.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception:
        traceback.print_exc()

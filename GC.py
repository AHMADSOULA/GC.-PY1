#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run Auto-Deploy Bot — Fast + Fixed Container Image URL + Auto VLESS
==========================================================================
- إصلاح جذري لحقل Container Image URL بـ 4 استراتيجيات + fallback JS.
- زر "⚡ إنشاء VLESS تلقائي" للأدمن (إيميل + كلمة سر → SSO → نشر → VLESS).
- نشر تلقائي من روابط SSO كما كان.
- كل الميزات السابقة: حاويات، دعوات، VIP، حظر، فيديوهات، GitHub، bot_info.txt.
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
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional, Dict, Any, List
from urllib.parse import urlparse

import aiohttp
from telethon import TelegramClient, events, Button
from telethon.tl.types import DocumentAttributeFilename, InputDocument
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

    ADMIN_IDS: List[int] = (
        [int(x) for x in (_env("ADMIN_IDS", "") or "").split(",") if x.strip().isdigit()]
        or [7119011124]
    )

    PORT           = int(_env("PORT", "8080"))
    DATA_DIR       = Path(_env("DATA_DIR", "data")).absolute()
    DB_PATH        = str(DATA_DIR / "bot.db")
    INFO_FILE      = str(Path(_env("INFO_FILE", "bot_info.txt")).absolute())
    SESSION_NAME   = str(DATA_DIR / "session" / "bot")
    SCREENSHOT_DIR = str(Path(_env("SCREENSHOT_DIR", "screenshots")).absolute())
    LOG_DIR        = str(Path("logs").absolute())

    HEADLESS     = (_env("HEADLESS", "true") or "true").lower() in ("1", "true", "yes")
    DEFAULT_IMAGE = _env("CLOUD_RUN_IMAGE", "docker.io/ajndjd2/ahmed-vip1")

    GITHUB_CLIENT_ID = _env("GITHUB_CLIENT_ID", "")

    TRIAL_DAYS = int(_env("TRIAL_DAYS", "7"))
    SUPPORT_USERNAME = _env("SUPPORT_USERNAME", "@DDarkNetConfigs_1")

    LAB_URL = _env(
        "LAB_URL",
        "https://www.skills.google/focuses/49757"
        "?catalog_rank=%7B%22rank%22%3A4%2C%22num_filters%22%3A0%2C%22has_search%22%3Atrue%7D"
        "&parent=catalog&search_id=108339537"
    )
    LAB_DURATION = _env("LAB_DURATION", "1:30")
    LAB_COUNTRY = _env("LAB_COUNTRY", "🇺🇸 أمريكا")

    BOT_USERNAME = _env("BOT_USERNAME", "")
    REFERRAL_HOURS = int(_env("REFERRAL_HOURS", "5"))
    RUN_URL_TIMEOUT = int(_env("RUN_URL_TIMEOUT", "180"))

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
    "&sni=youtube.com"
    "&allowInsecure=0"
    "&type=ws"
    "&host={host}"
    "&path=%2FTelegram%2F%40AM2_D3%2F%40AHMAD3214"
    "&encryption=none"
    "#YOUTUBE_2H%F0%9F%87%BA%F0%9F%87%B8"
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
    if m: return m.group(1)
    m = re.search(r"project(?:%3D|=)([a-zA-Z0-9\-]+)", url or "")
    if m and m.group(1).startswith(("qwiklabs", "gcp-", "project-")):
        return m.group(1)
    return None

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
# BOT INFO TXT STORAGE
# ═══════════════════════════════════════════════════════════════════════════
class BotInfoStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = asyncio.Lock()
        self.users: Dict[str, Dict[str, Any]] = {}
        self.github: Dict[str, List[Dict[str, Any]]] = {}
        self.tasks: List[Dict[str, Any]] = []
        self.used_urls: List[Dict[str, Any]] = []
        self.referrals: List[Dict[str, Any]] = []
        self.buttons: Dict[str, Dict[str, str]] = {}
        self.containers: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _safe(self, v: Any) -> str:
        if v is None: return ""
        return str(v).replace("|", "¦").replace("\n", " ").replace("\r", " ")

    def _load(self):
        try:
            if not os.path.exists(self.path):
                return
            section = None
            with open(self.path, "r", encoding="utf-8") as f:
                for raw in f:
                    line = raw.rstrip("\n")
                    if line.startswith("=== ") and line.endswith(" ==="):
                        section = line.strip("= ").strip()
                        continue
                    if not line.strip() or section is None: continue
                    parts = [p.replace("¦", "|") for p in line.split("|")]
                    if section == "USERS":
                        while len(parts) < 7: parts.append("")
                        uid, uname, fname, joined, blocked, vip, trial = parts[:7]
                        self.users[uid] = {
                            "user_id": int(uid), "username": uname or None,
                            "first_name": fname or None, "joined_at": joined,
                            "is_blocked": blocked == "1", "vip_until": vip or None,
                            "trial_granted": trial == "1",
                        }
                    elif section == "GITHUB":
                        while len(parts) < 5: parts.append("")
                        uid, login, token, linked, active = parts[:5]
                        if not uid or not login: continue
                        accs = self.github.setdefault(uid, [])
                        existing = next((a for a in accs if a["login"].lower() == login.lower()), None)
                        if existing:
                            existing.update({"token": token, "linked_at": linked, "active": active == "1"})
                        else:
                            accs.append({"login": login, "token": token, "linked_at": linked, "active": active == "1"})
                    elif section == "TASKS":
                        while len(parts) < 13: parts.append("")
                        tid, user_id, chat_id, msg_id, sso_url, status, project_id, deploy_url, error, created, started, finished, image = parts[:13]
                        self.tasks.append({
                            "id": int(tid) if tid.isdigit() else None,
                            "user_id": int(user_id) if user_id.isdigit() else None,
                            "chat_id": int(chat_id) if chat_id.isdigit() else None,
                            "message_id": int(msg_id) if msg_id.isdigit() else None,
                            "sso_url": sso_url, "status": status,
                            "project_id": project_id, "deploy_url": deploy_url,
                            "error": error, "created_at": created,
                            "started_at": started, "finished_at": finished,
                            "image": image,
                        })
                    elif section == "USED_URLS":
                        while len(parts) < 4: parts.append("")
                        url, pid, used_at, dep = parts[:4]
                        self.used_urls.append({"sso_url": url, "project_id": pid, "used_at": used_at, "deploy_url": dep})
                    elif section == "REFERRALS":
                        while len(parts) < 3: parts.append("")
                        new_uid, inviter_uid, invited_at = parts[:3]
                        self.referrals.append({
                            "new_uid": int(new_uid) if new_uid.isdigit() else None,
                            "inviter_uid": int(inviter_uid) if inviter_uid.isdigit() else None,
                            "invited_at": invited_at,
                        })
                    elif section == "BUTTONS":
                        while len(parts) < 5: parts.append("")
                        key, doc_id, access_hash, title, desc = parts[:5]
                        if key:
                            self.buttons[key] = {
                                "doc_id": doc_id,
                                "access_hash": access_hash,
                                "title": title or key,
                                "description": desc or "",
                            }
                    elif section == "CONTAINERS":
                        while len(parts) < 4: parts.append("")
                        uid, cid, cname, image = parts[:4]
                        if not uid or not cid: continue
                        c = self.containers.setdefault(uid, {"default": None, "items": []})
                        if cid == "default":
                            c["default"] = {"cid": "default", "name": cname, "image": image}
                        else:
                            c["items"].append({"cid": cid, "name": cname, "image": image})
            logger.info(f"📥 استيراد: {len(self.users)} مستخدم، {sum(len(v) for v in self.github.values())} GitHub، {len(self.referrals)} إحالة، {len(self.buttons)} فيديو، {len(self.containers)} حاويات")
        except Exception as e:
            logger.warning(f"فشل تحميل {self.path}: {e}")

    def _save_sync(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("=== USERS ===\n")
                for u in self.users.values():
                    f.write("|".join([
                        self._safe(u.get("user_id")),
                        self._safe(u.get("username") or ""),
                        self._safe(u.get("first_name") or ""),
                        self._safe(u.get("joined_at") or ""),
                        "1" if u.get("is_blocked") else "0",
                        self._safe(u.get("vip_until") or ""),
                        "1" if u.get("trial_granted") else "0",
                    ]) + "\n")
                f.write("=== GITHUB ===\n")
                for uid, accs in self.github.items():
                    for a in accs:
                        f.write("|".join([
                            self._safe(uid), self._safe(a.get("login") or ""),
                            self._safe(a.get("token") or ""), self._safe(a.get("linked_at") or ""),
                            "1" if a.get("active") else "0",
                        ]) + "\n")
                f.write("=== TASKS ===\n")
                for t in self.tasks:
                    f.write("|".join([
                        self._safe(t.get("id")), self._safe(t.get("user_id")),
                        self._safe(t.get("chat_id")), self._safe(t.get("message_id")),
                        self._safe(t.get("sso_url")), self._safe(t.get("status")),
                        self._safe(t.get("project_id")), self._safe(t.get("deploy_url")),
                        self._safe(t.get("error")), self._safe(t.get("created_at")),
                        self._safe(t.get("started_at")), self._safe(t.get("finished_at")),
                        self._safe(t.get("image") or ""),
                    ]) + "\n")
                f.write("=== USED_URLS ===\n")
                for u in self.used_urls:
                    f.write("|".join([
                        self._safe(u.get("sso_url")), self._safe(u.get("project_id")),
                        self._safe(u.get("used_at")), self._safe(u.get("deploy_url")),
                    ]) + "\n")
                f.write("=== REFERRALS ===\n")
                for r in self.referrals:
                    f.write("|".join([
                        self._safe(r.get("new_uid")), self._safe(r.get("inviter_uid")),
                        self._safe(r.get("invited_at")),
                    ]) + "\n")
                f.write("=== BUTTONS ===\n")
                for k, meta in self.buttons.items():
                    f.write("|".join([
                        self._safe(k),
                        self._safe(meta.get("doc_id", "")),
                        self._safe(meta.get("access_hash", "")),
                        self._safe(meta.get("title", k)),
                        self._safe(meta.get("description", "")),
                    ]) + "\n")
                f.write("=== CONTAINERS ===\n")
                for uid, c in self.containers.items():
                    if c.get("default"):
                        d = c["default"]
                        f.write("|".join([
                            self._safe(uid), "default",
                            self._safe(d.get("name", "default")),
                            self._safe(d.get("image", "")),
                        ]) + "\n")
                    for it in c.get("items", []):
                        f.write("|".join([
                            self._safe(uid), self._safe(it.get("cid", "")),
                            self._safe(it.get("name", "")),
                            self._safe(it.get("image", "")),
                        ]) + "\n")
            os.replace(tmp, self.path)
        except Exception as e:
            logger.error(f"فشل حفظ {self.path}: {e}")

    async def upsert_user(self, uid: int, uname: Optional[str], fname: Optional[str]) -> bool:
        async with self._lock:
            key = str(uid)
            is_new = key not in self.users
            if is_new:
                now = datetime.utcnow()
                trial_end = now + timedelta(days=Config.TRIAL_DAYS)
                self.users[key] = {
                    "user_id": uid, "username": uname, "first_name": fname,
                    "joined_at": now.isoformat(), "is_blocked": False,
                    "vip_until": trial_end.isoformat(), "trial_granted": True,
                }
            else:
                if uname is not None: self.users[key]["username"] = uname
                if fname is not None: self.users[key]["first_name"] = fname
            self._save_sync()
            return is_new

    async def set_blocked(self, uid: int, blocked: bool) -> bool:
        async with self._lock:
            key = str(uid)
            if key not in self.users: return False
            self.users[key]["is_blocked"] = bool(blocked)
            self._save_sync()
            return True

    async def get_access(self, uid: int) -> Dict[str, Any]:
        u = self.users.get(str(uid))
        if not u:
            return {"has_access": False, "reason": "no_user", "vip_until": None, "is_blocked": False}
        if u.get("is_blocked"):
            return {"has_access": False, "reason": "blocked", "vip_until": u.get("vip_until"), "is_blocked": True}
        vu = u.get("vip_until")
        if vu:
            try:
                dt = datetime.fromisoformat(vu)
                if dt > datetime.utcnow():
                    return {"has_access": True, "reason": "vip", "vip_until": vu, "is_blocked": False}
            except Exception:
                pass
        return {"has_access": False, "reason": "expired", "vip_until": vu, "is_blocked": False}

    async def grant_vip(self, uid: int, days: int) -> Optional[str]:
        async with self._lock:
            key = str(uid)
            if key not in self.users: return None
            now = datetime.utcnow()
            base = now
            old_vu = self.users[key].get("vip_until")
            if old_vu:
                try:
                    old = datetime.fromisoformat(old_vu)
                    if old > now: base = old
                except Exception:
                    pass
            new_until = base + timedelta(days=days)
            self.users[key]["vip_until"] = new_until.isoformat()
            self.users[key]["trial_granted"] = True
            self._save_sync()
            return new_until.isoformat()

    async def revoke_vip(self, uid: int) -> bool:
        async with self._lock:
            key = str(uid)
            if key not in self.users: return False
            self.users[key]["vip_until"] = datetime.utcnow().isoformat()
            self._save_sync()
            return True

    async def list_users(self, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        items = list(self.users.values())
        items.sort(key=lambda x: x.get("joined_at") or "", reverse=True)
        return items[offset:offset + limit]

    async def count_users(self) -> int:
        return len(self.users)

    async def add_github(self, uid: int, login: str, token: str):
        async with self._lock:
            key = str(uid)
            accs = self.github.setdefault(key, [])
            existing = next((a for a in accs if a["login"].lower() == login.lower()), None)
            if existing:
                existing["token"] = token
                existing["linked_at"] = datetime.utcnow().isoformat()
            else:
                accs.append({"login": login, "token": token, "linked_at": datetime.utcnow().isoformat()})
            for a in accs:
                a["active"] = (a["login"].lower() == login.lower())
            self._save_sync()

    async def list_github(self, uid: int) -> List[Dict[str, Any]]:
        return list(self.github.get(str(uid), []))

    async def get_active_github(self, uid: int) -> Optional[Dict[str, Any]]:
        accs = self.github.get(str(uid), [])
        if not accs: return None
        return next((a for a in accs if a.get("active")), accs[-1])

    async def set_active_github(self, uid: int, login: str):
        async with self._lock:
            accs = self.github.get(str(uid), [])
            for a in accs:
                a["active"] = (a["login"].lower() == login.lower())
            self._save_sync()

    async def remove_github(self, uid: int, login: str):
        async with self._lock:
            key = str(uid)
            accs = self.github.get(key, [])
            accs = [a for a in accs if a["login"].lower() != login.lower()]
            if accs and not any(a.get("active") for a in accs):
                accs[-1]["active"] = True
            self.github[key] = accs
            self._save_sync()

    async def add_task(self, uid, chat_id, msg_id, url, image=None):
        async with self._lock:
            new_id = (max([t.get("id") or 0 for t in self.tasks]) if self.tasks else 0) + 1
            now = datetime.utcnow().isoformat()
            self.tasks.append({
                "id": new_id, "user_id": uid, "chat_id": chat_id, "message_id": msg_id,
                "sso_url": url, "status": "pending", "project_id": "", "deploy_url": "",
                "error": "", "created_at": now, "started_at": "", "finished_at": "",
                "image": image or "",
            })
            self._save_sync()
            return new_id

    async def has_active_task(self, uid: int) -> bool:
        return any(t["user_id"] == uid and t["status"] in ("pending", "processing") for t in self.tasks)

    async def next_pending_task(self) -> Optional[Dict[str, Any]]:
        async with self._lock:
            for t in self.tasks:
                if t["status"] == "pending":
                    t["status"] = "processing"
                    t["started_at"] = datetime.utcnow().isoformat()
                    self._save_sync()
                    return dict(t)
            return None

    async def update_task(self, tid: int, **fields):
        async with self._lock:
            for t in self.tasks:
                if t.get("id") == tid:
                    t.update(fields)
                    break
            self._save_sync()

    async def get_task_status(self, tid: int) -> str:
        for t in self.tasks:
            if t.get("id") == tid:
                return t.get("status", "unknown")
        return "unknown"

    async def recover_stuck_tasks(self):
        async with self._lock:
            changed = 0
            for t in self.tasks:
                if t["status"] == "processing":
                    t["status"] = "pending"
                    t["started_at"] = ""
                    changed += 1
            if changed: self._save_sync()
            return changed

    async def is_url_used(self, url: str) -> bool:
        return any(u["sso_url"] == url for u in self.used_urls)

    async def mark_url_used(self, url: str, project_id: str, deploy_url: str = ""):
        async with self._lock:
            if any(u["sso_url"] == url for u in self.used_urls): return
            self.used_urls.append({
                "sso_url": url, "project_id": project_id,
                "used_at": datetime.utcnow().isoformat(), "deploy_url": deploy_url,
            })
            self._save_sync()

    def export_path(self) -> str:
        return self.path

    async def import_from_file(self, path: str) -> Dict[str, int]:
        async with self._lock:
            try:
                if os.path.exists(self.path):
                    shutil.copy2(self.path, self.path + ".bak")
            except Exception:
                pass
            shutil.copy2(path, self.path)
            self.users.clear(); self.github.clear(); self.tasks.clear()
            self.used_urls.clear(); self.referrals.clear(); self.buttons.clear()
            self.containers.clear()
            self._load()
            return {
                "users": len(self.users),
                "github": sum(len(v) for v in self.github.values()),
                "tasks": len(self.tasks),
                "used_urls": len(self.used_urls),
                "referrals": len(self.referrals),
                "buttons": len(self.buttons),
                "containers": len(self.containers),
            }

    async def record_referral(self, new_uid: int, inviter_uid: int) -> bool:
        async with self._lock:
            if any(r.get("new_uid") == new_uid for r in self.referrals):
                return False
            if new_uid == inviter_uid:
                return False
            self.referrals.append({
                "new_uid": new_uid,
                "inviter_uid": inviter_uid,
                "invited_at": datetime.utcnow().isoformat(),
            })
            self._grant_hours_unlocked(new_uid, Config.REFERRAL_HOURS)
            self._save_sync()
            return True

    def _grant_hours_unlocked(self, uid: int, hours: int):
        key = str(uid)
        if key not in self.users: return
        now = datetime.utcnow()
        base = now
        old_vu = self.users[key].get("vip_until")
        if old_vu:
            try:
                old = datetime.fromisoformat(old_vu)
                if old > now: base = old
            except Exception:
                pass
        new_until = base + timedelta(hours=hours)
        self.users[key]["vip_until"] = new_until.isoformat()
        self.users[key]["trial_granted"] = True

    async def count_invites_by(self, inviter_uid: int) -> int:
        return sum(1 for r in self.referrals if r.get("inviter_uid") == inviter_uid)

    async def get_button(self, key: str) -> Optional[Dict[str, str]]:
        return self.buttons.get(key)

    async def set_button(self, key: str, doc_id: str, access_hash: str, title: str = "", description: str = ""):
        async with self._lock:
            existing = self.buttons.get(key, {})
            self.buttons[key] = {
                "doc_id": str(doc_id),
                "access_hash": str(access_hash),
                "title": title or existing.get("title") or key,
                "description": description or existing.get("description") or "",
            }
            self._save_sync()

    async def remove_button(self, key: str):
        async with self._lock:
            if key in self.buttons:
                self.buttons.pop(key)
                self._save_sync()

    async def list_buttons(self) -> List[Dict[str, str]]:
        return [{"key": k, **v} for k, v in self.buttons.items()]

    async def add_container(self, uid: int, cid: str, name: str, image: str) -> bool:
        async with self._lock:
            key = str(uid)
            c = self.containers.setdefault(key, {"default": None, "items": []})
            if any(it["cid"] == cid for it in c["items"]):
                return False
            c["items"].append({"cid": cid, "name": name, "image": image})
            self._save_sync()
            return True

    async def set_default_container(self, uid: int, cid: str) -> bool:
        async with self._lock:
            key = str(uid)
            c = self.containers.get(key)
            if not c: return False
            item = next((it for it in c["items"] if it["cid"] == cid), None)
            if not item: return False
            c["default"] = {"cid": "default", "name": item["name"], "image": item["image"]}
            self._save_sync()
            return True

    async def remove_container(self, uid: int, cid: str) -> bool:
        async with self._lock:
            key = str(uid)
            c = self.containers.get(key)
            if not c: return False
            c["items"] = [it for it in c["items"] if it["cid"] != cid]
            if c["default"] and c["default"]["cid"] == cid:
                c["default"] = None
            self._save_sync()
            return True

    async def list_containers(self, uid: int) -> Dict[str, Any]:
        return self.containers.get(str(uid), {"default": None, "items": []})

    async def get_container_by_cid(self, uid: int, cid: str) -> Optional[Dict[str, str]]:
        c = self.containers.get(str(uid))
        if not c: return None
        if c.get("default") and c["default"].get("cid") == cid:
            return c["default"]
        for it in c.get("items", []):
            if it["cid"] == cid:
                return it
        return None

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
info: Optional[BotInfoStore] = None
_bot_username: str = Config.BOT_USERNAME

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
            await info.add_github(chat_id, login, token)
            try:
                await client.edit_message(
                    chat_id, msg_id,
                    f"✅ تم الربط! الحساب: `{login}`\n💾 محفوظ في `bot_info.txt`",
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
# UI STATE
# ═══════════════════════════════════════════════════════════════════════════
_ui_state: Dict[int, Dict[str, Any]] = {}
def _state(uid: int) -> Dict[str, Any]: return _ui_state.setdefault(uid, {})

# ═══════════════════════════════════════════════════════════════════════════
# FLOW CONTEXT
# ═══════════════════════════════════════════════════════════════════════════
class FlowContext:
    def __init__(self, page, chat_id: int, project_id: str, task_id: int, msg_id: int, is_admin: bool = False):
        self.page, self.chat_id, self.project_id = page, chat_id, project_id
        self.task_id, self.msg_id = task_id, msg_id
        self.is_admin = is_admin
        self.last_update = 0

    async def check_cancel(self):
        status = await info.get_task_status(self.task_id)
        if status == "cancelled":
            raise TaskCancelledError("تم إلغاء العملية.")

    async def update_status(self, text: str, buttons=None):
        await self.check_cancel()
        if not self.msg_id: return
        if buttons is None:
            buttons = [[Button.inline("❌ إلغاء", data=f"cancel_{self.task_id}".encode())]]
        try:
            if self.is_admin:
                path = os.path.join(Config.SCREENSHOT_DIR, f"step_{self.task_id}_{int(time.time())}.png")
                await self.page.screenshot(path=path, full_page=False)
                await client.edit_message(self.chat_id, self.msg_id, text, file=path, buttons=buttons)
                try: os.remove(path)
                except Exception: pass
            else:
                await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
        except Exception:
            try:
                await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
            except Exception: pass

    async def send_error_photo(self, text: str, buttons=None):
        try:
            path = os.path.join(Config.SCREENSHOT_DIR, f"err_{self.task_id}_{int(time.time())}.png")
            await self.page.screenshot(path=path, full_page=False)
            await client.send_message(self.chat_id, text, file=path, buttons=buttons)
            try: os.remove(path)
            except Exception: pass
        except Exception:
            try:
                await client.send_message(self.chat_id, text, buttons=buttons)
            except Exception:
                pass

    async def verify_page(self, expected_keywords: list, step_name: str):
        for attempt in range(3):
            url = self.page.url.lower()
            content = (await self.page.content()).lower()

            if "signin/rejected" in url or "couldn't sign you in" in content:
                raise AccountDeletedError("رابط SSO منتهي الصلاحية أو محظور.")
            if "accounts.google.com/v3/signin/identifier" in url or "accounts.google.com/signin/v2/identifier" in url:
                raise AccountDeletedError("الحساب محذوف أو غير موجود.")
            if "workspacetermsofservice" in url or "welcome to your new account" in content:
                return
            if "accounts.google.com" in url:
                if "couldn't find your google account" in content or "تعذر العثور على حسابك" in content:
                    raise AccountDeletedError("الحساب محذوف أو غير موجود.")
                if "verify it's you" in content or "2-step verification" in content:
                    raise GoogleVerifyError("جوجل تطلب التحقق.")
                await self.page.wait_for_timeout(2000)
                continue
            if any(k in url or k in content for k in expected_keywords):
                return
            logger.info(f"verify_page({step_name}) attempt {attempt+1}: URL={self.page.url}")
            await self.page.wait_for_timeout(2000)

        raise PageMismatchError(f"ليس في صفحة ({step_name}). URL={self.page.url}")

# ═══════════════════════════════════════════════════════════════════════════
# 6 خطوات SSO
# ═══════════════════════════════════════════════════════════════════════════
async def _accept_workspace_terms(flow: FlowContext) -> bool:
    for frame in flow.page.frames:
        for selector in [
            "text=I understand", "button:has-text('I understand')",
            "text=Agree", "button:has-text('Accept')",
        ]:
            try:
                btn = frame.locator(selector).first
                if await btn.is_visible(timeout=1000):
                    await btn.click()
                    return True
            except Exception:
                continue
    return False

async def step1_open_and_welcome(flow: FlowContext):
    await flow.update_status("⏳ **[1/6] فتح الرابط...**")
    await flow.page.wait_for_timeout(500)

    await flow.verify_page(
        ["cloudskillsboost", "console.cloud.google.com", "qwiklabs", "skills.google", "accounts.google.com"],
        "الترحيب"
    )

    url_now = flow.page.url.lower()
    content = (await flow.page.content()).lower()

    if "signin/rejected" in url_now or "couldn't sign you in" in content:
        raise AccountDeletedError("رابط SSO منتهي الصلاحية أو محظور.")

    if "workspacetermsofservice" in url_now or "welcome to your new account" in content:
        await flow.update_status("📜 **[1/6] قبول شروط Workspace...**")
        clicked = await _accept_workspace_terms(flow)
        if not clicked:
            try: await flow.page.keyboard.press("Enter")
            except Exception: pass
        await flow.page.wait_for_load_state("domcontentloaded", timeout=12000)

    await flow.update_status("👋 **[2/6] تجاوز الترحيب...**")
    try:
        await flow.page.wait_for_selector("button, a[role='button'], [role='button']", timeout=3000)
    except Exception:
        pass
    await flow.page.keyboard.press("Enter")
    try:
        btn = flow.page.locator("text='I understand'")
        if await btn.is_visible(timeout=1200):
            await btn.click()
    except Exception:
        pass

async def step2_accept_tos(flow: FlowContext):
    await flow.update_status("📜 **[2/6] قبول الشروط...**")
    try:
        agree = flow.page.get_by_role("button", name=re.compile("Agree and continue", re.I))
        await agree.wait_for(state="visible", timeout=5000)
        boxes = flow.page.get_by_role("checkbox")
        await boxes.nth(0).click()
        await asyncio.sleep(0.2)
        if await boxes.count() > 1:
            await boxes.nth(1).click()
        await agree.click()
        await flow.page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass

async def step3_enable_api(flow: FlowContext, image: str):
    await flow.update_status(f"🔌 **[3/6] تفعيل Cloud Run API...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=20000)
    await flow.page.wait_for_timeout(2000)
    await flow.verify_page(["run.googleapis.com", "cloud console", "apis"], "تفعيل API")

    enable_btn = flow.page.get_by_role("button", name=re.compile("Enable", re.I))
    manage_btn = flow.page.get_by_role("button", name=re.compile("Manage", re.I))
    disable_txt = flow.page.get_by_text(re.compile("Disable API", re.I))

    try:
        await expect(enable_btn.or_(manage_btn)).to_be_visible(timeout=10000)
    except Exception:
        body_text = (await flow.page.content()).lower()
        if "disable api" in body_text or "manage" in body_text:
            return
        raise Exception("لم يظهر زر Enable/Manage")

    try:
        if await manage_btn.is_visible():
            return
    except Exception:
        pass

    clicked = False
    for attempt in range(3):
        try:
            res = await flow.page.evaluate("""() => {
                const btns = Array.from(document.querySelectorAll('button'));
                const b = btns.find(x => /^enable$/i.test((x.innerText || '').trim()));
                if (b) { b.click(); return true; }
                return false;
            }""")
            if res:
                clicked = True
                break
        except Exception as e:
            logger.warning(f"step3 JS click attempt {attempt+1} failed: {e}")
        await flow.page.wait_for_timeout(800)

    if not clicked:
        try:
            await enable_btn.click(force=True, timeout=6000)
        except Exception as e:
            raise Exception(f"فشل الضغط على Enable: {e}")

    try:
        await expect(manage_btn.or_(disable_txt)).to_be_visible(timeout=60000)
    except Exception:
        logger.warning("Manage/Disable لم يظهر بعد التفعيل، نكمل")

# ═══════════════════════════════════════════════════════════════════════════
# STEP 4: FIXED CONTAINER IMAGE URL (4 strategies + JS fallback)
# ═══════════════════════════════════════════════════════════════════════════
async def step4_create_service(flow: FlowContext, image: str):
    await flow.update_status(f"🚀 **[4/6] إنشاء الخدمة...**\n📦 `{flow.project_id}`\n🐳 `{image}`")
    url = f"https://console.cloud.google.com/run/create?project={flow.project_id}"
    await flow.page.goto(url, wait_until="domcontentloaded", timeout=25000)
    await flow.page.wait_for_timeout(3000)

    # 1) إغلاق أي نافذة منبثقة (Gemini Cloud Assist / Welcome)
    for _ in range(2):
        try:
            await flow.page.keyboard.press("Escape")
            await flow.page.wait_for_timeout(400)
        except Exception:
            pass

    # 2) فحص وجود الخدمة مسبقاً
    try:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text or "service already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")
    except ServiceExistsError:
        raise
    except Exception:
        pass

    # 3) البحث عن حقل الإدخال بـ 4 استراتيجيات
    typed = False

    # ═══ الاستراتيجية 1: input مباشر ═══
    for sel in [
        'input[placeholder*="container image" i]',
        'input[aria-label*="container image" i]',
        'input[formcontrolname*="image" i]',
        'input[type="text"][id*="image" i]',
    ]:
        try:
            inp = flow.page.locator(sel).first
            if await inp.is_visible(timeout=3000):
                await inp.click()
                await flow.page.wait_for_timeout(200)
                await inp.fill(image)
                typed = True
                logger.info(f"step4: typed via selector {sel}")
                break
        except Exception:
            continue

    # ═══ الاستراتيجية 2: Text "Container Image URL" ثم الكتابة ═══
    if not typed:
        for text in ["Container Image URL", "Container image URL", "Container Image", "رابط صورة الحاوية"]:
            try:
                el = flow.page.get_by_text(text, exact=False).first
                if await el.is_visible(timeout=4000):
                    await el.click()
                    await flow.page.wait_for_timeout(400)
                    await flow.page.keyboard.type(image, delay=15)
                    typed = True
                    logger.info(f"step4: typed via label '{text}'")
                    break
            except Exception:
                continue

    # ═══ الاستراتيجية 3: radio/button/tab "Container image" ثم textarea/input ═══
    if not typed:
        for role in ["radio", "button", "tab"]:
            try:
                el = flow.page.get_by_role(role, name=re.compile("Container image", re.I)).first
                if await el.is_visible(timeout=3000):
                    await el.click()
                    await flow.page.wait_for_timeout(800)
                    for sel in ['input[type="text"]', 'textarea']:
                        inp = flow.page.locator(sel).first
                        if await inp.is_visible(timeout=3000):
                            await inp.click()
                            await inp.fill(image)
                            typed = True
                            logger.info(f"step4: typed via {role} then {sel}")
                            break
                    if typed: break
            except Exception:
                continue

    # ═══ الاستراتيجية 4: JS fallback ═══
    if not typed:
        try:
            await flow.page.evaluate("""(img) => {
                const all = Array.from(document.querySelectorAll('input, textarea'));
                const target = all.find(el => {
                    const ph = (el.placeholder || '').toLowerCase();
                    const al = (el.getAttribute('aria-label') || '').toLowerCase();
                    const id = (el.id || '').toLowerCase();
                    return ph.includes('image') || al.includes('image') || id.includes('image');
                });
                if (target) {
                    target.focus();
                    target.value = img;
                    target.dispatchEvent(new Event('input', {bubbles: true}));
                    target.dispatchEvent(new Event('change', {bubbles: true}));
                }
            }""", image)
            await flow.page.wait_for_timeout(500)
            val = await flow.page.evaluate("""() => {
                const all = Array.from(document.querySelectorAll('input, textarea'));
                const target = all.find(el => {
                    const ph = (el.placeholder || '').toLowerCase();
                    return ph.includes('image') && el.value;
                });
                return target ? target.value : '';
            }""")
            if val and image[:10] in val:
                typed = True
                logger.info("step4: typed via JS evaluate")
        except Exception as e:
            logger.warning(f"step4 JS strategy failed: {e}")

    if not typed:
        try:
            await flow.page.reload(wait_until="domcontentloaded", timeout=20000)
            await flow.page.wait_for_timeout(3000)
            el = flow.page.get_by_text("Container Image URL", exact=False).first
            if await el.is_visible(timeout=5000):
                await el.click()
                await flow.page.wait_for_timeout(400)
                await flow.page.keyboard.type(image, delay=15)
                typed = True
                logger.info("step4: typed after reload")
        except Exception:
            pass

    if not typed:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")
        raise Exception("فشل الوصول إلى حقل Container Image URL.")

    await flow.page.wait_for_timeout(2000)

    # ═══ Instance-based (اختياري) ═══
    try:
        radio = flow.page.get_by_role("radio", name=re.compile("Instance-based", re.I))
        if await radio.is_visible(timeout=1500):
            await radio.click()
    except Exception:
        pass

    # ═══ Allow public access ═══
    try:
        await flow.page.get_by_role("radio", name="Allow public access").click(timeout=2000)
    except Exception:
        pass

    # ═══ Hide + End + Create ═══
    try:
        await flow.page.get_by_role("button", name="Hide").click(timeout=1000)
    except Exception:
        pass
    await flow.page.keyboard.press("End")
    await flow.page.wait_for_timeout(800)

    try:
        await flow.page.get_by_role("button", name=re.compile("^Create$|إنشاء", re.I)).click(force=True)
    except Exception as e:
        body_text = (await flow.page.content()).lower()
        if "already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")
        raise Exception(f"فشل الضغط على Create: {e}")

    # ═══ فحص بدء النشر ═══
    started = False
    deadline = time.time() + 15
    while time.time() < deadline:
        await flow.page.wait_for_timeout(600)
        cur_url = flow.page.url.lower()
        body_text = (await flow.page.content()).lower()

        if "already exists" in body_text or "service already exists" in body_text:
            raise ServiceExistsError("توجد خدمة Cloud Run بنفس الاسم مسبقاً.")

        if ("/run/detail" in cur_url or "/run/services" in cur_url
                or ("run.app" in body_text and 'href="http' in body_text)
                or "deploying" in body_text):
            started = True
            break

        if "error" in body_text and "create" not in cur_url:
            started = True
            break

    if not started:
        raise ServiceExistsError("لم يبدأ النشر (الخدمة موجودة مسبقاً).")

async def step5_wait_deploy(flow: FlowContext) -> str:
    await flow.update_status(f"⏳ **[5/6] انتظار الرابط...**\n📦 `{flow.project_id}`")

    try:
        loc = flow.page.locator('a[href*="run.app"]')
        await loc.first.wait_for(state="visible", timeout=Config.RUN_URL_TIMEOUT * 1000)
        href = await loc.first.get_attribute("href")
        if href:
            return href
    except Exception:
        pass

    deadline = time.time() + Config.RUN_URL_TIMEOUT
    while time.time() < deadline:
        await flow.check_cancel()
        try:
            url_in_page = await flow.page.evaluate("""() => {
                const links = Array.from(document.querySelectorAll('a[href*="run.app"]'));
                if (links.length > 0) return links[0].href;
                const txt = document.body.innerText || '';
                const m = txt.match(/https?:\\/\\/[a-z0-9.\\-]+\\.run\\.app[^\\s"'<>]*/i);
                return m ? m[0] : null;
            }""")
            if url_in_page:
                return url_in_page
        except Exception:
            pass
        await flow.page.wait_for_timeout(600)

    raise Exception("لم يظهر رابط run.app.")

async def step6_finalize(flow: FlowContext, deploy_url: str):
    await flow.update_status("✅ **[6/6] اكتمل النشر!**")
    await asyncio.sleep(0.5)

# ═══════════════════════════════════════════════════════════════════════════
# LOGIN HELPERS + AUTO VLESS
# ═══════════════════════════════════════════════════════════════════════════
async def _shot(page, chat_id: int, caption: str):
    try:
        path = os.path.join(Config.SCREENSHOT_DIR, f"login_{int(time.time())}.png")
        await page.screenshot(path=path, full_page=False)
        await client.send_message(chat_id, caption, file=path)
        try: os.remove(path)
        except Exception: pass
    except Exception:
        pass

async def google_login_with_credentials(page, chat_id: int, email: str, password: str):
    await _shot(page, chat_id, "📄 **[1/4] صفحة المختبر**")

    joined = False
    for text in ["Join", "Start", "ابدأ", "انضم", "Start Lab", "Open Lab", "Join now"]:
        try:
            btn = page.get_by_role("button", name=re.compile(text, re.I)).first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                joined = True
                await page.wait_for_timeout(3000)
                await _shot(page, chat_id, f"🖱️ تم الضغط على «{text}»")
                break
        except Exception:
            continue

    if not joined:
        try:
            link = page.locator('a:has-text("Join"), a:has-text("Sign in"), a:has-text("Start")').first
            if await link.is_visible(timeout=3000):
                await link.click()
                await page.wait_for_timeout(3000)
                await _shot(page, chat_id, "🖱️ تم الضغط على رابط Join")
        except Exception:
            pass

    try:
        google_btn = page.get_by_text(re.compile("Sign in with Google|Continue with Google|Google", re.I)).first
        if await google_btn.is_visible(timeout=5000):
            await google_btn.click()
            await page.wait_for_timeout(4000)
            await _shot(page, chat_id, "🔐 **[2/4] صفحة تسجيل الدخول عبر Google**")
    except Exception:
        pass

    await page.wait_for_timeout(2000)

    body = (await page.content()).lower()
    if "accounts.google.com" not in page.url and "input[type=\"email\"]" not in body:
        try:
            signin = page.get_by_role("button", name=re.compile("Sign in|تسجيل الدخول", re.I)).first
            if await signin.is_visible(timeout=3000):
                await signin.click()
                await page.wait_for_timeout(3000)
        except Exception:
            pass

    await _shot(page, chat_id, "🔐 **[3/4] شاشة إدخال الإيميل**")
    try:
        email_input = page.locator('input[type="email"]').first
        await email_input.wait_for(state="visible", timeout=20000)
        await email_input.fill(email)
        await page.wait_for_timeout(500)
        nxt = page.get_by_role("button", name=re.compile("Next|التالي", re.I))
        if await nxt.is_visible(timeout=3000):
            await nxt.click()
        else:
            await page.keyboard.press("Enter")
    except Exception as e:
        await _shot(page, chat_id, f"❌ فشل إدخال الإيميل: {e}")
        raise AccountError(f"فشل إدخال الإيميل: {e}")

    await page.wait_for_timeout(3000)

    await _shot(page, chat_id, "🔐 **[4/4] شاشة إدخال كلمة السر**")
    try:
        pwd_input = page.locator('input[type="password"]').first
        await pwd_input.wait_for(state="visible", timeout=15000)
        await pwd_input.fill(password)
        await page.wait_for_timeout(300)
        nxt2 = page.get_by_role("button", name=re.compile("Next|التالي", re.I))
        if await nxt2.is_visible(timeout=3000):
            await nxt2.click()
        else:
            await page.keyboard.press("Enter")
    except Exception as e:
        await _shot(page, chat_id, f"❌ فشل إدخال كلمة السر: {e}")
        raise AccountError(f"فشل إدخال كلمة السر: {e}")

    await page.wait_for_timeout(5000)

    body = (await page.content()).lower()
    if "2-step verification" in body or "verify it's you" in body:
        await _shot(page, chat_id, "⚠️ الحساب يتطلب تحققاً ثنائياً (2FA)")
        raise GoogleVerifyError("الحساب يتطلب تحققاً ثنائياً (2FA). عطّل 2FA مؤقتاً.")
    if "couldn't find your google account" in body or "wrong password" in body:
        await _shot(page, chat_id, "❌ الإيميل أو كلمة السر خطأ")
        raise AccountError("الإيميل أو كلمة السر خطأ.")

    await _shot(page, chat_id, "✅ تم تسجيل الدخول بنجاح")

    try:
        await page.goto(Config.LAB_URL, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)
    except Exception:
        pass

async def extract_sso_from_lab(page, chat_id: int) -> str:
    await _shot(page, chat_id, "🔬 **صفحة المختبر — بدء استخراج SSO**")

    for text in ["Start Lab", "Open Google Cloud Console", "Open Console", "بدء المختبر", "Start"]:
        try:
            btn = page.get_by_text(text, exact=False).first
            if await btn.is_visible(timeout=5000):
                await btn.click()
                await page.wait_for_timeout(5000)
                await _shot(page, chat_id, f"🖱️ تم الضغط على «{text}»")
                break
        except Exception:
            continue

    deadline = time.time() + 90
    while time.time() < deadline:
        await page.wait_for_timeout(1500)
        cur_url = page.url
        if "console.cloud.google.com" in cur_url and "project=" in cur_url:
            await _shot(page, chat_id, f"✅ تم استخراج SSO\n`{cur_url[:120]}...`")
            return cur_url
        body = await page.content()
        m = re.search(r"https?://[^\s\"'<>]*qwiklabs-gcp[^\s\"'<>]*", body)
        if m:
            await _shot(page, chat_id, f"✅ تم استخراج SSO\n`{m.group(0)[:120]}...`")
            return m.group(0)
        elapsed = 90 - (deadline - time.time())
        if elapsed > 15 and int(elapsed) % 15 == 0:
            try:
                await page.reload(wait_until="domcontentloaded", timeout=15000)
            except Exception:
                pass

    await _shot(page, chat_id, "❌ لم أتمكن من استخراج SSO")
    raise Exception("لم أتمكن من استخراج رابط SSO من المختبر.")

async def auto_deploy_with_credentials(uid: int, chat_id: int, email: str, password: str):
    temp_dir = None
    context = None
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

            await page.goto(Config.LAB_URL, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            await google_login_with_credentials(page, chat_id, email, password)
            sso_url = await extract_sso_from_lab(page, chat_id)

            project = extract_project_id(sso_url)
            if not project:
                raise Exception("رابط SSO لا يحتوي Project ID.")

            await client.send_message(chat_id, f"✅ تم استخراج SSO!\n📦 `{project}`\n🚀 جاري النشر...")
            await info.add_task(uid, chat_id, 0, sso_url, image=Config.DEFAULT_IMAGE)

    except AccountError as ae:
        await client.send_message(chat_id, f"🚫 **فشل الدخول:**\n{ae}")
    except GoogleVerifyError as gve:
        await client.send_message(chat_id, f"🚫 **تحقق جوجل:**\n{gve}")
    except Exception as e:
        logger.exception("auto_deploy failed")
        await client.send_message(chat_id, f"❌ **فشل:**\n`{str(e)[:400]}`")
    finally:
        if context:
            try: await context.close()
            except: pass
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════════════════
# SEND VIDEO USING InputDocument
# ═══════════════════════════════════════════════════════════════════════════
async def _send_video_by_key(chat_id: int, key: str, caption: str = "") -> bool:
    meta = await info.get_button(key)
    if not meta or not meta.get("doc_id") or not meta.get("access_hash"):
        await client.send_message(chat_id, "⚠️ الفيديو غير متوفر حالياً.")
        return False
    try:
        doc_id = int(meta["doc_id"])
        access_hash = int(meta["access_hash"])
        inp_doc = InputDocument(id=doc_id, access_hash=access_hash, file_reference=b"")
        await client.send_file(chat_id, inp_doc, caption=caption or "")
        return True
    except Exception as e:
        logger.warning(f"send_file InputDocument failed: {e}")
        await client.send_message(chat_id, f"❌ فشل إرسال الفيديو: {e}")
        return False

# ═══════════════════════════════════════════════════════════════════════════
# VLESS + Result
# ═══════════════════════════════════════════════════════════════════════════
async def send_result(chat_id: int, host: str, duration: float):
    vless = VLESS_TEMPLATE.format(uuid=VLESS_UUID, host=host)
    region = extract_region_from_host(host)
    country = country_from_region(region)
    mins, secs = divmod(int(duration), 60)
    dur_str = f"{mins}د {secs}ث" if mins else f"{secs}ث"

    buttons = [[Button.inline("🎬 شرح تركيب VLESS على VPN", data=b"vless_video")]]

    await client.send_message(
        chat_id,
        f"✅ **تم النشر بنجاح!**\n\n"
        f"⏱ **المدة:** {dur_str}\n"
        f"🌍 **الدولة/المنطقة:** {country} (`{region}`)\n\n"
        f"🔗 **VLESS:**\n`{vless}`",
        buttons=buttons,
    )

@client.on(events.CallbackQuery(data=b"vless_video"))
async def cb_vless_video(event):
    await event.answer()
    await _send_video_by_key(event.chat_id, "vless_video", caption="🎬 **شرح تركيب VLESS على VPN**")

# ═══════════════════════════════════════════════════════════════════════════
# SHOW TUTORIALS LIST
# ═══════════════════════════════════════════════════════════════════════════
async def _render_tutorials(event_or_uid, edit: bool = False):
    if hasattr(event_or_uid, "sender_id"):
        uid, chat_id = event_or_uid.sender_id, event_or_uid.chat_id
    else:
        uid = chat_id = event_or_uid

    vids = await info.list_buttons()
    if not vids:
        text = "📚 **شروحات استخدام البوت**\n\n⚠️ لا توجد فيديوهات متاحة حالياً."
        buttons = [[Button.inline("🔙 رجوع", data=b"tutorials_back")]]
    else:
        lines = ["📚 **شروحات استخدام البوت**\n\nاختر الشرح الذي تريد مشاهدته:"]
        buttons = []
        for i, v in enumerate(vids):
            title = v.get("title") or v.get("key")
            desc = v.get("description") or ""
            lines.append(f"• **{title}**" + (f"\n   _{desc}_" if desc else ""))
            buttons.append([Button.inline(f"🎬 {title}", data=f"tut_play_{i}".encode())])
        buttons.append([Button.inline("🔙 رجوع", data=b"tutorials_back")])
        text = "\n".join(lines)

    if edit and hasattr(event_or_uid, "edit"):
        try: return await event_or_uid.edit(text, buttons=buttons)
        except: pass
    await client.send_message(chat_id, text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"tutorials_menu"))
async def cb_tutorials_menu(event):
    await event.answer()
    await _render_tutorials(event, edit=True)

@client.on(events.CallbackQuery(data=b"tutorials_back"))
async def cb_tutorials_back(event):
    await event.answer()
    try: await event.delete()
    except Exception: pass
    await cmd_start(event)

@client.on(events.CallbackQuery(pattern=r"^tut_play_(\d+)$"))
async def cb_tut_play(event):
    await event.answer("جاري إرسال الفيديو...")
    idx = int(event.pattern_match.group(1))
    vids = await info.list_buttons()
    if idx >= len(vids):
        return await event.respond("❌ الفيديو غير موجود.")
    v = vids[idx]
    title = v.get("title") or v.get("key")
    desc = v.get("description") or ""
    caption = f"🎬 **{title}**" + (f"\n\n{desc}" if desc else "")
    await _send_video_by_key(event.chat_id, v["key"], caption=caption)

# ═══════════════════════════════════════════════════════════════════════════
# CONTAINERS UI
# ═══════════════════════════════════════════════════════════════════════════
def _new_cid() -> str:
    return f"c{int(time.time() * 1000) % 1000000}"

async def render_containers_menu(event_or_uid, edit: bool = True):
    if hasattr(event_or_uid, "sender_id"):
        uid, chat_id = event_or_uid.sender_id, event_or_uid.chat_id
    else:
        uid = chat_id = event_or_uid

    c = await info.list_containers(uid)
    default = c.get("default")
    items = c.get("items", [])

    lines = ["📦 **حاوياتي (Docker Images)**\n"]
    if default:
        lines.append(f"⭐ **الافتراضية:** `{default['name']}`\n   🐳 `{default['image']}`\n")
    else:
        lines.append(f"⚙️ **الافتراضية:** `{Config.DEFAULT_IMAGE}`\n")

    if items:
        lines.append(f"\n📋 **حاوياتي الإضافية ({len(items)}):**")
        for it in items:
            lines.append(f"• **{it['name']}** — `{it['image']}`")
    else:
        lines.append("\n📭 لا حاويات إضافية بعد.")

    buttons = []
    for it in items:
        cid = it["cid"]
        buttons.append([
            Button.inline(f"⭐ «{it['name'][:20]}»", data=f"cont_default_{cid}".encode()),
            Button.inline("🗑️", data=f"cont_del_{cid}".encode()),
        ])
    buttons.append([Button.inline("➕ إضافة حاوية جديدة", data=b"cont_add")])
    buttons.append([Button.inline("🔙 رجوع", data=b"cont_back")])

    text = "\n".join(lines)
    if edit and hasattr(event_or_uid, "edit"):
        try: return await event_or_uid.edit(text, buttons=buttons)
        except: pass
    await client.send_message(chat_id, text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"containers_menu"))
async def cb_containers_menu(event):
    await event.answer()
    await render_containers_menu(event, edit=True)

@client.on(events.CallbackQuery(data=b"cont_add"))
async def cb_cont_add(event):
    uid = event.sender_id
    _state(uid)["awaiting"] = "cont_add_name"
    await event.edit(
        "➕ **إضافة حاوية جديدة**\n\n"
        "أرسل **اسم الحاوية** أولاً (مثال: `حاويتي`)\n\n"
        "أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"cont_back")]],
    )

@client.on(events.CallbackQuery(data=b"cont_back"))
async def cb_cont_back(event):
    uid = event.sender_id
    _state(uid).pop("awaiting", None)
    _state(uid).pop("cont_name", None)
    await event.answer()
    try: await event.delete()
    except Exception: pass
    await cmd_start(event)

@client.on(events.CallbackQuery(pattern=r"^cont_default_(.+)$"))
async def cb_cont_default(event):
    uid = event.sender_id
    cid = event.pattern_match.group(1).decode("utf-8")
    ok = await info.set_default_container(uid, cid)
    await event.answer("⭐ تم التعيين" if ok else "❌ فشل")
    await render_containers_menu(event, edit=True)

@client.on(events.CallbackQuery(pattern=r"^cont_del_(.+)$"))
async def cb_cont_del(event):
    uid = event.sender_id
    cid = event.pattern_match.group(1).decode("utf-8")
    ok = await info.remove_container(uid, cid)
    await event.answer("🗑️ تم الحذف" if ok else "❌ فشل")
    await render_containers_menu(event, edit=True)

# ═══════════════════════════════════════════════════════════════════════════
# ACCESS MESSAGES
# ═══════════════════════════════════════════════════════════════════════════
def expired_message() -> str:
    return (
        f"⛔ **انتهت صلاحية استخدامك للبوت.**\n\n"
        f"للاستمرار في استخدام البوت، يرجى التواصل مع:\n"
        f"👤 {Config.SUPPORT_USERNAME}\n\n"
        f"💡 يمكنك الاشتراك في باقة VIP والحصول على صلاحية استخدام.\n"
        f"🎁 أو ادعُ أصدقاءك عبر رابط دعوتك (كل دعوة = +{Config.REFERRAL_HOURS} ساعات)."
    )

def blocked_message() -> str:
    return (
        f"🚫 **أنت محظور من استخدام البوت.**\n\n"
        f"إذا كنت تعتقد أن هذا خطأ، تواصل مع:\n"
        f"👤 {Config.SUPPORT_USERNAME}"
    )

# ═══════════════════════════════════════════════════════════════════════════
# PROCESS TASK
# ═══════════════════════════════════════════════════════════════════════════
async def process_task(task: Dict[str, Any]):
    tid, chat_id, msg_id = task["id"], task["chat_id"], task["message_id"]
    sso_url = task["sso_url"]
    image = task.get("image") or Config.DEFAULT_IMAGE
    project = extract_project_id(sso_url)
    temp_dir, context, flow = None, None, None
    start_time = time.time()

    if not project:
        if msg_id:
            await client.edit_message(chat_id, msg_id, "❌ الرابط لا يحتوي Project ID.")
        await info.update_task(tid, status="failed", error="no_project_id")
        return

    if await info.is_url_used(sso_url):
        if msg_id:
            await client.edit_message(chat_id, msg_id, "⚠️ هذا الرابط مستخدم من قبل!")
        await client.send_message(chat_id, f"🚫 **الرابط مستخدم من قبل!**\n\n📦 `{project}`")
        await info.update_task(tid, status="failed", error="url_already_used", finished_at=datetime.utcnow().isoformat())
        return

    await info.update_task(tid, project_id=project)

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
            user_is_admin = await is_admin(task.get("user_id") or chat_id)
            flow = FlowContext(page, chat_id, project, tid, msg_id, is_admin=user_is_admin)

            await page.goto(sso_url, wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_timeout(800)

            await step1_open_and_welcome(flow)
            await step2_accept_tos(flow)
            await step3_enable_api(flow, image)
            await step4_create_service(flow, image)
            deploy_url = await step5_wait_deploy(flow)
            await step6_finalize(flow, deploy_url)

            host = extract_domain_from_service_url(deploy_url)
            duration = time.time() - start_time

            await info.mark_url_used(sso_url, project, deploy_url)
            await send_result(chat_id, host, duration)
            await info.update_task(tid, status="done", deploy_url=deploy_url, finished_at=datetime.utcnow().isoformat())

    except TaskCancelledError:
        logger.info(f"Task #{tid} cancelled.")
        if flow: await flow.update_status("🛑 تم الإلغاء.", buttons=[])
    except AccountDeletedError as ade:
        if flow:
            await flow.send_error_photo(f"🚫 **الرابط منتهي أو الحساب محذوف!**\n\n📦 المشروع: `{project}`\n🔍 السبب: {str(ade)}\n\n💡 اطلب رابط SSO جديداً.")
        await info.update_task(tid, status="failed", error="account_deleted", finished_at=datetime.utcnow().isoformat())
    except ServiceExistsError as see:
        logger.warning(f"Task #{tid} service exists: {see}")
        if flow:
            await flow.send_error_photo(
                f"⚠️ **الخدمة موجودة مسبقاً!**\n\n"
                f"📦 المشروع: `{project}`\n"
                f"🚫 توجد خدمة Cloud Run بنفس الاسم في هذا المشروع.\n\n"
                f"💡 استخدم مشروعاً جديداً أو رابط SSO آخر."
            )
        await info.update_task(tid, status="failed", error="service_exists", finished_at=datetime.utcnow().isoformat())
    except PageMismatchError as pme:
        if flow: await flow.send_error_photo(f"🚫 **صفحة غير متوقعة:**\n{str(pme)[:300]}")
        await info.update_task(tid, status="failed", error="page_mismatch", finished_at=datetime.utcnow().isoformat())
    except GoogleVerifyError as gve:
        if flow: await flow.send_error_photo(f"🚫 **حماية جوجل:**\n{str(gve)}")
        await info.update_task(tid, status="failed", error="google_verify", finished_at=datetime.utcnow().isoformat())
    except AccountError as ae:
        if flow: await flow.send_error_photo(f"🚫 **فشل الدخول:**\n{str(ae)}")
        await info.update_task(tid, status="failed", error=str(ae), finished_at=datetime.utcnow().isoformat())
    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        if flow: await flow.send_error_photo(f"❌ **فشل:**\n`{str(e)[:400]}`")
        await info.update_task(tid, status="failed", error=str(e)[:1000], finished_at=datetime.utcnow().isoformat())
    finally:
        if context:
            try: await context.close()
            except: pass
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

async def worker():
    while True:
        try:
            task = await info.next_pending_task()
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
    items = list(info.users.values()) if info else []
    if not items: return False
    items.sort(key=lambda x: x.get("joined_at") or "")
    try:
        return int(items[0]["user_id"]) == uid
    except Exception:
        return False

async def _require_active(uid: int):
    acc = await info.get_active_github(uid)
    if not acc: return None
    return {"github_login": acc["login"], "access_token": acc["token"]}

# ═══════════════════════════════════════════════════════════════════════════
# REFERRAL HELPERS
# ═══════════════════════════════════════════════════════════════════════════
def _referral_link(uid: int) -> str:
    u = _bot_username or "YOUR_BOT"
    return f"https://t.me/{u}?start=ref_{uid}"

def _parse_ref_payload(payload: str) -> Optional[int]:
    m = re.match(r"^ref_(\d+)$", payload or "")
    if not m: return None
    try: return int(m.group(1))
    except Exception: return None

async def _apply_referral(new_uid: int, inviter_uid: int):
    ok = await info.record_referral(new_uid, inviter_uid)
    if not ok: return
    try:
        await client.send_message(
            new_uid,
            f"🎁 **تم تسجيل دعوتك!**\n➕ تم إضافة **{Config.REFERRAL_HOURS} ساعات** إلى رصيدك.",
        )
    except Exception:
        pass
    try:
        await client.send_message(
            inviter_uid,
            f"🎉 **دعوة ناجحة!**\n👤 المستخدم `{new_uid}` انضم عبر رابطك.\n"
            f"➕ تم منح المدعو {Config.REFERRAL_HOURS} ساعات استخدام.",
        )
    except Exception:
        pass

# ═══════════════════════════════════════════════════════════════════════════
# ADMIN PANEL
# ═══════════════════════════════════════════════════════════════════════════
async def render_admin_home(event_or_uid, edit: bool = True):
    if hasattr(event_or_uid, "sender_id"):
        uid, chat_id = event_or_uid.sender_id, event_or_uid.chat_id
    else:
        uid = chat_id = event_or_uid
    if not await is_admin(uid):
        if hasattr(event_or_uid, "answer"):
            return await event_or_uid.answer("للمشرف فقط.", alert=True)
        return await client.send_message(chat_id, "🚫 للمشرف فقط.")

    total = await info.count_users()
    gh_total = sum(len(v) for v in info.github.values())
    text = (
        f"👑 **لوحة الأدمن**\n\n"
        f"👥 المستخدمين: **{total}**\n"
        f"🔗 حسابات GitHub: **{gh_total}**\n"
        f"🤝 الإحالات: **{len(info.referrals)}**\n"
        f"🆓 تجربة: **{Config.TRIAL_DAYS} أيام**\n"
        f"🎁 كل دعوة: **+{Config.REFERRAL_HOURS} ساعات**\n"
        f"💬 الدعم: {Config.SUPPORT_USERNAME}\n"
        f"💾 الحفظ في: `bot_info.txt`\n\n"
        f"اختر إجراءً:"
    )
    buttons = [
        [Button.inline("👥 مستخدمين البوت", data=b"adm_users_0")],
        [Button.inline("🚫 حظر عبر ID", data=b"adm_ban"), Button.inline("✅ إلغاء حظر", data=b"adm_unban")],
        [Button.inline("⭐ إعطاء VIP", data=b"adm_vip"), Button.inline("❌ سحب VIP", data=b"adm_revoke")],
        [Button.inline("📄 ملف معلومات", data=b"adm_info_download"),
         Button.inline("📤 إضافة ملف معلومات", data=b"adm_info_upload")],
        [Button.inline("📢 إرسال رسالة للمستخدمين", data=b"adm_broadcast")],
        [Button.inline("🧩 قائمة أزرار", data=b"adm_buttons")],
        [Button.inline("📂 لوحة GitHub", data=b"gh_menu")],
    ]
    if edit and hasattr(event_or_uid, "edit"):
        try: return await event_or_uid.edit(text, buttons=buttons)
        except: pass
    await client.send_message(chat_id, text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"adm_menu"))
async def cb_adm_menu(event):
    await event.answer()
    await render_admin_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"adm_broadcast"))
async def cb_adm_broadcast(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_broadcast_text"
    await event.edit(
        "📢 **إرسال رسالة للمستخدمين**\n\n"
        "أرسل الرسالة الآن (نص، صورة، ملف، أو أي محتوى).\n"
        "سيتم إرسالها إلى **جميع المستخدمين**.\n\n"
        "أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]],
    )

# ═══════════════════════════════════════════════════════════════════════════
# ADMIN — BUTTONS MANAGER
# ═══════════════════════════════════════════════════════════════════════════
async def render_buttons_list(event, edit=True):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)

    vids = await info.list_buttons()
    lines = ["🧩 **قائمة أزرار البوت (الفيديوهات)**\n"]
    buttons = []

    if vids:
        for v in vids:
            key = v["key"]; title = v.get("title") or key
            desc = v.get("description") or ""
            ok = bool(v.get("doc_id"))
            icon = "✅" if ok else "❌"
            lines.append(f"{icon} **{title}** (`{key}`)")
            if desc: lines.append(f"   _{desc[:80]}_")
            buttons.append([
                Button.inline(f"🎬 تغيير «{title[:20]}»", data=f"btn_set_{key}".encode()),
                Button.inline(f"🗑️ حذف", data=f"btn_del_{key}".encode()),
            ])
    else:
        lines.append("⚠️ لا توجد فيديوهات.")

    buttons.append([Button.inline("➕ إضافة فيديو VLESS", data=b"btn_set_vless_video")])
    buttons.append([Button.inline("➕ إضافة فيديو SSO", data=b"btn_set_sso_video")])
    buttons.append([Button.inline("🔄 تحديث", data=b"adm_buttons")])
    buttons.append([Button.inline("🔙 رجوع", data=b"adm_menu")])

    text = "\n".join(lines)
    if edit:
        try: return await event.edit(text, buttons=buttons)
        except: pass
    await client.send_message(event.chat_id, text, buttons=buttons)

@client.on(events.CallbackQuery(data=b"adm_buttons"))
async def cb_adm_buttons(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    await event.answer()
    await render_buttons_list(event, edit=True)

@client.on(events.CallbackQuery(data=b"btn_set_vless_video"))
async def cb_btn_set_vless(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_video_vless_video"
    await event.edit(
        "🎬 **إرسال فيديو شرح VLESS**\n\n"
        "أرسل الفيديو الآن كـ **Document** أو **Video**.\n"
        "سيتم حفظه في `bot_info.txt` وإرساله للمستخدمين عند الضغط على الزر.\n\n"
        "أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]],
    )

@client.on(events.CallbackQuery(data=b"btn_set_sso_video"))
async def cb_btn_set_sso(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_video_sso_video"
    await event.edit(
        "🎬 **إرسال فيديو شرح الحصول على رابط SSO**\n\n"
        "أرسل الفيديو الآن كـ **Document** أو **Video**.\n\n"
        "أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]],
    )

@client.on(events.CallbackQuery(pattern=r"^btn_del_(.+)$"))
async def cb_btn_del(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    key = event.pattern_match.group(1).decode("utf-8")
    await info.remove_button(key)
    await event.answer(f"🗑️ تم حذف {key}")
    await render_buttons_list(event, edit=True)

# ═══════════════════════════════════════════════════════════════════════════
# ADMIN INFO EXPORT / IMPORT
# ═══════════════════════════════════════════════════════════════════════════
@client.on(events.CallbackQuery(data=b"adm_info_download"))
async def cb_adm_info_download(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    await event.answer("جاري تحضير الملف...")
    path = info.export_path()
    info._save_sync()
    try:
        bio = io.BytesIO(open(path, "rb").read())
        bio.name = "bot_info.txt"
        await client.send_file(
            event.chat_id, bio, force_document=True,
            attributes=[DocumentAttributeFilename("bot_info.txt")],
            caption=(
                f"📄 **ملف معلومات البوت**\n"
                f"🕒 آخر تحديث: `{datetime.utcnow().isoformat()}`\n"
                f"👥 المستخدمين: {len(info.users)}\n"
                f"🔗 حسابات GitHub: {sum(len(v) for v in info.github.values())}\n"
                f"📋 المهام: {len(info.tasks)}\n"
                f"🔗 روابط مستخدمة: {len(info.used_urls)}\n"
                f"🤝 الإحالات: {len(info.referrals)}\n"
                f"🎬 فيديوهات: {len(info.buttons)}\n"
                f"📦 حاويات: {len(info.containers)}"
            ),
        )
    except Exception as e:
        await client.send_message(event.chat_id, f"❌ فشل إرسال الملف: {e}")

@client.on(events.CallbackQuery(data=b"adm_info_upload"))
async def cb_adm_info_upload(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_info_file"
    await event.edit(
        "📤 **أرسل ملف `bot_info.txt` لاستعادة جميع البيانات**\n\n"
        "⚠️ سيتم استبدال جميع البيانات الحالية.\n\n"
        "أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]],
    )

@client.on(events.CallbackQuery(pattern=r"^adm_users_(\d+)$"))
async def cb_adm_users(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    offset = int(event.pattern_match.group(1))
    limit = 10
    users_list = await info.list_users(limit=limit, offset=offset)
    total = await info.count_users()
    if not users_list:
        return await event.edit("لا مستخدمين.", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])
    lines = [f"👥 **المستخدمين ({total})** — صفحة {offset//limit + 1}\n"]
    for u in users_list:
        uid = u.get("user_id")
        status = "🚫 محظور" if u.get("is_blocked") else "✅ نشط"
        vip = u.get("vip_until")
        vip_str = "—"
        if vip:
            try:
                dt = datetime.fromisoformat(vip)
                if dt > datetime.utcnow():
                    left = dt - datetime.utcnow()
                    if left.days > 0: vip_str = f"⭐ {left.days}ي"
                    else: vip_str = f"⭐ {left.seconds//3600}س"
                else:
                    vip_str = "⛔ منتهي"
            except Exception:
                pass
        uname = f"@{u['username']}" if u.get("username") else "—"
        joined = (u.get("joined_at") or "")[:10]
        lines.append(f"🆔 `{uid}` | {uname}\n   👤 {u.get('first_name') or '—'} | {status} | {vip_str} | 📅 {joined}")
    buttons = []
    nav = []
    if offset > 0: nav.append(Button.inline("⬅️ السابق", data=f"adm_users_{offset-limit}".encode()))
    if offset + limit < total: nav.append(Button.inline("التالي ➡️", data=f"adm_users_{offset+limit}".encode()))
    if nav: buttons.append(nav)
    buttons.append([Button.inline("🔄 تحديث", data=f"adm_users_{offset}".encode())])
    buttons.append([Button.inline("🔙 رجوع", data=b"adm_menu")])
    await event.edit("\n".join(lines), buttons=buttons)

@client.on(events.CallbackQuery(data=b"adm_ban"))
async def cb_adm_ban(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_ban_id"
    await event.edit("🚫 **أرسل ID المستخدم للحظر:**\n\nأو /cancel للإلغاء.", buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]])

@client.on(events.CallbackQuery(data=b"adm_unban"))
async def cb_adm_unban(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_unban_id"
    await event.edit("✅ **أرسل ID المستخدم لإلغاء الحظر:**\n\nأو /cancel للإلغاء.", buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]])

@client.on(events.CallbackQuery(data=b"adm_vip"))
async def cb_adm_vip(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_vip_id"
    await event.edit("⭐ **أرسل ID المستخدم لمنحه VIP:**\n\nأو /cancel للإلغاء.", buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]])

@client.on(events.CallbackQuery(data=b"adm_revoke"))
async def cb_adm_revoke(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_revoke_id"
    await event.edit("❌ **أرسل ID المستخدم لسحب VIP:**\n\nأو /cancel للإلغاء.", buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]])

@client.on(events.CallbackQuery(data=b"adm_cancel"))
async def cb_adm_cancel(event):
    uid = event.sender_id
    _state(uid).pop("awaiting", None)
    _state(uid).pop("adm_target", None)
    await event.answer("أُلغي.")
    await render_admin_home(event, edit=True)

@client.on(events.CallbackQuery(pattern=r"^adm_vip_days_(\d+)$"))
async def cb_adm_vip_days(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    days = int(event.pattern_match.group(1))
    uid = event.sender_id
    target = _state(uid).pop("adm_target", None)
    _state(uid).pop("awaiting", None)
    if not target:
        return await event.answer("انتهت الصلاحية.", alert=True)
    new_until = await info.grant_vip(target, days)
    if not new_until:
        return await event.edit(f"❌ المستخدم `{target}` غير موجود.", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])
    try:
        await client.send_message(target, f"🎉 تم منحك VIP لمدة **{days} يوم**!\n⏳ ينتهي: `{new_until}`")
    except Exception:
        pass
    await event.edit(f"✅ تم منح `{target}` VIP لمدة **{days} يوم**.\n⏳ ينتهي: `{new_until}`", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])

@client.on(events.CallbackQuery(data=b"adm_vip_custom"))
async def cb_adm_vip_custom(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    _state(event.sender_id)["awaiting"] = "adm_vip_custom_days"
    await event.edit("✏️ **أرسل عدد الأيام:**\n\nأو /cancel للإلغاء.", buttons=[[Button.inline("❌ إلغاء", data=b"adm_cancel")]])

# ═══════════════════════════════════════════════════════════════════════════
# GITHUB UI
# ═══════════════════════════════════════════════════════════════════════════
async def render_github_home(event_or_uid, edit: bool = True):
    if hasattr(event_or_uid, "sender_id"):
        uid, chat_id = event_or_uid.sender_id, event_or_uid.chat_id
    else:
        uid = chat_id = event_or_uid
    if not await is_admin(uid):
        if hasattr(event_or_uid, "answer"):
            return await event_or_uid.answer("للمشرف فقط.", alert=True)
        return await client.send_message(chat_id, "🚫 للمشرف فقط.")
    acc = await info.get_active_github(uid)
    accounts = await info.list_github(uid)
    lines = ["📂 **لوحة GitHub (أدمن)**\n"]
    if acc:
        lines.append(f"👤 النشط: `{acc['login']}`")
        lines.append(f"🔢 الحسابات: {len(accounts)}")
        lines.append(f"💾 محفوظة في: `bot_info.txt`\n")
    else:
        lines.append("⚠️ لا حساب مرتبط.\n")
    buttons = []
    if acc:
        buttons.append([Button.inline("📁 مستودعاتي", data=b"gh_repos")])
        buttons.append([Button.inline("➕ إضافة حساب", data=b"gh_link"),
                        Button.inline("🔄 تبديل", data=b"gh_switch")])
        buttons.append([Button.inline("❌ فصل النشط", data=b"gh_unlink_active")])
        buttons.append([Button.inline("🔙 رجوع للأدمن", data=b"adm_menu")])
    else:
        buttons.append([Button.inline("➕ ربط GitHub", data=b"gh_link")])
        if accounts: buttons.append([Button.inline("🔄 تبديل", data=b"gh_switch")])
        buttons.append([Button.inline("🔙 رجوع للأدمن", data=b"adm_menu")])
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
    accounts = await info.list_github(uid)
    if not accounts: return await event.answer("لا حسابات.", alert=True)
    buttons = [[Button.inline(f"👤 {a['login']}", data=f"gh_use_{a['login']}".encode())] for a in accounts]
    buttons.append([Button.inline("🔙 رجوع", data=b"gh_menu")])
    await event.edit("🔄 **اختر الحساب:**", buttons=buttons)

@client.on(events.CallbackQuery(pattern=r"^gh_use_(.+)$"))
async def cb_gh_use(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    login = event.pattern_match.group(1).decode("utf-8")
    await info.set_active_github(event.sender_id, login)
    await event.answer("تم ✅")
    await render_github_home(event, edit=True)

@client.on(events.CallbackQuery(data=b"gh_unlink_active"))
async def cb_gh_unlink_active(event):
    if not await is_admin(event.sender_id):
        return await event.answer("للمشرف فقط.", alert=True)
    uid = event.sender_id
    acc = await info.get_active_github(uid)
    if not acc: return await event.answer("لا حساب نشط.", alert=True)
    await info.remove_github(uid, acc["login"])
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
        f"• رسالة نصية → تُحفظ\n• ملف (Document) → يُرفع\n\nأو /cancel للإلغاء.",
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
# BROADCAST HELPER
# ═══════════════════════════════════════════════════════════════════════════
async def _broadcast_to_all(admin_uid: int, event):
    users_all = list(info.users.values())
    total = len(users_all)
    sent = 0; failed = 0
    progress_msg = await event.reply(f"📢 جاري الإرسال... (0/{total})")
    for idx, u in enumerate(users_all, 1):
        uid = u.get("user_id")
        if not uid: continue
        try:
            if event.document:
                await client.send_file(uid, event.document, caption=event.raw_text or "")
            elif event.photo:
                await client.send_file(uid, event.photo, caption=event.raw_text or "")
            else:
                await client.send_message(uid, event.raw_text or "")
            sent += 1
        except Exception:
            failed += 1
        if idx % 10 == 0 or idx == total:
            try:
                await progress_msg.edit(f"📢 جاري الإرسال... ({idx}/{total})\n✅ نجح: {sent} | ❌ فشل: {failed}")
            except Exception:
                pass
        await asyncio.sleep(0.05)
    await progress_msg.edit(
        f"✅ **اكتمل الإرسال!**\n"
        f"📨 أُرسل إلى: **{sent}**\n"
        f"❌ فشل: **{failed}**\n"
        f"📊 الإجمالي: **{total}**",
        buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]],
    )

# ═══════════════════════════════════════════════════════════════════════════
# EDIT CONTENT + ADMIN INPUTS + TEXT + FILE + VIDEO HANDLERS
# ═══════════════════════════════════════════════════════════════════════════
async def _do_edit_content(event, content: str):
    uid = event.sender_id
    if not await is_admin(uid):
        return await event.reply("🚫 للمشرف فقط.")
    st = _state(uid)
    cf = st.pop("current_file", None)
    st.pop("awaiting", None)
    if not cf:
        return await event.reply("❌ انتهت صلاحية التعديل.")
    acc = await _require_active(uid)
    if not acc:
        return await event.reply("❌ اربط حساب GitHub أولاً.")
    gh = GitHubClient(acc["access_token"])
    owner, repo = cf["repo"].split("/", 1)
    try:
        await gh.put_file(owner, repo, cf["path"], content, f"Edit {cf['path']} via bot", sha=cf["sha"])
        await event.reply(
            f"✅ **تم تحديث الملف!**\n`{cf['repo']}/{cf['path']}`\n📦 {len(content)} حرف",
            buttons=[[Button.inline("📂 العودة", data=b"gh_back_to_dir"), Button.inline("🏠 الرئيسية", data=b"gh_menu")]],
        )
    except GitHubError as e:
        await event.reply(f"❌ فشل التحديث: {e}")

@client.on(events.NewMessage(func=lambda e: e.is_private and e.raw_text and not e.raw_text.startswith("/")))
async def on_text(event):
    uid = event.sender_id
    st = _state(uid)

    if st.get("awaiting") == "edit_content":
        return await _do_edit_content(event, event.raw_text)

    if st.get("awaiting") == "adm_broadcast_text":
        if not await is_admin(uid): return
        st.pop("awaiting", None)
        await _broadcast_to_all(uid, event)
        return

    if st.get("awaiting") == "cont_add_name":
        st["cont_name"] = event.raw_text.strip()
        st["awaiting"] = "cont_add_image"
        await event.reply(
            f"📦 الاسم: **{st['cont_name']}**\n\n"
            f"الآن أرسل **رابط صورة Docker** (مثال: `docker.io/ajndjd2/ahmed-vip1`)\n"
            f"أو اضغط التالي لاستخدام الافتراضية: `{Config.DEFAULT_IMAGE}`",
            buttons=[
                [Button.inline("⚡ استخدام الافتراضية", data=b"cont_use_default")],
                [Button.inline("❌ إلغاء", data=b"cont_back")],
            ],
        )
        return

    if st.get("awaiting") == "cont_add_image":
        image = event.raw_text.strip()
        name = st.pop("cont_name", "حاويتي")
        st.pop("awaiting", None)
        cid = _new_cid()
        await info.add_container(uid, cid, name, image)
        await event.reply(
            f"✅ **تمت إضافة الحاوية!**\n\n"
            f"📦 الاسم: **{name}**\n🐳 الصورة: `{image}`\n\n"
            f"يمكنك استخدامها عند إرسال رابط SSO.",
            buttons=[[Button.inline("📦 حاوياتي", data=b"containers_menu"),
                      Button.inline("🏠 الرئيسية", data=b"cont_back")]],
        )
        return

    if st.get("awaiting") == "auto_email":
        st["auto_email"] = event.raw_text.strip()
        st["awaiting"] = "auto_password"
        await event.reply(
            "🔑 أرسل **كلمة سر حساب Google** الآن.\n"
            "⚠️ سيتم حذف الرسالة فوراً بعد الاستلام.",
            buttons=[[Button.inline("❌ إلغاء", data=b"auto_cancel")]],
        )
        return

    if st.get("awaiting") == "auto_password":
        email = st.pop("auto_email", None)
        password = event.raw_text.strip()
        st.pop("awaiting", None)
        try:
            await event.delete()
        except Exception:
            pass
        if not email:
            return await event.reply("❌ انتهت الصلاحية.")
        await event.reply(f"⏳ جاري تسجيل الدخول بـ `{email}` ثم فتح المختبر...")
        asyncio.create_task(auto_deploy_with_credentials(event.sender_id, event.chat_id, email, password))
        return

    awaiting = st.get("awaiting")
    if awaiting in ("adm_ban_id", "adm_unban_id", "adm_vip_id", "adm_revoke_id"):
        txt = event.raw_text.strip()
        if not txt.isdigit():
            return await event.reply("❌ ID يجب أن يكون رقماً. أعد المحاولة أو /cancel")
        target = int(txt)
        st.pop("awaiting", None)
        if awaiting == "adm_ban_id":
            ok = await info.set_blocked(target, True)
            return await event.reply(f"🚫 {'تم حظر' if ok else 'غير موجود:'} `{target}`", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])
        if awaiting == "adm_unban_id":
            ok = await info.set_blocked(target, False)
            return await event.reply(f"✅ {'تم إلغاء حظر' if ok else 'غير موجود:'} `{target}`", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])
        if awaiting == "adm_vip_id":
            st["adm_target"] = target
            buttons = [
                [Button.inline("7 أيام", data=b"adm_vip_days_7"), Button.inline("30 يوم", data=b"adm_vip_days_30")],
                [Button.inline("90 يوم", data=b"adm_vip_days_90"), Button.inline("365 يوم", data=b"adm_vip_days_365")],
                [Button.inline("✏️ أيام مخصصة", data=b"adm_vip_custom"), Button.inline("❌ إلغاء", data=b"adm_cancel")],
            ]
            return await event.reply(f"⭐ اختر المدة لـ `{target}`:", buttons=buttons)
        if awaiting == "adm_revoke_id":
            ok = await info.revoke_vip(target)
            return await event.reply(f"❌ {'تم سحب VIP من' if ok else 'غير موجود:'} `{target}`", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])

    if awaiting == "adm_vip_custom_days":
        txt = event.raw_text.strip()
        if not txt.isdigit() or int(txt) <= 0:
            return await event.reply("❌ أرسل عدد أيام صحيحاً. أو /cancel")
        days = int(txt)
        target = st.pop("adm_target", None)
        st.pop("awaiting", None)
        if not target: return await event.reply("انتهت الصلاحية.")
        new_until = await info.grant_vip(target, days)
        if not new_until: return await event.reply(f"❌ `{target}` غير موجود.")
        try: await client.send_message(target, f"🎉 تم منحك VIP لمدة **{days} يوم**!\n⏳ ينتهي: `{new_until}`")
        except Exception: pass
        return await event.reply(f"✅ تم منح `{target}` VIP لمدة **{days} يوم**.\n⏳ ينتهي: `{new_until}`", buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]])

    raw_sso = event.raw_text.strip()
    sso = None
    for token in raw_sso.split():
        if extract_project_id(token):
            sso = token; break
    if not sso and ("skills.google" in raw_sso or "accounts.google.com" in raw_sso or "qwiklabs" in raw_sso):
        sso = raw_sso
    if not sso: return

    u = await event.get_sender()
    await info.upsert_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))

    access = await info.get_access(u.id)
    if access.get("is_blocked"):
        return await event.reply(blocked_message())
    if not access["has_access"]:
        return await event.reply(expired_message())

    if await info.has_active_task(u.id):
        return await event.reply("⏳ مهمة قيد المعالجة.")
    if await info.is_url_used(sso):
        return await event.reply(f"🚫 **الرابط مستخدم من قبل!**\n📦 `{extract_project_id(sso)}`")

    c = await info.list_containers(u.id)
    items = c.get("items", [])
    default = c.get("default")

    if not items and not default:
        image = Config.DEFAULT_IMAGE
        msg = await event.reply(f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n🐳 `{image}`\n⚡ البدء...")
        await info.add_task(u.id, event.chat_id, msg.id, sso, image=image)
        return

    if len(items) + (1 if default else 0) == 1:
        image = default["image"] if default else items[0]["image"]
        name = default["name"] if default else items[0]["name"]
        msg = await event.reply(f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n📦 {name}\n🐳 `{image}`\n⚡ البدء...")
        await info.add_task(u.id, event.chat_id, msg.id, sso, image=image)
        return

    st["pending_sso"] = sso
    st["awaiting"] = "choose_container"
    buttons = []
    if default:
        buttons.append([Button.inline(f"⭐ {default['name']} (افتراضية)", data=b"cont_choose_default")])
    for it in items:
        buttons.append([Button.inline(f"📦 {it['name']}", data=f"cont_choose_{it['cid']}".encode())])
    buttons.append([Button.inline("➕ حاوية جديدة", data=b"cont_add_from_sso")])
    buttons.append([Button.inline("❌ إلغاء", data=b"cont_cancel_sso")])
    await event.reply(
        f"📦 **اختر الحاوية للنشر**\n\n"
        f"🔗 المشروع: `{extract_project_id(sso)}`",
        buttons=buttons,
    )

@client.on(events.CallbackQuery(data=b"cont_use_default"))
async def cb_cont_use_default(event):
    uid = event.sender_id
    st = _state(uid)
    name = st.pop("cont_name", "حاويتي")
    st.pop("awaiting", None)
    cid = _new_cid()
    await info.add_container(uid, cid, name, Config.DEFAULT_IMAGE)
    await event.answer("✅ تمت الإضافة")
    await event.edit(
        f"✅ **تمت إضافة الحاوية!**\n\n"
        f"📦 الاسم: **{name}**\n🐳 الصورة: `{Config.DEFAULT_IMAGE}`",
        buttons=[[Button.inline("📦 حاوياتي", data=b"containers_menu"),
                  Button.inline("🏠 الرئيسية", data=b"cont_back")]],
    )

@client.on(events.CallbackQuery(data=b"cont_choose_default"))
async def cb_cont_choose_default(event):
    uid = event.sender_id
    st = _state(uid)
    sso = st.pop("pending_sso", None)
    st.pop("awaiting", None)
    if not sso:
        return await event.answer("انتهت الصلاحية.", alert=True)
    c = await info.list_containers(uid)
    default = c.get("default")
    if not default:
        return await event.answer("لا حاوية افتراضية.", alert=True)
    await event.answer("جاري...")
    try: await event.delete()
    except Exception: pass
    msg = await client.send_message(uid, f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n📦 {default['name']}\n🐳 `{default['image']}`\n⚡ البدء...")
    await info.add_task(uid, uid, msg.id, sso, image=default["image"])

@client.on(events.CallbackQuery(pattern=r"^cont_choose_(.+)$"))
async def cb_cont_choose(event):
    uid = event.sender_id
    cid = event.pattern_match.group(1).decode("utf-8")
    st = _state(uid)
    sso = st.pop("pending_sso", None)
    st.pop("awaiting", None)
    if not sso:
        return await event.answer("انتهت الصلاحية.", alert=True)
    it = await info.get_container_by_cid(uid, cid)
    if not it:
        return await event.answer("الحاوية غير موجودة.", alert=True)
    await event.answer("جاري...")
    try: await event.delete()
    except Exception: pass
    msg = await client.send_message(uid, f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n📦 {it['name']}\n🐳 `{it['image']}`\n⚡ البدء...")
    await info.add_task(uid, uid, msg.id, sso, image=it["image"])

@client.on(events.CallbackQuery(data=b"cont_add_from_sso"))
async def cb_cont_add_from_sso(event):
    uid = event.sender_id
    st = _state(uid)
    st["awaiting"] = "cont_add_name"
    await event.edit("➕ **إضافة حاوية جديدة**\n\nأرسل **اسم الحاوية** الآن.\n\nأو /cancel للإلغاء.")
    await event.answer()

@client.on(events.CallbackQuery(data=b"cont_cancel_sso"))
async def cb_cont_cancel_sso(event):
    uid = event.sender_id
    st = _state(uid)
    st.pop("pending_sso", None)
    st.pop("awaiting", None)
    await event.answer("أُلغي.")
    try: await event.delete()
    except Exception: pass

@client.on(events.CallbackQuery(data=b"auto_vless"))
async def cb_auto_vless(event):
    uid = event.sender_id
    if not await is_admin(uid):
        return await event.answer("هذه الميزة للأدمن فقط.", alert=True)
    _state(uid)["awaiting"] = "auto_email"
    await event.edit(
        "⚡ **إنشاء VLESS تلقائي**\n\n"
        "1️⃣ أرسل **إيميل حساب Google Skills** الخاص بك.\n"
        "2️⃣ ثم أرسل **كلمة السر**.\n"
        "3️⃣ سأدخل تلقائياً، أفتح المختبر، أستخرج SSO، وأنشر Cloud Run.\n\n"
        "⚠️ **تنبيه:** كلمة السر تُحذف فوراً بعد الاستلام.\n\n"
        "أو /cancel للإلغاء.",
        buttons=[[Button.inline("❌ إلغاء", data=b"auto_cancel")]],
    )

@client.on(events.CallbackQuery(data=b"auto_cancel"))
async def cb_auto_cancel(event):
    uid = event.sender_id
    _state(uid).pop("awaiting", None)
    _state(uid).pop("auto_email", None)
    await event.answer("أُلغي.")
    await cmd_start(event)

@client.on(events.NewMessage(func=lambda e: e.is_private and e.document))
async def on_file(event):
    uid = event.sender_id
    st = _state(uid)
    awaiting = st.get("awaiting")

    if awaiting in ("adm_video_vless_video", "adm_video_sso_video"):
        if not await is_admin(uid): return
        key = "vless_video" if awaiting == "adm_video_vless_video" else "sso_video"
        st.pop("awaiting", None)
        doc = event.document
        if not doc:
            return await event.reply("❌ لم يتم استلام ملف.")
        try:
            doc_id = str(doc.id)
            access_hash = str(getattr(doc, "access_hash", 0))
            if not access_hash or access_hash == "0":
                return await event.reply("❌ access_hash مفقود. أعد إرسال الفيديو كـ Video وليس Document.")
            title = "شرح تركيب VLESS على VPN" if key == "vless_video" else "شرح الحصول على رابط SSO"
            await info.set_button(key, doc_id=doc_id, access_hash=access_hash, title=title, description="")
            await event.reply(
                f"✅ **تم حفظ الفيديو بنجاح!**\n"
                f"🆔 `{doc_id}`\n"
                f"🎬 العنوان: **{title}**\n\n"
                f"سيظهر للمستخدمين عند الضغط على الزر المناسب.",
                buttons=[[Button.inline("🧩 قائمة أزرار", data=b"adm_buttons"),
                          Button.inline("🔙 رجوع", data=b"adm_menu")]],
            )
        except Exception as e:
            await event.reply(f"❌ فشل حفظ الفيديو: {e}")
        return

    if awaiting == "adm_broadcast_text":
        if not await is_admin(uid): return
        st.pop("awaiting", None)
        await _broadcast_to_all(uid, event)
        return

    if awaiting == "adm_info_file":
        if not await is_admin(uid): return
        st.pop("awaiting", None)
        try:
            raw = await event.download_media(bytes)
            text = raw.decode("utf-8", errors="replace")
        except Exception as e:
            return await event.reply(f"❌ فشل تحميل الملف: {e}")
        if "=== USERS ===" not in text and "=== GITHUB ===" not in text:
            return await event.reply("❌ الملف غير صالح.")
        tmp_path = Config.INFO_FILE + ".import"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(text)
            stats = await info.import_from_file(tmp_path)
            try: os.remove(tmp_path)
            except Exception: pass
            await event.reply(
                f"✅ **تم الاستيراد!**\n"
                f"👥 المستخدمين: {stats['users']}\n"
                f"🔗 GitHub: {stats['github']}\n"
                f"📋 المهام: {stats['tasks']}\n"
                f"🔗 روابط: {stats['used_urls']}\n"
                f"🤝 إحالات: {stats['referrals']}\n"
                f"🎬 فيديوهات: {stats['buttons']}\n"
                f"📦 حاويات: {stats['containers']}",
                buttons=[[Button.inline("🔙 رجوع", data=b"adm_menu")]],
            )
        except Exception as e:
            await event.reply(f"❌ فشل الاستيراد: {e}")
        return

    if awaiting == "edit_content":
        if not await is_admin(uid): return
        cf = st.get("current_file")
        if not cf: return await event.reply("❌ لا يوجد ملف هدف محدد.")
        file_size = event.document.size if event.document else 0
        if file_size > 1024 * 1024:
            st.pop("awaiting", None); st.pop("current_file", None)
            return await event.reply(f"❌ الملف كبير جداً ({file_size // 1024} KB). حد 1MB.")
        try:
            raw = await event.download_media(bytes)
            content = raw.decode("utf-8", errors="replace")
        except Exception as e:
            return await event.reply(f"❌ فشل تحميل الملف: {e}")
        await event.reply(f"📥 استُلم ({len(content)} حرف). جاري الرفع...")
        await _do_edit_content(event, content)
        return

    try:
        raw = await event.download_media(bytes)
        text = raw.decode("utf-8", errors="replace").strip()
    except Exception as e:
        return await event.reply(f"❌ فشل تحميل الملف: {e}")

    sso = None
    for token in text.split():
        if extract_project_id(token):
            sso = token; break
    if not sso and ("skills.google" in text or "accounts.google.com" in text or "qwiklabs" in text):
        sso = text.strip().splitlines()[0].strip()
    if not sso:
        return

    u = await event.get_sender()
    await info.upsert_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))

    access = await info.get_access(u.id)
    if access.get("is_blocked"):
        return await event.reply(blocked_message())
    if not access["has_access"]:
        return await event.reply(expired_message())

    if await info.has_active_task(u.id):
        return await event.reply("⏳ مهمة قيد المعالجة.")
    if await info.is_url_used(sso):
        return await event.reply(f"🚫 **الرابط مستخدم من قبل!**\n📦 `{extract_project_id(sso)}`")

    c = await info.list_containers(u.id)
    items = c.get("items", [])
    default = c.get("default")
    if not items and not default:
        image = Config.DEFAULT_IMAGE
        msg = await event.reply(f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n🐳 `{image}`\n⚡ البدء...")
        await info.add_task(u.id, event.chat_id, msg.id, sso, image=image)
        return
    if len(items) + (1 if default else 0) == 1:
        image = default["image"] if default else items[0]["image"]
        name = default["name"] if default else items[0]["name"]
        msg = await event.reply(f"✅ استُلم! 📦 `{extract_project_id(sso)}`\n📦 {name}\n🐳 `{image}`\n⚡ البدء...")
        await info.add_task(u.id, event.chat_id, msg.id, sso, image=image)
        return

    st["pending_sso"] = sso
    st["awaiting"] = "choose_container"
    buttons = []
    if default:
        buttons.append([Button.inline(f"⭐ {default['name']} (افتراضية)", data=b"cont_choose_default")])
    for it in items:
        buttons.append([Button.inline(f"📦 {it['name']}", data=f"cont_choose_{it['cid']}".encode())])
    buttons.append([Button.inline("➕ حاوية جديدة", data=b"cont_add_from_sso")])
    buttons.append([Button.inline("❌ إلغاء", data=b"cont_cancel_sso")])
    await event.reply(
        f"📦 **اختر الحاوية للنشر**\n\n"
        f"🔗 المشروع: `{extract_project_id(sso)}`",
        buttons=buttons,
    )

@client.on(events.NewMessage(func=lambda e: e.is_private and e.video))
async def on_video(event):
    uid = event.sender_id
    st = _state(uid)
    awaiting = st.get("awaiting")
    if awaiting in ("adm_video_vless_video", "adm_video_sso_video"):
        if not await is_admin(uid): return
        key = "vless_video" if awaiting == "adm_video_vless_video" else "sso_video"
        st.pop("awaiting", None)
        vid = event.video
        try:
            doc_id = str(vid.id)
            access_hash = str(getattr(vid, "access_hash", 0))
            if not access_hash or access_hash == "0":
                return await event.reply("❌ access_hash مفقود.")
            title = "شرح تركيب VLESS على VPN" if key == "vless_video" else "شرح الحصول على رابط SSO"
            await info.set_button(key, doc_id=doc_id, access_hash=access_hash, title=title, description="")
            await event.reply(
                f"✅ **تم حفظ الفيديو بنجاح!**\n"
                f"🆔 `{doc_id}`\n"
                f"🎬 العنوان: **{title}**\n\n"
                f"سيظهر للمستخدمين عند الضغط على الزر المناسب.",
                buttons=[[Button.inline("🧩 قائمة أزرار", data=b"adm_buttons"),
                          Button.inline("🔙 رجوع", data=b"adm_menu")]],
            )
        except Exception as e:
            await event.reply(f"❌ فشل حفظ الفيديو: {e}")

@client.on(events.NewMessage(func=lambda e: e.is_private and e.photo))
async def on_photo(event):
    uid = event.sender_id
    st = _state(uid)
    if st.get("awaiting") == "adm_broadcast_text":
        if not await is_admin(uid): return
        st.pop("awaiting", None)
        await _broadcast_to_all(uid, event)

# ═══════════════════════════════════════════════════════════════════════════
# /start, /cancel, /tutorials, /containers
# ═══════════════════════════════════════════════════════════════════════════
@client.on(events.NewMessage(pattern=r"^/start(?: (.+))?$"))
async def cmd_start(event):
    payload = (event.pattern_match.group(1) or "").strip()
    u = await event.get_sender()
    is_new = await info.upsert_user(u.id, getattr(u, "username", None), getattr(u, "first_name", None))

    inviter_uid = _parse_ref_payload(payload) if payload else None
    if inviter_uid and inviter_uid != u.id:
        await _apply_referral(u.id, inviter_uid)

    access = await info.get_access(u.id)
    if access.get("is_blocked"):
        return await event.respond(blocked_message())

    admin = await is_admin(u.id)
    buttons = []
    if admin:
        buttons.append([Button.inline("👑 لوحة الأدمن", data=b"adm_menu")])
        buttons.append([Button.inline("⚡ إنشاء VLESS تلقائي", data=b"auto_vless")])
    buttons.append([Button.inline("📦 حاوياتي", data=b"containers_menu")])
    buttons.append([Button.inline("📚 شروحات استخدام البوت", data=b"tutorials_menu")])
    buttons.append([Button.inline("🔗 رابط دعوتي", data=b"ref_link")])

    if not access["has_access"] and not admin:
        await event.respond(expired_message(), buttons=buttons)
        return

    welcome_extra = f"\n🎁 **حصلت على تجربة مجانية لمدة {Config.TRIAL_DAYS} أيام!**\n" if is_new else ""
    c = await info.list_containers(u.id)
    default = c.get("default")
    default_image = default["image"] if default else Config.DEFAULT_IMAGE

    await event.respond(
        f"✨ **أهلاً بك {u.first_name or 'صديقي'}!** ✨\n"
        f"{welcome_extra}\n"
        f"📌 **طريقة الاستخدام:**\n"
        f"1️⃣ افتح رابط المختبر التالي:\n"
        f"🔗 [اضغط هنا لفتح Lab]({Config.LAB_URL})\n\n"
        f"⏱ **مدة المختبر:** {Config.LAB_DURATION}\n"
        f"🌍 **الدولة:** {Config.LAB_COUNTRY}\n\n"
        f"2️⃣ ادخل إلى المختبر واستخرج رابط **SSO**\n"
        f"3️⃣ أرسل رابط SSO هنا (نصاً أو كملف .txt) وسأقوم بالنشر تلقائياً 🚀\n\n"
        f"🐳 **الحاوية الافتراضية:** `{default_image}`\n\n"
        f"🎁 **ادعُ أصدقاءك** عبر زر «رابط دعوتي» واحصل على **+{Config.REFERRAL_HOURS} ساعات** لكل صديق ينضم.\n\n"
        f"📚 **شروحات الفيديو** متاحة في زر «شروحات استخدام البوت».\n\n"
        f"💡 **ملاحظة:** الرابط صالح مرة واحدة فقط.",
        buttons=buttons,
        link_preview=False,
    )

@client.on(events.NewMessage(pattern=r"^/tutorials$"))
async def cmd_tutorials(event):
    await _render_tutorials(event, edit=False)

@client.on(events.NewMessage(pattern=r"^/containers$"))
async def cmd_containers(event):
    await render_containers_menu(event, edit=False)

@client.on(events.CallbackQuery(data=b"ref_link"))
async def cb_ref_link(event):
    uid = event.sender_id
    link = _referral_link(uid)
    invites = await info.count_invites_by(uid)
    access = await info.get_access(uid)
    extra = ""
    if access.get("vip_until"):
        try:
            dt = datetime.fromisoformat(access["vip_until"])
            left = dt - datetime.utcnow()
            if left.total_seconds() > 0:
                days = left.days
                hours = left.seconds // 3600
                mins = (left.seconds % 3600) // 60
                extra = f"\n⏳ **رصيدك المتبقي:** {days}ي {hours}س {mins}د"
        except Exception:
            pass
    await event.answer()
    await event.edit(
        f"🔗 **رابط دعوتك**\n\n"
        f"`{link}`\n\n"
        f"🎁 كل صديق ينضم عبر رابطك يحصل على **+{Config.REFERRAL_HOURS} ساعات** لك وله.\n"
        f"👥 **عدد إحالاتك:** {invites}\n"
        f"🎁 **الوقت المكتسب:** {invites * Config.REFERRAL_HOURS} ساعة"
        f"{extra}\n\n"
        f"📤 شارك الرابط مع أصدقائك!",
        buttons=[
            [Button.url("📤 مشاركة", f"https://t.me/share/url?url={urllib.parse.quote(link)}")],
            [Button.inline("🔙 رجوع", data=b"ref_back")],
        ],
    )

@client.on(events.CallbackQuery(data=b"ref_back"))
async def cb_ref_back(event):
    await event.answer()
    try: await event.delete()
    except Exception: pass
    await cmd_start(event)

@client.on(events.NewMessage(pattern=r"^/cancel$"))
async def cmd_cancel(event):
    st = _state(event.sender_id)
    st.pop("awaiting", None)
    st.pop("current_file", None)
    st.pop("adm_target", None)
    st.pop("pending_sso", None)
    st.pop("cont_name", None)
    st.pop("auto_email", None)
    if await is_admin(event.sender_id):
        await event.reply("أُلغي.", buttons=[[Button.inline("👑 لوحة الأدمن", data=b"adm_menu")]])
    else:
        await event.reply("أُلغي.")

@client.on(events.CallbackQuery(pattern=r"^cancel_(\d+)$"))
async def on_cancel_button(event):
    await info.update_task(int(event.pattern_match.group(1)), status="cancelled")
    await event.edit("🛑 أُرسل الإلغاء...", buttons=None)

# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
async def main():
    global info, _bot_username
    Config.ensure_dirs()
    info = BotInfoStore(Config.INFO_FILE)
    await info.recover_stuck_tasks()
    start_health_server()
    await client.start(bot_token=Config.BOT_TOKEN)
    try:
        me = await client.get_me()
        if me and getattr(me, "username", None):
            _bot_username = me.username
    except Exception:
        pass
    logger.info("✅ Bot online")
    logger.info(f"💾 Info file: {Config.INFO_FILE}")
    logger.info(f"👥 Users: {len(info.users)} | 🔗 GitHub: {sum(len(v) for v in info.github.values())} | 📋 Tasks: {len(info.tasks)} | 🤝 Refs: {len(info.referrals)} | 🎬 Videos: {len(info.buttons)} | 📦 Containers: {len(info.containers)}")
    logger.info(f"👑 ADMIN_IDS = {Config.ADMIN_IDS}")
    logger.info(f"🎁 Referral hours = {Config.REFERRAL_HOURS} | 🐳 Default image = {Config.DEFAULT_IMAGE}")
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
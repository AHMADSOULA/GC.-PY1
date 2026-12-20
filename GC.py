​⚡ 𝘋𝘢𝘳𝘬 𝘕𝘦𝘵 𝘋𝘦𝘷𝘦𝘭𝘰𝘱𝘦𝘳 ⚡:
def __init__(self, page, chat_id: int, project_id: str, task_id: int, msg_id: int):
        self.page, self.chat_id, self.project_id = page, chat_id, project_id
        self.task_id, self.msg_id, self.authuser = task_id, msg_id, "0"
        self.last_update = 0

    async def check_cancel(self):
        status = await db.get_task_status(self.task_id)
        if status == "cancelled":
            raise TaskCancelledError("تم إلغاء العملية بواسطة المستخدم.")

    async def update_status(self, text: str, take_screenshot: bool = True, buttons=None):
        await self.check_cancel()
        if not self.msg_id: return
        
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
                try: await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
                except: pass
        else:
            try: await client.edit_message(self.chat_id, self.msg_id, text, buttons=buttons)
            except: pass
        self.last_update = time.time()

    async def verify_page(self, expected_keywords: list, step_name: str):
        """فحص ذكي: يتأكد أننا في الصفحة الصحيحة ولسنا عالقين في صفحة خطأ"""
        url = self.page.url.lower()
        content = (await self.page.content()).lower()

        # 1. فحص إذا كنا في صفحة تسجيل دخول جوجل
        if "accounts.google.com" in url:
            if "couldn't find your google account" in content or "تعذر العثور على حسابك" in content:
                raise AccountError("الحساب غير موجود أو تم حذفه من Qwiklabs.")
            if "verify it's you" in content or "2-step verification" in content:
                raise GoogleVerifyError("جوجل تطلب التحقق من الهوية (Verify it's you).")
            raise AccountError("توقف البوت عند واجهة Google Sign in. الرابط منتهي أو الحساب به مشكلة.")

        # 2. فحص إذا كنا في الصفحة المتوقعة
        if not any(k in url or k in content for k in expected_keywords):
            raise PageMismatchError(f"البوت ليس في صفحة ({step_name}) المتوقعة. قد يكون الرابط انتهت صلاحيته.")

# ═══════════════════════════════════════════════════════════════════════════
# SSO STEPS (Strict Checking)
# ═══════════════════════════════════════════════════════════════════════════
async def step1_welcome_screen(flow: FlowContext):
    await flow.update_status("⏳ **[1/9] جاري فتح الرابط والتحقق...**")
    await flow.page.wait_for_timeout(3000)
    # نتأكد أننا في صفحة Qwiklabs أو Cloud
    await flow.verify_page(["cloudskillsboost", "console.cloud.google.com"], "الترحيب")
    
    await flow.update_status("👋 **[2/9] جاري تجاوز شاشة الترحيب...**")
    await flow.page.wait_for_timeout(10000)
    await flow.page.keyboard.press("Enter")
    try:
        btn = flow.page.locator("text='I understand'")
        if await btn.is_visible(timeout=3000): await btn.click()
    except: pass

async def step2_tos_and_country(flow: FlowContext):
    await flow.update_status("📜 **[3/9] جاري قبول الشروط والأحكام...**")
    await flow.page.wait_for_timeout(15000)
    
    # نتأكد أننا في صفحة الشروط
    try:
        agree = flow.page.get_by_role("button", name=re.compile("Agree and continue", re.I))
        await agree.wait_for(state="visible", timeout=10000)
        boxes = flow.page.get_by_role("checkbox")
        await boxes.nth(0).click()
        await asyncio.sleep(1)
        if await boxes.count() > 1: await boxes.nth(1).click()
        await agree.click()
        await flow.page.wait_for_load_state("networkidle", timeout=60000)
        await flow.page.

wait_for_timeout(6000)
    except Exception: 
        pass

async def step3_enable_api(flow: FlowContext):
    await flow.update_status(f"🔌 **[4/9] جاري فحص Cloud Run API...**\n📦 `{flow.project_id}`")
    url = f"https://console.cloud.google.com/apis/library/run.googleapis.com?project={flow.project_id}"
    await flow.page.goto(url, wait_until="networkidle", timeout=90000)
    await flow.page.wait_for_timeout(15000)
    
    # نتأكد أننا في صفحة API
    await flow.verify_page(["run.googleapis.com", "cloud console"], "تفعيل API")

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

    await flow.verify_page(["cloud run", "container image url"], "إنشاء الخدمة")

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
        except (AccountError, GoogleVerifyError, TaskCancelledError, PageMismatchError) as e: 
            raise e # لا نعيد المحاولة في هذه الأخطاء، نوقف العملية فوراً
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
    temp_dir, context, flow = None, None, None

    if not project:
        await client.edit_message(chat_id, msg_id, "❌ الرابط لا يحتوي على Project ID.")
        await db.update_task(tid, status="failed", error="no_project_id")
        return

    await db.update_task(tid, project_id=project)

    try:
        # ═══ استخدام تقنية ملفك الأصلي (launch_persistent_context) ═══
        temp_dir = tempfile.mkdtemp()
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=temp_dir,
                # تم إزالة channel='chrome' لأن Railway لا يدعمه
                headless=Config.HEADLESS,
                args=[
                    '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage',
                    '--disable-blink-features=AutomationControlled', '--disable-infobars',
                    '--window-size=1920,1080'
                ],
                viewport={'width': 1920, 'height': 1080},
                locale='en-US'
            )
            
            page = context.pages[0] if context.pages else await context.new_page()
            flow = FlowContext(page, chat_id, project, tid, msg_id)

            await flow.update_status("⏳ **جاري تحضير المتصفح...**")
            await asyncio.sleep(5) 
            
            await page.goto(task["sso_url"], wait_until="networkidle", timeout=90000)
            await asyncio.sleep(3) 
            
            await retry_step(flow, "welcome", step1_welcome_screen)
            await retry_step(flow, "tos", step2_tos_and_country)
            await retry_step(flow, "enable_api", step3_enable_api)
            await retry_step(flow, "create_run", step4_create_cloud_run)
            deploy_url = await retry_step(flow, "get_url", step5_get_deployed_url)

            domain = extract_domain_from_service_url(deploy_url)
            
            await flow.update_status(f"✅ **[9/9] تم النشر بنجاح!**\n\n🌐 `{domain}`\n\n⏳ جاري إرسال الملفات...", buttons=[])
            await send_outputs(chat_id, domain)
            await db.update_task(tid, status="done", deploy_url=deploy_url, finished_at=datetime.utcnow().isoformat())
    
    except TaskCancelledError:
        logger.info(f"Task #{tid} was cancelled.")
        if flow: await flow.update_status("🛑 **تم إلغاء العملية.**", take_screenshot=False, buttons=[])
    
    except PageMismatchError as pme:
        logger.warning(f"Task #{tid} page mismatch: {pme}")
        if flow: await flow.update_status(f"🚫 **الرابط انتهت صلاحيته أو غير صالح:**\n\n{str(pme)}", buttons=[])
        await db.update_task(tid, status="failed", error="page_mismatch", finished_at=datetime.utcnow().isoformat())

    except GoogleVerifyError as gve:
        logger.warning(f"Task #{tid} hit Google Verify wall.")
        btn = [[Button.inline("🔁 إعادة المحاولة (مسح الجلسة)", data=f"retry_{tid}".encode())]]
        if flow: await flow.update_status(f"🚫 **حماية جوجل (Verify it's you):**\n\n{str(gve)}", buttons=btn)
        await db.update_task(tid, status="failed", error="google_verify", finished_at=datetime.utcnow().isoformat())
    
    except AccountError as ae:
        logger.error(f"Account issue: {ae}")
        if flow: await flow.update_status(f"🚫 **فشل الدخول:**\n\n{str(ae)}", buttons=[])
        await db.update_task(tid, status="failed", error=str(ae), finished_at=datetime.utcnow().isoformat())
    except Exception as e:
        logger.exception(f"Task #{tid} failed")
        if flow: await flow.

update_status(f"❌ **فشل البوت:**\n\n`{str(e)[:400]}`", buttons=[])
        await db.update_task(tid, status="failed", error=str(e)[:1000], finished_at=datetime.utcnow().isoformat())
    finally:
        if context:
            try: await context.close()
            except: pass
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
            logger.info(f"🗑️ تم حذف مجلد الجلسة المؤقت لتفريغ الذاكرة.")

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

@client.on(events.CallbackQuery(pattern=r"^cancel_(\d+)$"))
async def on_cancel_button(event):
    tid = int(event.pattern_match.group(1))
    await db.update_task(tid, status="cancelled")
    await event.edit("🛑 **تم إرسال أمر الإلغاء. سيتم إغلاق المتصفح وتوقف العملية فوراً...**", buttons=None)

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
        try: await client.disconnect()
        except: pass

if name == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
    except Exception: traceback.print_exc()
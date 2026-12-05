مشروع GC_RAILWAY - نسخة آمنة للنشر على Railway

محتويات المشروع:
- GC.py: بوت Telegram بسيط يعمل باستخدام Telethon.
- requirements.txt: المكتبات المطلوبة.
- Dockerfile: إعداد بناء وتشغيل Railway.
- railway.json: إعدادات النشر وإعادة التشغيل.

طريقة النشر:
1) أنشئ مستودع GitHub جديداً وارفع محتويات هذا المجلد.
2) افتح Railway ثم اختر New Project > Deploy from GitHub Repo.
3) اختر المستودع وانتظر انتهاء البناء.
4) افتح Variables في Railway وأضف:
   API_ID
   API_HASH
   BOT_TOKEN
   SESSION_NAME (اختياري، القيمة المقترحة gc_railway_bot)
5) أعد تشغيل الخدمة، ثم افتح البوت في Telegram وأرسل /start.

مهم:
- لا تضع المفاتيح أو التوكنات داخل GC.py أو GitHub.
- التوكن وبيانات API التي كانت مكتوبة في الملف الأصلي أصبحت مكشوفة:
  ألغِ Bot Token القديم من BotFather وأنشئ توكناً جديداً.
  وغيّر/أعد إصدار API Hash إذا كانت المنصة التي أخذته منها تتيح ذلك.
- هذه النسخة لا تعالج روابط SSO، ولا تطلب كلمات مرور أو OTP،
  ولا تنشئ خدمات Cloud Run أو ملفات بروكسي.
- Railway يشغّل هذه النسخة كعملية بوت مستمرة؛ لا تحتاج إلى منفذ HTTP.

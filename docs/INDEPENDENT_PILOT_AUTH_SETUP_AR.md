# إعداد مصادقة بوابة RootPulse التجريبية المستقلة

## ما الذي أضيف؟

أضيفت بوابة متوافقة مع مسارات عميل Android Integration AAR:
- تسجيل دخول مالك واحد فقط، دون تسجيل عام أو إنشاء حسابات ذاتية.
- إصدار Bearer access token قصير العمر (30 دقيقة).
- التحقق من التوقيع HMAC-SHA256 وانتهاء الصلاحية والجهة والجمهور والنطاق.
- حماية محاولات الدخول الفاشلة بحد محلي قدره 5 محاولات لكل عنوان عميل خلال 15 دقيقة.
- تمرير طلبات البوابة إلى وظائف RootPulse نفسها؛ لا يوجد محرك علمي ثانٍ ولا نسخ للمنطق.
- يقبل الخادم إما رمز الخدمة server-to-server أو رمز pilot قصير العمر. لا يرسل التطبيق رمز الخدمة.

المسارات التجريبية تبدأ بـ `/api/rootpulse/v1`، ومنها:
- `POST /auth/token`
- `GET /data-sources`
- `POST /plots/validate`
- `POST /agronomy/farm-evidence/evaluate`
- بقية مسارات AAR الموثقة في `android/rootpulse-integration/README.md`.

## إعداد Render

بعد نشر النسخة التي تتضمن هذا التغيير، اضبط Environment Variables:

| المتغير | القيمة |
|---|---|
| `ROOTPULSE_PILOT_AUTH_ENABLED` | `true` |
| `ROOTPULSE_PILOT_USERNAME` | اسم مستخدم تختاره أنت، مثل `pilot-owner` |
| `ROOTPULSE_PILOT_PASSWORD_HASH` | ناتج أداة توليد الهاش أدناه، وليس كلمة المرور نفسها |
| `ROOTPULSE_PILOT_JWT_SECRET` | سر عشوائي طويل لا يقل عن 32 بايت |

اترك `ROOTPULSE_API_TOKEN` كما أنشأته خدمة الاستضافة. لا تضع هذا السر في Android أو ترسله في المحادثة.

### توليد كلمة مرور آمنة

من مجلد `backend/chirps` في نسخة المستودع المحلية شغّل:

```bash
python scripts/generate_pilot_password_hash.py
```

اكتب كلمة مرور لا تقل عن 12 حرفاً. ستطبع الأداة hash فقط؛ انسخه إلى `ROOTPULSE_PILOT_PASSWORD_HASH`. لا تضع كلمة المرور في Git أو ملفات المشروع.

أنشئ `ROOTPULSE_PILOT_JWT_SECRET` باستخدام مولد أسرار موثوق أو أمر محلي مثل:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

ضع الناتج مباشرة في لوحة Render. لا ترسله إلى ChatGPT أو GitHub source.

## اختبار تسجيل الدخول

بعد حفظ المتغيرات وإعادة نشر الخدمة:

```bash
curl -X POST "https://YOUR-SERVICE.onrender.com/api/rootpulse/v1/auth/token" \
  -H "Content-Type: application/json" \
  -d '{"username":"YOUR-PILOT-USERNAME","password":"YOUR-PILOT-PASSWORD"}'
```

الاستجابة الناجحة تحتوي `access_token` و`token_type=Bearer` و`expires_in=1800`. احتفظ بالرمز داخل التطبيق فقط، ولا تشاركه.

ثم اختبر:

```bash
curl "https://YOUR-SERVICE.onrender.com/api/rootpulse/v1/data-sources" \
  -H "Authorization: Bearer YOUR-SHORT-LIVED-ACCESS-TOKEN"
```

لا تنشر الأمر مع كلمة المرور أو الرمز في تذكرة أو سجل عام.

## حدود النسخة التجريبية

- حساب واحد مهيأ من إعدادات الخادم؛ لا توجد إدارة مستخدمين أو استعادة كلمة مرور أو تعدد مستأجرين.
- صلاحية الرمز 30 دقيقة؛ عند انتهائه يسجل المستخدم الدخول مجدداً.
- تحديد المحاولات الفاشلة داخل ذاكرة عملية API، لذلك هو حماية مناسبة لتجربة خاصة بخادم واحد، وليس بديلاً عن WAF أو rate limiter موزع في الإنتاج متعدد النسخ.
- لا يوجد إلغاء فوري للرمز قبل انتهاء صلاحيته؛ تدوير `ROOTPULSE_PILOT_JWT_SECRET` يبطل كل الرموز الحالية.
- هذا التغيير لا يضيف تخزيناً سحابياً دائماً للمزارع أو القطع أو نتائج التحليل. تظل المزارع محفوظة محلياً في SQLite داخل تطبيق Android، وتظل نتائج API طلبات stateless حتى إضافة persistence منفصلة.
- لا يزال تطبيق Android المرجعي يحتاج إلى شاشة تسجيل الدخول وربط AAR/العميل بالجلسة وعرض نتيجة تقييم المزرعة؛ هذا جزء لاحق من تكامل التطبيق، وليس منجزاً بمجرد إضافة مسارات الخادم.
- لا يفعّل التوصيات الزراعية تلقائياً ولا يغير حواجز الدليل العلمي.

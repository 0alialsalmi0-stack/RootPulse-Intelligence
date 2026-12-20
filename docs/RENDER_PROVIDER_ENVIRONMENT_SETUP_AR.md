# إعداد متغيرات مزودي البيانات لخادم RootPulse

هذا الدليل يحدد الحسابات والمتغيرات الفعلية التي يقرأها الكود. لا تنشئ كل الحسابات عشوائياً؛ جهّز فقط ما تريد تفعيله في تجربة المزرعة.

## المتغيرات الأساسية

| متغير Render | الغرض | هل هو مطلوب؟ |
|---|---|---|
| `ROOTPULSE_API_TOKEN` | رمز خدمة API الداخلي | يولده Render تلقائياً من Blueprint |
| `ROOTPULSE_PILOT_AUTH_ENABLED` | تشغيل تسجيل دخول التجربة | اضبطه `true` بعد إعداد بيانات الحساب |
| `ROOTPULSE_PILOT_USERNAME` | اسم حساب التجربة الواحد | مطلوب للتطبيق المتصل |
| `ROOTPULSE_PILOT_PASSWORD_HASH` | PBKDF2 hash لكلمة مرور التجربة | مطلوب للتطبيق المتصل |
| `ROOTPULSE_PILOT_JWT_SECRET` | توقيع جلسات المستخدم قصيرة العمر | مطلوب للتطبيق المتصل |
| `ROOTPULSE_PROVIDER_CACHE_DATABASE_URL` | PostgreSQL مشترك لذاكرة مزودي البيانات | اختياري في أول تجربة، موصى به لاختبار المشاركة |

## NASA SMAP وGPM

- أنشئ حساباً مجانياً في [NASA Earthdata Login](https://urs.earthdata.nasa.gov/).
- أنشئ/استخرج access token وفق تعليمات Earthdata، وتأكد من أن الحساب مخوّل للوصول إلى المستودع/DAAC المطلوب.
- أدخل الرمز في Render باسم `ROOTPULSE_EARTHDATA_TOKEN`.
- لا تضعه في Android أو GitHub أو المحادثة.

غياب الرمز يجعل مسارات Harmony المصادقة غير متاحة؛ لا يسبب ذلك اختلاق قيم بديلة.

## Copernicus Data Space — Sentinel وSWI

أنشئ حساباً في [Copernicus Data Space Ecosystem](https://dataspace.copernicus.eu/) ثم جهز OAuth client وفق وثائق [CDSE](https://documentation.dataspace.copernicus.eu/).

أدخل في Render:
- `ROOTPULSE_CDSE_CLIENT_ID`
- `ROOTPULSE_CDSE_CLIENT_SECRET`

وقد تحتاج مسارات تنزيل الأصول المباشرة إلى:
- `CDSE_USERNAME`
- `CDSE_PASSWORD`

كل هذه القيم أسرار خادمية. لا تضفها إلى APK.

### معايرة انعكاس Sentinel-2

`ROOTPULSE_S2_REFLECTANCE_METADATA_JSON` اختياري فقط عندما لا يوفر أصل المشهد/بيانات STAC معاملات scale/offset اللازمة. لا تضع قيم مثال عامة؛ يجب استخراج معاملات كل منتج من metadata الفعلية، وإلا يظل المعالج يرفض التخمين.

## FAO WaPOR v3

WaPOR كتالوج عام ولا يحتاج حساباً في هذا المسار. لكن يلزم اختيار mapset ذي دلالة صحيحة:

- `ROOTPULSE_WAPOR_MAPSET_CODE=L1-RSM-D` أو `L2-RSM-D` بعد اختيار المنتج المطلوب.
- `ROOTPULSE_WAPOR_RASTER_CODE` اختياري. إذا تركته فارغاً، يختار الموصل أحدث raster مكتمل الفترة الزمنية التي تنتهي في أو قبل تاريخ التقييم؛ لا يستخدم raster يغطي أياماً بعد تاريخ التقييم.
- يتضمن مفتاح cache تاريخ التقييم واختيار latest، وتبقى مدة cache ست ساعات. إذا كان raster صريحاً وينتهي بعد تاريخ التقييم، يرفضه الموصل.
- لا تخلط L1 وL2، ولا تفسر RSM كمحتوى مائي حجمي أو قياس مباشر لرطوبة الجذور.

إذا لم يحدد mapset، يعرض المصدر `CATALOGUE_AVAILABLE_SELECTION_REQUIRED` ولا يخترع المنتج تلقائياً.

## Open-Meteo

Blueprint يضبط `ROOTPULSE_OPEN_METEO_ACCESS_MODE=NON_COMMERCIAL`. لا تضف API key أو خطة مدفوعة إلا إذا تغيرت سياسة الوصول أو متطلبات الاستخدام؛ راعِ شروط الاستخدام غير التجاري.

## ترتيب الإعداد المقترح

1. انشر خدمة Render أولاً واختبر `/healthz`.
2. فعّل حساب التجربة `ROOTPULSE_PILOT_*` لتوصيل Android.
3. أضف Earthdata token إذا أردت SMAP/GPM المصادق عليه.
4. أضف CDSE OAuth client واسم المستخدم/كلمة المرور إذا أردت Sentinel/SWI.
5. اختر WaPOR mapset واحداً؛ اترك raster code فارغاً لاختيار أحدث raster تلقائياً.
6. أنشئ Neon وأضف PostgreSQL DSN إذا أردت اختبار cache مشتركاً بين عمليات/نسخ Backend.

## ما الذي لا تخزنه هذه القاعدة؟

`ROOTPULSE_PROVIDER_CACHE_DATABASE_URL` مخصص لذاكرة استجابات مزودي البيانات. لا يخزن حسابات المستخدمين أو المزارع والقطع أو سجل التحليلات في هذا الإصدار. تبقى المزارع والقطع في SQLite على الهاتف، ولا يوجد مزامنة سحابية متعددة الأجهزة بعد.

لا ترسل أي سر في الدردشة. أدخل كل قيمة في لوحة Environment/Secrets لدى Render مباشرة.

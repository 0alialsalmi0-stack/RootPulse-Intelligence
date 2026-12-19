
# عقد واجهة برمجة التطبيقات (API Contract)
## RootPulse Intelligence — Rainfall API

**الإصدار:** 1.0.0  
**حالة الوثيقة:** توثيق واجهة التطوير والاختبار  
**الخدمة:** RootPulse Rainfall API

---

## 1. نظرة عامة

توفر هذه الخدمة واجهة REST API لاسترجاع بيانات الأمطار اليومية من مصدرين منفصلين:

1. ClimateSERV / SERVIR — بيانات CHIRPS ذات تسلسل المصدر المرتبط بإصدار CHIRPS v2.0.
2. Open-Meteo Historical API — بيانات هطول تاريخية مستقلة للمقارنة.

لا تدمج الخدمة المصدرين تلقائياً، ولا تستبدل أحدهما بالآخر عند الفشل.

**مهم:** لا تمثل بيانات الأمطار الخام قيمة المطر الفعّال (Effective Rainfall)، ولا يجوز تمريرها مباشرة إلى محرك احتياجات الري باعتبارها مطراً فعالاً.

---

## 2. عنوان الخدمة

بعد النشر على Render سيكون العنوان الأساسي:

`https://YOUR-SERVICE-NAME.onrender.com`

استبدل `YOUR-SERVICE-NAME` باسم الخدمة الفعلي الذي تحصل عليه من Render.

---

## 3. المصادقة

تستخدم نقاط الاتصال المحمية مصادقة Bearer Token.

صيغة الترويسة:

`Authorization: Bearer YOUR_ROOTPULSE_API_TOKEN`

لا تضع الرمز داخل مستودع GitHub أو في تطبيق Android المنشور.

في بيئة الإنتاج، إذا لم يتم إعداد `ROOTPULSE_API_TOKEN`، ترفض الخدمة طلبات نقاط الاتصال المحمية.

أما `/healthz` فلا يتطلب مصادقة.

---

## 4. نقاط الاتصال

### 4.1 فحص حالة الخدمة

**Method:** GET  
**Path:** `/healthz`  
**Authentication:** غير مطلوب.

مثال:

`GET /healthz`

استجابة نموذجية:

```json
{
  "status": "ok",
  "service": "rootpulse-rainfall-api",
  "api_version": "1.0.0",
  "authentication_configured": true,
  "effective_rainfall_calculated": false,
  "timestamp_utc": "2026-12-04T10:00:00+00:00"
}
```

هذه النقطة تفحص عمل خدمة API فقط، ولا تؤكد توفر مزودي بيانات الأمطار.

### 4.2 قائمة مصادر البيانات

**Method:** GET  
**Path:** `/v1/providers`  
**Authentication:** مطلوب.

تعرض هذه النقطة معلومات مصادر البيانات وسياسة الفصل بينها.

مثال:

`GET /v1/providers`

المصادر المعلنة:

- `climateserv_chirps`
- `open_meteo_archive`

لا يعني ظهور المصدر في القائمة أن مزود البيانات متاح في كل لحظة.

### 4.3 استرجاع أمطار ClimateSERV

**Method:** POST  
**Path:** `/v1/rainfall/climateserv`  
**Authentication:** مطلوب.

مثال الطلب:

```json
{
  "longitude": 49.124,
  "latitude": 14.543,
  "start_date": "2025-11-01",
  "end_date": "2025-11-03"
}
```

استجابة نموذجية توضيحية:

```json
{
  "request_id": "UUID",
  "source_id": "climateserv_chirps",
  "retrieved_at_utc": "2026-12-04T10:00:00+00:00",
  "data": [],
  "effective_rainfall_mm": null,
  "scientific_note": "Raw precipitation only. Effective rainfall has not been calculated."
}
```

تُعاد البيانات الفعلية في `data` وفق بنية موصل ClimateSERV الحالي.

لا تفترض أن مصدر ClimateSERV هو CHIRPS v3. توثيق الموصل الحالي يحدد تسلسل المصدر بأنه CHIRPS v2.0، واستجابة API لا تعرض حقل إصدار مستقل.

### 4.4 استرجاع أمطار Open-Meteo

**Method:** POST  
**Path:** `/v1/rainfall/open-meteo`  
**Authentication:** مطلوب.

مثال الطلب:

```json
{
  "longitude": 49.124,
  "latitude": 14.543,
  "start_date": "2025-11-01",
  "end_date": "2025-11-03"
}
```

استجابة نموذجية توضيحية:

```json
{
  "request_id": "UUID",
  "source_id": "open_meteo_archive",
  "retrieved_at_utc": "2026-12-04T10:00:00+00:00",
  "data": [],
  "effective_rainfall_mm": null,
  "scientific_note": "Open-Meteo is a separate gridded weather product, not CHIRPS."
}
```

تعرض `data` السلسلة الفعلية التي يعيدها موصل Open-Meteo.

لا يجوز تسمية هذه البيانات CHIRPS أو دمجها معه على أنها المصدر نفسه.

---

## 5. قواعد التحقق من الطلبات

تقبل الخدمة الحقول التالية فقط:

| الحقل | النوع | القيود |
|---|---|---|
| longitude | رقم | من -180 إلى 180 |
| latitude | رقم | من -90 إلى 90 |
| start_date | تاريخ | YYYY-MM-DD |
| end_date | تاريخ | YYYY-MM-DD |

قواعد إضافية:

- يجب أن يكون تاريخ النهاية مساوياً لتاريخ البداية أو لاحقاً له.
- الحد الأقصى للفترة 31 يوماً، مع احتساب يوم البداية والنهاية.
- لا تقبل الخدمة إحداثيات غير منتهية أو خارج النطاق.
- ترفض الحقول الإضافية غير المعرفة.
- الإحداثيات بنظام WGS84.

---

## 6. رموز الاستجابة والأخطاء

| HTTP Status | المعنى |
|---|---|
| 200 | الطلب نجح |
| 401 | رمز المصادقة مفقود أو غير صحيح |
| 422 | بيانات الطلب غير صالحة |
| 502 | فشل مزود البيانات أو أعاد استجابة غير صالحة |
| 503 | إعداد المصادقة غير مكتمل في بيئة الإنتاج |
| 504 | انتهت مهلة انتظار ClimateSERV |

تتضمن الاستجابات معرف الطلب `request_id` عند توفره.

استخدم هذا المعرف عند مراجعة سجلات الخدمة أو تشخيص الأخطاء.

---

## 7. سياسة البيانات الزراعية والعلمية

### 7.1 المطر الخام

قيمة الهطول اليومية هي كمية المطر المسترجعة من المصدر، بوحدة mm/day وفق توثيق الموصل.

### 7.2 المطر الفعّال

لا تحسب هذه الخدمة المطر الفعّال.

لذلك:

`effective_rainfall_mm = null`

يجب أن تتم عملية حساب المطر الفعّال في طبقة علمية مستقلة وموثقة، وفق طريقة معتمدة ومدخلات مناسبة.

### 7.3 عدم دمج المصادر

يجب الاحتفاظ بهوية كل مصدر وبياناته الوصفية.

لا تنفذ استبدالاً صامتاً لمصدر بآخر عند الفشل.

### 7.4 القيم المفقودة

يجب الحفاظ على القيم المفقودة باعتبارها `null` أو بصيغة النقص التي يعتمدها الموصل، وعدم تحويلها تلقائياً إلى صفر.

### 7.5 عدم إصدار توصية تشغيلية من بيانات ناقصة

لا تصدر توصية ري تشغيلية دقيقة إذا كانت المدخلات الجوهرية مفقودة أو غير موثوقة.

ولا تحسب مدة تشغيل المضخة دون معرفة معدل التدفق والبيانات اللازمة.

---

## 8. استخدام API من سطر الأوامر

مثال فحص الخدمة:

```bash
curl https://YOUR-SERVICE-NAME.onrender.com/healthz
```

مثال طلب مصادر البيانات:

```bash
curl \
  -H "Authorization: Bearer YOUR_ROOTPULSE_API_TOKEN" \
  https://YOUR-SERVICE-NAME.onrender.com/v1/providers
```

مثال طلب ClimateSERV:

```bash
curl -X POST \
  https://YOUR-SERVICE-NAME.onrender.com/v1/rainfall/climateserv \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_ROOTPULSE_API_TOKEN" \
  -d '{
    "longitude": 49.124,
    "latitude": 14.543,
    "start_date": "2025-11-01",
    "end_date": "2025-11-03"
  }'
```

مثال طلب Open-Meteo:

```bash
curl -X POST \
  https://YOUR-SERVICE-NAME.onrender.com/v1/rainfall/open-meteo \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_ROOTPULSE_API_TOKEN" \
  -d '{
    "longitude": 49.124,
    "latitude": 14.543,
    "start_date": "2025-11-01",
    "end_date": "2025-11-03"
  }'
```

---

## 9. حدود النشر على Render Free

هذه الخدمة مخصصة حالياً للتطوير والاختبار والتكامل الأولي.

قد تدخل الخدمة في وضع الخمول بعد فترة عدم استخدام، وقد يستغرق تشغيلها مجدداً وقتاً.

كما أن نظام الملفات في الخطة المجانية مؤقت، لذلك لا تعتمد عليه لتخزين سجلات أو قواعد بيانات دائمة.

لا تستخدم هذه الاستضافة المجانية لتقديم إنذارات زراعية حرجة أو خدمة إنتاجية مضمونة التوفر.

---

## 10. متطلبات التكامل مع Android

قبل ربط التطبيق:

1. نشر API والتحقق من عنوان الخدمة.
2. اختبار `/healthz`.
3. اختبار المصادقة.
4. اختبار استرجاع بيانات المصدرين.
5. التحقق من الوحدات والتواريخ والقيم المفقودة.
6. إنشاء آلية مصادقة آمنة مناسبة للتطبيق.

**تحذير أمني:** لا تضع مفتاح API مشتركاً ثابتاً داخل APK؛ يمكن استخراج الأسرار المضمنة في التطبيقات. يجب اعتماد بوابة مصادقة أو رموز مستخدمين قصيرة العمر أو آلية مناسبة قبل إتاحة الخدمة للمستخدمين.

---

## 11. حالة التنفيذ

هذه الوثيقة تصف عقد الواجهة كما هو مطبق في `backend/chirps/api.py` بالإصدار 1.0.0.

نجاح الاختبارات الآلية لا يعني أن الخدمة نُشرت على Render أو أن تطبيق Android متصل بها.

يظل النشر والاختبار الخارجي والتكامل مع التطبيق مراحل مستقلة يجب التحقق منها.


---

## Earth observation catalogue search

### POST /v1/earth-observation/search

Authentication: Bearer token.

Purpose: discover Copernicus Sentinel acquisitions intersecting a WGS84 farm/area polygon. This endpoint returns catalogue metadata only.

Request:

```json
{
  "intersects": {
    "type": "Polygon",
    "coordinates": [[
      [48.0, 14.0],
      [48.1, 14.0],
      [48.1, 14.1],
      [48.0, 14.1],
      [48.0, 14.0]
    ]]
  },
  "start_datetime": "2025-11-01T00:00:00Z",
  "end_datetime": "2025-11-30T23:59:59Z",
  "collection": "sentinel-2-l2a",
  "limit": 20,
  "cloud_cover_max": 20
}
```

Supported collections:
- `sentinel-2-l2a`
- `sentinel-1-grd`

Rules:
- Polygon or MultiPolygon only; coordinates must be WGS84 longitude/latitude.
- Datetimes must be ISO-8601 and include a timezone.
- Maximum result limit is 50.
- Scene cloud-cover filtering applies only to Sentinel-2 L2A.
- The response preserves STAC item identifiers and acquisition metadata.
- Pagination is exposed but not followed automatically.

This endpoint does not download imagery, calculate NDVI/NDMI, derive soil moisture, or issue irrigation advice. Refer to `docs/STEP_08_COPERNICUS_REMOTE_SENSING_AR.md`.


---

## Direct CHIRPS v3 daily COG extraction

### POST /v1/rainfall/chirps-v3

Authentication: Bearer token.

Request:

```json
{
  "geometry": {
    "type": "Point",
    "coordinates": [49.124, 14.543]
  },
  "start_date": "2025-11-01",
  "end_date": "2025-11-03",
  "product": "rnl"
}
```

Supported geometry types: Point, Polygon, MultiPolygon (WGS84 longitude/latitude).

Supported products:
- `rnl`: CHIRPS v3 daily allocation using ECMWF ERA5.
- `sat`: CHIRPS v3 daily allocation using NASA IMERG Late V07; available from 1998.

Maximum interval: 31 inclusive days.

The response contains raw precipitation and always returns `effective_rainfall_mm: null`. The daily product is disaggregated from CHIRPS v3 pentadal totals; prefer pentadal/monthly totals where appropriate. Do not treat daily CHIRPS values as independent daily station-blended observations.

See `docs/STEP_09_CHIRPS_V3_DIRECT_AR.md`.

## Provider catalogue additions

`GET /v1/providers` now lists:
- `chirps_v3_direct_cog` — direct CHIRPS v3 final COG.
- `copernicus_dataspace_stac` — Sentinel-1/Sentinel-2 catalogue metadata.

The ClimateSERV CHIRPS v2 lineage remains a separate legacy provider and is not silently substituted for CHIRPS v3.


---

## 9. توقعات الطقس اليومية — Open-Meteo Forecast

**Method:** POST  
**Path:** `/v1/weather/forecast`  
**Authentication:** Bearer Token مطلوب.

مثال الطلب:

```json
{
  "latitude": 15.3,
  "longitude": 49.1,
  "forecast_days": 7
}
```

تعيد الخدمة ET0 التقديري، والمطر الخام، والحرارة، والرطوبة، والرياح، والإشعاع اليومي، مع الوحدات وحالة التخزين المؤقت ومصدر البيانات.

حقول الحماية الأساسية:
- `et0_quality = ESTIMATED`
- `precipitation_quality = ESTIMATED`
- `freshness = FRESH | STALE`
- `cache_status = NETWORK | FRESH_CACHE | STALE_CACHE`
- `operational_recommendation_allowed = false`

تخزن الخدمة نتيجة الطلب لمدة ثلاث ساعات. إذا تعذر المزود، يمكن إرجاع نسخة مخزنة حتى 24 ساعة مع وسمها `STALE` ومنع استخدامها لتوصية تشغيلية. بعد ذلك يعاد خطأ المزود بدلاً من تقديم بيانات قديمة.

## 10. تقدير المطر الفعّال الشهري

**Method:** POST  
**Path:** `/v1/agronomy/effective-rainfall/monthly`  
**Authentication:** Bearer Token مطلوب.

مثال الطلب:

```json
{
  "raw_precipitation_mm": 90,
  "slope_percent": 2,
  "method": "FAO_AGLW_MONTHLY"
}
```

تستخدم الطريقة الشهرية:
- إذا كان (P \leq 75): (Pe = max(0, 0.6P - 10))
- إذا كان (P > 75): (Pe = max(0, 0.8P - 25))

الناتج تقديري، ويُرفض المنحدر الأكبر من 5% في هذا التطبيق. هذه الطريقة ليست يومية ولا تحل محل ميزان مياه منطقة الجذور. لا توزع قيمة المطر الفعّال الشهرية تلقائيًا على الأيام.

**المرجع:** FAO, Irrigation Water Management Training Manual, Chapter 4, Sections 4.2–4.3: https://www.fao.org/4/S2022E/s2022e08.htm

## 11. حدود معالجة الأقمار الصناعية

- `/v1/earth-observation/search` يكتشف مشاهد Sentinel ويعيد بيانات STAC الوصفية فقط.
- وحدة Sentinel-2 الجديدة تحسب ملخص NDVI/NDMI فقط عندما تكون انعكاسية L2A معايرة ومحاذاة مسبقًا، مع استبعاد فئات السحب والظلال والمياه.
- وحدة Sentinel-1 الجديدة ترفض GRD الخام، وتقبل فقط مدخلات RTC موثقة بمعايرة Sigma0 أو Gamma0 وتصحيح تضاريسي مؤكد.
- لا توجد حاليًا خدمة تنزيل أصول Sentinel تلقائيًا أو إعادة إسقاط/معايرة/تصحيح تضاريسي كاملة داخل API.
- NDVI/NDMI أو backscatter ليست قياسًا مباشرًا لرطوبة منطقة الجذور، ولا تسمح وحدها بتوصية ري تشغيلية.


## 12. التحقق من ملف القطعة

**Method:** POST  
**Path:** `/v1/plots/validate`  
**Authentication:** Bearer Token مطلوب.

مثال الطلب:

```json
{
  "farm_id": "farm-1",
  "plot_id": "plot-1",
  "name": "North plot",
  "geometry": {
    "type": "Polygon",
    "coordinates": [[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]
  },
  "area_hectares": 0.75,
  "crop_code": "TOMATO",
  "cultivar": "local",
  "planting_date": "2026-10-01",
  "crop_stage_code": "MID_SEASON"
}
```

تتحقق الخدمة من:
- نوع الهندسة Polygon/MultiPolygon.
- صحة المضلع وعدم تقاطعه الذاتي.
- حدود WGS84.
- تناسق FC/WP ومصدرهما وحالة جودة التربة.

هذه نقطة تحقق فقط؛ لا تحفظ بيانات المزرعة أو القطعة. مساحة الهكتار المرسلة تبقى قيمة أدخلها التطبيق ولا يتم التحقق منها جيوديسيًا بمقارنة هندسة المضلع. لا تستخدم هذا الرد كتوصية زراعية.


---

## 13. كتالوج المحاصيل المرجعي

**Method:** GET  
**Path:** \`/v1/reference/crops\`  
**Authentication:** Bearer Token مطلوب.

يعيد الكتالوج ذي الإصدار \`ROOTPULSE_FAO56_REV1_2025_REFERENCE\` أسماء المحاصيل وقيم Kc المرجعية وسيناريوهات إدارة الأشجار والمصادر. الحالة الحالية للكتالوج \`REFERENCE_ONLY_NOT_LOCALLY_CALIBRATED\`، و \`operational_use_allowed=false\`.

قواعد الاستخدام:
- لا تُنشئ مدة مراحل نمو افتراضية؛ يجب تسجيل مرحلة المحصول الفعلية.
- يجب تحديد \`management_scenario_id\` للمحاصيل التي تحتوي سيناريوهات إدارة.
- سيناريوهات الأشجار تتطلب سياق الإدارة المحدد، مثل عمر النبات والغطاء وارتفاع المجموع الخضري والكثافة عندما تكون مطلوبة في السيناريو.
- وجود Kc منشور لا يعني أن المحصول أو الصنف أو نظام الزراعة تمت معايرته محليًا في حضرموت.

## 14. التقييم اليومي لاحتياج الري — FAO-56 مع بوابة أدلة

**Method:** POST  
**Path:** \`/v1/agronomy/irrigation-advisory/daily\`  
**Authentication:** Bearer Token مطلوب.

الطلب يتضمن على الأقل:
- رمز المحصول ومرحلة النمو وسيناريو الإدارة وسياقها.
- ET0 اليومي وKc وp المرجعي.
- FC وWP وعمق الجذور الفعال وعمق التربة.
- الاستنزاف السابق، المطر الفعّال، وصافي الري المطبق.
- مساحة القطعة وكفاءة التطبيق ومعدل التسرب وشدة التطبيق.
- معرفات المصادر، حالات جودة الأدلة، وحالة حداثة البيانات.
- توقيع اعتماد الأدلة الصادر من أداة إدارية موثوقة.

يحسب المحرك:
- ETc المحتمل = Kc × ET0.
- TAW وRAW وp المعدّل وفق FAO-56 Rev.1.
- Ks وETc الفعلي عند الإجهاد المائي وفق تقريب Kc الواحد.
- استنزاف نهاية اليوم وعمق إعادة التعبئة.
- الحجم الصافي والإجمالي، ومدة التشغيل فقط عند وجود تدفق مقاس.

**بوابة التشغيل:**
- ET0: \`FIELD_MEASURED\` أو \`LOCALLY_VALIDATED\`.
- Kc: \`LOCALLY_VALIDATED\`.
- ماء التربة: \`LAB_MEASURED\` أو \`FIELD_MEASURED\`.
- عمق الجذور: \`FIELD_MEASURED\` أو \`LOCALLY_VALIDATED\`.
- الاستنزاف السابق: \`FIELD_MEASURED\` أو \`CONTINUOUS_BALANCE_TRACKED\`.
- المطر الفعّال: \`MEASURED_EFFECTIVE\` أو \`LOCALLY_VALIDATED_EFFECTIVE\`.
- المساحة: \`SURVEYED\` أو \`GEODESICALLY_VALIDATED\`.
- الكفاءة والتسرب ومعدل التطبيق: قياسات أو تحقق محلي موثق.
- الملوحة والصرف مقيمان.
- جميع البيانات حديثة، ويوجد توقيع HMAC صحيح يغطي القيم والمصادر وجودة الأدلة وسياق المحصول.

توقعات Open-Meteo الحالية موسومة \`ESTIMATED\`، لذلك لا تحقق شرط ET0 التشغيلي. والمطر الخام من CHIRPS/Open-Meteo لا يقبل بدل المطر الفعّال.

إذا فشل شرط واحد، تعيد الخدمة:
- \`recommendation_status = BLOCKED_BY_EVIDENCE\`
- \`operational_recommendation_allowed = false\`
- \`instruction = null\`
- قائمة \`blocking_reasons\`.

لا تعيد الخدمة مدة تشغيل المضخة إلا إذا كان التدفق الكلي مقاسًا، وجميع بوابات التشغيل اجتازت التحقق.

**أمن التوقيع:** يقرأ Backend السر \`ROOTPULSE_EVIDENCE_SIGNING_SECRET\` من بيئة التشغيل فقط (32 بايت على الأقل). لا يوضع السر في APK أو في عميل جنوة. أداة الإصدار الإدارية: \`backend/chirps/tools/issue_evidence_attestation.py\`. يجب أن يصدر التوقيع بعد مراجعة مختص مخول، ولا يعد التوقيع بديلًا عن صحة القياس.

**الحدود العلمية:** تقريب Kc الواحد لا يفصل تبخر التربة عن نتح النبات، ولا يحسب متطلبات غسل الأملاح أو الرفع الشعري أو الجريان والتسرب العميق تفصيليًا. لا يعتمد ميدانيًا قبل معايرة مستقلة في حضرموت.

المرجع: FAO-56 Rev.1 (2025), DOI \`10.4060/cd6621en\`, Tables 6.1–6.3, 8.1–8.4 and Equations 8.2–8.6. انظر أيضًا \`docs/SCIENTIFIC_MODEL_AND_YEMEN_REFERENCE_BASIS_AR.md\`.


## 15. حساب ET0 من محطة طقس — FAO-56 Penman-Monteith

**Method:** POST  
**Path:** \`/v1/weather/et0/fao56\`  
**Authentication:** Bearer Token مطلوب.

يستقبل قياسات يومية من محطة طقس:
- Tmax وTmin بالدرجة المئوية.
- RHmax وRHmin بالنسبة المئوية.
- سرعة الرياح على ارتفاع 2 m بوحدة m/s.
- الإشعاع الشمسي الوارد Rs بوحدة MJ/m²/day.
- ارتفاع المحطة بالمتر وخط العرض.
- اليوم من السنة بحسب التاريخ المحلي للمحطة، مع إزاحة UTC.
- معرف المحطة ووقت الرصد وجودة المدخلات.

تحسب الخدمة ET0 بمعادلة FAO Penman-Monteith اليومية (Eq. 2.4) ومكونات الإشعاع والضغط الجوي. لا تقبل بيانات الرياح ما لم تكن محولة إلى ارتفاع 2 m، ولا تقبل يومًا شمسيًا لا يطابق تاريخ المحطة المحلي.

حالات الجودة:
- \`CALCULATED_FROM_MEASURED_WEATHER\`: حساب من قياسات محطة، دون تحقق محلي مستقل.
- \`LOCALLY_VALIDATED\`: قياسات محطة مرتبطة بمعرف تحقق محلي معتمد.
- \`ESTIMATED\`: مدخلات تقديرية.
- \`FRESH | STALE\`: حسب وقت الرصد؛ الرصد الأقدم من 24 ساعة لا يمر عبر بوابة الجودة.

هذا endpoint لا يصدر توصية ري. لا يقبل محرك الري ET0 إلا إذا كانت حالته \`LOCALLY_VALIDATED\`، وكانت حديثة، ومشمولة بتوقيع الأدلة الإداري لبقية مدخلات القطعة.

**المرجع:** FAO-56 Rev.1 (2025), Eq. 2.4, Chapter 3 (atmospheric and radiation parameters): https://doi.org/10.4060/cd6621en


يجب كذلك ضبط \`ROOTPULSE_EVIDENCE_APPROVED_ISSUERS\` كقائمة معرفات مراجعين معتمدين على الخادم. التوقيع الصادر من معرف غير موجود في القائمة يُرفض حتى لو كان HMAC صحيحًا. يعرّف Render المتغيرين كقيم سرية تُدخل يدويًا ولا يولدهما العميل.


## 16. كتالوجا التربة ونظم الري

- **GET** \`/v1/reference/soil\`: يعيد أصناف التربة المرجعية ويفصل خصائص الخرائط عن خصائص FC/WP التي تتطلب قياسًا ميدانيًا أو مخبريًا.
- **GET** \`/v1/reference/irrigation\`: يعيد نظم الري ومصادرها ومتطلبات القياس الهيدروليكي، ويعرض الفواصل التاريخية في حضرموت بوسم \`HISTORICAL_DOCUMENTED_PRACTICE_NOT_A_RECOMMENDATION\`.

الكتالوجان \`operational_use_allowed=false\`. لا تُستخدم كفاءة طريقة ري منشورة أو وصف تاريخي بدل قياس كفاءة نظام المزرعة وتصريفه ومعدل تطبيقه.


تعيد الاستجابة كذلك \`recommendation_status_ar\` و\`blocking_reasons_ar\` و\`blocking_message_ar\`. عند السماح بالتشغيل، تكون \`instruction\` باللغة العربية وتتضمن عمق التطبيق الإجمالي والحجم بالمتر المكعب، ومدة التشغيل إذا توفر تدفق مقاس. عند حجب التوصية تكون \`instruction=null\` وتظهر أسباب الحجب بالعربية.



## 17. الطقس التاريخي وإعادة التحليل — ERA5

**Method:** POST  
**Path:** `/v1/weather/historical`  
**Authentication:** Bearer Token مطلوب.

مثال الطلب:

```json
{
  "latitude": 15.3,
  "longitude": 49.1,
  "start_date": "2026-11-01",
  "end_date": "2026-11-30"
}
```

يستخدم الموصل نموذج ERA5-Seamless المثبت، ويعيد درجات الحرارة، والهطول الخام، وET0 المرجعي، والرطوبة النسبية، والرياح، والإشعاع الشمسي اليومي، مع الوحدات وموقع خلية الشبكة والارتفاع والمنطقة الزمنية ووقت الاسترجاع.

ضوابط المصدر:
- `evidence_class = MODEL_ESTIMATE`؛ بيانات ERA5-Seamless إعادة تحليل شبكية وليست قياس محطة المزرعة.
- يجمع ERA5-Seamless متغيرات من ERA5 وERA5-Land بدقات شبكية مختلفة؛ لذلك لا توجد دقة مكانية واحدة تنطبق على جميع الحقول، ولا تمثل أي منها حدود القطعة.
- حد الفترة 366 يوماً.
- تأخر النشر المتوقع قرابة خمسة أيام؛ يحدد الرد إن كانت نهاية الفترة ضمن نافذة التأخر.
- يوضح الرد تقديراً لمكافئ عدد الاستدعاءات بناءً على طول الفترة وعدد المتغيرات؛ فالفترات الطويلة/المتغيرات الكثيرة قد تستهلك أكثر من استدعاء واحد وفق آلية احتساب المزود. لا يُعد هذا التقدير فاتورة نهائية.
- المطر يبقى مطراً خاماً، ولا يحول إلى مطر فعّال.
- تحفظ الأيام والمتغيرات المفقودة كـ `null` مع قوائم النقص.
- لا تستبدل بيانات ERA5-Seamless بصمت بمصدر آخر.
- `operational_recommendation_allowed = false`.

تعرض الاستجابة أيضاً مقارنة تشخيصية بين ET0 المنشور من ERA5-Seamless وإعادة حساب FAO-56 Penman-Monteith من الملخصات اليومية نفسها. تستخدم إعادة الحساب سرعة الرياح المتوسطة عند 10 m بعد تحويلها إلى 2 m بمعادلة FAO-56. هذه المقارنة ليست تحققاً مستقلاً؛ فالمدخلات نفسها من ERA5-Seamless، والتجميع اليومي قد يغير النتيجة بسبب لاخطية معادلة Penman-Monteith.

**اختيار النموذج:** ثبتنا `era5_seamless` لأن ET0 والحرارة والرطوبة والرياح والإشعاع والمطر المطلوبة تأتي من تكوين موحد معلن يجمع ERA5 وERA5-Land. تختلف دقة الشبكة باختلاف المتغير؛ لذلك لا نعرض دقة مكانية واحدة مضللة.

**المراجع الرسمية:**
- Open-Meteo Historical Weather API: https://open-meteo.com/en/docs/historical-weather-api
- ERA5 hourly data on single levels, ECMWF/Copernicus: https://doi.org/10.24381/cds.adbb2d47
- FAO-56 Penman-Monteith, Eq. 2.4: https://www.fao.org/4/X0490E/x0490e06.htm



### متطلبات ترخيص الوصول إلى Open-Meteo

قبل تشغيل أي من نقاط Forecast أو Historical أو Archive، يجب ضبط أحد الوضعين صراحةً على الخادم:

- `ROOTPULSE_OPEN_METEO_ACCESS_MODE=NON_COMMERCIAL`: يستخدم النطاقات العامة المجانية، ولا يجوز اختياره إلا إذا كان استخدام التطبيق غير تجاري وفق تعريف المزود.
- `ROOTPULSE_OPEN_METEO_ACCESS_MODE=COMMERCIAL`: يتطلب `ROOTPULSE_OPEN_METEO_API_KEY` و `ROOTPULSE_OPEN_METEO_API_PLAN`. يستخدم نطاقات customer الرسمية، ولا يرسل المفتاح إلى العميل أو APK.
- توقعات الطقس التجارية تتطلب خطة Standard أو أعلى في التحقق البرمجي.
- Historical/Archive التجاري يتطلب Professional أو Enterprise في التحقق البرمجي.
- إذا لم يحدد وضع الاستخدام، أو لم تكتمل بيانات الخطة التجارية، يرفض الموصل الطلب بدلاً من استخدام النطاق المجاني تلقائياً.
- أضف إسناداً مرئياً: **Weather data by Open-Meteo.com**، مع الإشارة إلى أي معالجة أو تحويل.

**تنبيه ترخيصي:** يعرّف Open-Meteo الاستخدام التجاري بأنه قد يشمل التطبيقات التي تدعم منتجاً أو خدمة تجارية حتى لو لم يدفع المستخدم النهائي مقابل البيانات. كما أن الاستخدام المجاني مخصص لغير التجاري وبحدود طلبات معلنة. يجب مراجعة الشروط والخطة الحالية قبل نشر التطبيق أو تشغيله لجهة تجارية.

المراجع الرسمية:
- Terms: https://open-meteo.com/en/terms
- Pricing: https://open-meteo.com/en/pricing
- Data licence CC BY 4.0: https://creativecommons.org/licenses/by/4.0/


## 18. مقارنة نموذج الطقس التاريخي مع إعادة التحليل

**Method:** POST  
**Path:** `/v1/weather/model-comparison`  
**Authentication:** Bearer Token مطلوب.

مثال الطلب:

```json
{
  "latitude": 15.3,
  "longitude": 49.1,
  "start_date": "2026-11-01",
  "end_date": "2026-11-30"
}
```

ينفذ الطلب استعلامين منفصلين:
1. أرشيف التوقعات التاريخية ECMWF IFS `ecmwf_ifs` بدقة 0.4 درجة، وتغطية هذا النموذج تبدأ من 2022-11-07.
2. إعادة تحليل ERA5-Seamless.

ثم يقارن المتغيرات اليومية المتطابقة فقط بعد التحقق من تطابق الإحداثيات المطلوبة والمنطقة الزمنية والوحدات. يخرج الفرق اليومي، والانحياز المتوسط، ومتوسط الفرق المطلق، وRMSE، وأقصى فرق مطلق. لا يدمج المصدرين ولا يحسب متوسطاً بينهما ولا يطبق تصحيح انحياز.

**التفسير العلمي:** هذا قياس اختلاف بين منتجين نموذجيين، وليس دقة توقعات مقابل محطة رصد. أرشيف Historical Forecast يربط الساعات الأولى من تحديثات تشغيلية متعاقبة؛ لذلك لا يمثل سلسلة ذات lead time ثابت. لتقييم مهارة التنبؤ عند مهلة يوم/يومين/أكثر يجب استخدام Previous Runs API أو أرشيف التشغيلات الفردية، ثم المقارنة مع قياسات أرضية موثوقة.

الحدود:
- أقصى فترة 31 يوماً لكل طلب.
- لا توجد عتبات قبول/رفض عامة أو معايرة تلقائية.
- لا تتحول الفروق إلى احتمالات أو حدود ثقة.
- `operational_recommendation_allowed = false`.
- كلا المصدرين يصنفان `MODEL_ESTIMATE`.

المراجع الرسمية:
- Open-Meteo Historical Forecast API: https://open-meteo.com/en/docs/historical-forecast-api
- Open-Meteo Previous Runs / Single Runs: https://open-meteo.com/en/docs/single-runs-api


## 17. فحص أخطار الطقس الزراعية — المرحلة الثالثة

**Method:** POST  
**Path:** `/v1/agronomy/weather-hazards/assess`  
**Authentication:** Bearer Token مطلوب.

يستقبل الطلب:
- `crop_code` و`region_code`.
- `weather`: `source_id`, `evidence_class`, `timezone`, `units`, و`records[]` يومية متصلة.
- `threshold_rules[]`: قاعدة عتبة موثقة تشمل نوع الخطر والمتغير والمقارنة والعتبة والوحدة والشدة وعدد الأيام المتتالية ومرجع العتبة ونطاق المحصول والمنطقة.

الأنواع المدعومة في هذه النسخة:
- `HEAT_STRESS_SCREEN`: Tmax اليومية، مقارنة أكبر من/يساوي.
- `FROST_SCREEN`: Tmin اليومية، مقارنة أقل من/يساوي.
- `HEAVY_RAIN_SCREEN`: المطر اليومي، مقارنة أكبر من/يساوي.
- `HIGH_WIND_SCREEN`: سرعة الرياح القصوى اليومية، مقارنة أكبر من/يساوي.

لا توجد عتبات افتراضية عامة؛ يجب أن يرسل الخادم قاعدة منشورة ومراجعة لكل محصول/منطقة. ترفض الخدمة القاعدة إذا غاب الاستشهاد أو لم تتطابق الوحدة أو المتغير مع نوع الخطر. القيم المفقودة تقطع سلسلة الأيام المتتالية ولا تعامل كصفر.

الاستجابة تعرض فترة الحدث، المدى المرصود، العتبة، الوحدة، مصدر الطقس وتصنيف الدليل، ومرجع العتبة. هذه عملية فرز معلوماتية وليست إنذارًا رسميًا أو تشخيصًا مرضيًا أو توصية ري.

**السيول الوميضية غير مقيمة بهذا المسار:** المطر اليومي لا يكفي؛ يلزم هطول دون يومي، وخصائص الحوض والتضاريس والصرف وزمن الاستجابة وعتبات محلية موثقة. ولا يشخص النظام الأمراض أو الآفات من بيانات الطقس وحدها.


## 18. تضاريس قطعة المزرعة ضمن تقييم الأدلة

يمكن أن يحتوي طلب `POST /v1/agronomy/farm-evidence/assess` على الحقل الاختياري `terrain` بعد معالجة DEM على الخادم. يجب أن يتضمن الملخص:
- هوية المصدر والمنتج والإصدار والاستشهاد والداتم الرأسي.
- CRS أفقي ووحدة ارتفاع بالمتر ودقة مكانية فعلية.
- عدد البكسلات داخل المضلع وعدد البكسلات الصالحة ونسبتها، ونسبة تغطية المضلع الكاملة داخل نطاق الراستر.
- إحصاءات الارتفاع والانحدار بالدرجات وبالنسبة المئوية.
- `evidence_class=REMOTE_SENSING_ESTIMATE` و`operational_recommendation_allowed=false`.

يتحقق التقييم من اتساق الداتم والوحدات والإحصاءات، ويتحقق من توافق الانحدار بالدرجات والنسبة المئوية. لا يعتبر DEM مسحًا للحقل. لا يحسب هذا الملخص اتجاه الجريان أو تراكمه أو حدود الأحواض، ولا يقيّم خطر السيول. مصدر NASA SRTM GL1 V003 مسجل كمرشح مفتوح، لكن تنزيل بلاطاته آليًا لم يُنفذ بعد؛ معالج التضاريس الحالي يعمل على GeoTIFF موجود وموثوق على الخادم.

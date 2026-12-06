# تكامل بيانات الأقمار — المرحلة 08

## ما الذي أضيف؟

أضيف موصل بحث في فهرس Copernicus Data Space Ecosystem باستخدام STAC API:

- Sentinel-2 Level-2A: بيانات انعكاس سطحي BOA، وباندات بدقة مكانية مختلفة (10 و20 و60 متراً حسب الباند).
- Sentinel-1 GRD: بيانات رادارية C-band للبحث عن المشاهد، مع ضرورة معالجة هندسية وراديومترية قبل أي تحليل.
- البحث المكاني باستخدام GeoJSON Polygon أو MultiPolygon بنظام WGS84.
- البحث الزمني باستخدام ISO-8601 مع منطقة زمنية صريحة.
- فلترة الغطاء السحابي للبحث Sentinel-2 فقط.
- حفظ معرف المشهد، تاريخ الالتقاط، المجموعة، المنصة، مستوى المعالجة، الدقة، حدود المشهد، مفاتيح الأصول ورابط عنصر STAC.

## واجهة API

المسار:

`POST /v1/earth-observation/search`

يتطلب Bearer token وفق إعدادات API الحالية.

مثال طلب:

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

المجموعات المدعومة حالياً:
- `sentinel-2-l2a`
- `sentinel-1-grd`

حد النتائج 50 لكل طلب. إذا أعاد الفهرس رابط صفحة تالية، تعرض الواجهة `has_more_results` و`next_link` ولا تتبعه تلقائياً؛ هذا يمنع الاتصال بروابط خارجية غير موثوقة دون تحقق.

## ما لا يفعله هذا الموصل

هذا موصل فهرسة واكتشاف للمشاهد، وليس محرك تحليل صور. لا يقوم حالياً بـ:
- تنزيل ملفات GeoTIFF أو COG.
- حساب NDVI أو NDMI أو SAVI.
- تطبيق أقنعة السحب والظلال.
- تصحيح التضاريس أو معايرة Sentinel-1.
- حساب رطوبة منطقة الجذور.
- إصدار توصية ري.

لا يجوز اعتبار نسبة الغيوم الخاصة بالمشهد قناعاً سحابياً داخل حدود الحقل. كما أن NDVI وNDMI وارتداد Sentinel-1 مؤشرات سطحية/نباتية وليست قياساً مباشراً لماء منطقة الجذور.

## مصادر البيانات الرسمية

- Copernicus STAC API: https://stac.dataspace.copernicus.eu/v1/
- Sentinel-2 L2A collection: https://stac.dataspace.copernicus.eu/v1/collections/sentinel-2-l2a
- Sentinel-1 GRD collection: https://stac.dataspace.copernicus.eu/v1/collections/sentinel-1-grd
- Copernicus API documentation: https://documentation.dataspace.copernicus.eu/APIs/STAC.html
- FAO WaPOR v3 data access: https://www.fao.org/in-action/remote-sensing-for-water-productivity/wapor-data-access/en

## WaPOR

تم تحديث سجل المصادر لتوضيح أن FAO توفر WaPOR v3 API دون الحاجة إلى API token وفق صفحة الوصول الرسمية التي حدثتها FAO في أغسطس 2025. لم نضف طلب تنزيل WaPOR إلى التطبيق بعد؛ يلزم أولاً التحقق من تغطية الطبقات ومستواها وفترتها الزمنية لحوض/مزرعة حضرموت.

WaPOR AETI يمثل تقديراً للاستعمال الفعلي للمياه على مستوى الطبقة والفترة المحددة، وهو مفيد للتحليل الرجعي ومقارنة الأداء، وليس وصفة ري مباشرة.

## الاختبارات

تغطي اختبارات الموصل:
- بناء طلب STAC ومحتوياته.
- التحقق من Polygon/MultiPolygon وWGS84.
- رفض التواريخ التي لا تحمل منطقة زمنية.
- رفض المجموعات غير المدعومة.
- عدم تطبيق فلتر الغيوم على Sentinel-1.
- التحقق من خصائص المشاهد والـ bbox والغطاء السحابي.
- التعامل مع pagination دون اتباع next link تلقائياً.
- اختبار endpoint والتحقق من المصادقة.

هذه اختبارات برمجية بعينات محاكاة، وليست اختبار تغطية فضائية حقيقية لكل حضرموت.

## ما زال مطلوباً قبل التحليل الزراعي

1. تنزيل/معالجة مشاهد Sentinel-2 مع قناع SCL أو QA موثق.
2. حساب NDVI/NDMI على حدود المزرعة بعد فحص جودة البكسلات.
3. إنشاء سلسلة زمنية بدلاً من الاعتماد على مشهد واحد.
4. إضافة Sentinel-1 بعد التحقق من orbit, incidence angle, radiometric calibration, terrain correction وspeckle handling.
5. مقارنة مؤشرات الأقمار مع قياسات تربة حقلية عند توفرها.
6. اختبار WaPOR layer coverage على حدود حضرموت الفعلية.
7. إبقاء مؤشرات الاستشعار منفصلة عن قياسات رطوبة التربة وميزان الجذور حتى تتم معايرتها.


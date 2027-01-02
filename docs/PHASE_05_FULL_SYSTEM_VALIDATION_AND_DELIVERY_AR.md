# المرحلة الخامسة — التحقق الشامل وحزمة التسليم

**الفرع:** `phase-05/system-validation-and-delivery`

## الغرض

هذه المرحلة لا تضيف ادعاءات علمية أو توصيات زراعية جديدة. وظيفتها التحقق من أن المكونات المنفذة في المراحل السابقة تعمل معاً، وإنتاج أدلة قابلة للمراجعة وحزمة تسليم قابلة لإعادة البناء.

## بوابات القبول الآلية

### A. Backend والبيانات

1. تجميع جميع وحدات Python دون أخطاء compile.
2. تشغيل مجموعة اختبارات Backend كاملة، لا مجموعة مختارة.
3. توليد تقرير JUnit وتقرير تغطية دون فرض نسبة تغطية غير مثبتة حالياً.
4. تحميل سجل مصادر البيانات والتحقق من الهوية الفريدة لكل مصدر.
5. توليد OpenAPI من تطبيق FastAPI والتحقق من إصدار المخطط ووجود المسارات ومعرفات العمليات وعدم تكرارها.
6. الاحتفاظ بنتائج الاختبار كـGitHub Actions artifacts.

### B. Android

1. تشغيل اختبارات الوحدة لكل من RootPulse وIntegration AAR وGenoua Sandbox.
2. بناء RootPulse debug APK.
3. بناء Genoua Sandbox debug APK.
4. بناء Integration release AAR.
5. تشغيل Gradle checks.
6. تشغيل اختبارات Instrumentation على محاكي Android API 30 لكل الوحدات.
7. رفع APK/AAR وتقارير المحاكي كـartifacts.

### C. اختبارات المصادر الحية

تظل اختبارات الوصول الحي للمصادر منفصلة عن اختبارات الكود، وتنفذ عبر workflows الحالية:
- CHIRPS وOpen-Meteo وClimateSERV.
- WaPOR public field acceptance.
- Sentinel-2/CDSE.
- GPM IMERG وSMAP Harmony وCopernicus SWI عند توفر أسرار الخادم والتفويض الصحيح.

يجب تفسير النتيجة حسب المصدر: نجاح، بيانات غير متاحة، تفويض مطلوب، تغطية زمنية/مكانية غير موجودة، أو فشل نقل مؤقت. لا يحول غياب بيانات مصدر إلى صفر ولا يوقف المصادر الأخرى.

## مصفوفة التحقق والقبول

| المجال | الدليل المطلوب | ما لا يثبته |
|---|---|---|
| صحة وحدات Backend | pytest كامل + JUnit | دقة ميدانية |
| عقد API | OpenAPI مولد واختبارات API | اعتماد BFF من جنوة |
| مصادر البيانات | اختبارات adapter وعقود وهوية/وحدة/توقيت | تغطية كل مزرعة |
| الوصول الحي | تقرير لكل موصل ومصدر | استمرار التوفر مستقبلاً |
| التحليل الزراعي | اختبارات FAO-56 والموازنة والتوصيات والحجب | معايرة محلية لكل محصول/منطقة |
| الهيدرولوجيا | اختبارات D8 وتجميع IMERG وDEM | تصريف/عمق فيضان هيدروليكي أو إنذار رسمي |
| Android | Unit + Instrumentation + APK/AAR | تشغيله داخل جنوة الأصلي |
| Offline outbox | SQLite enqueue/claim/acknowledge/retry/dead-letter | مزامنة خادمية فعلية |
| الأمن | fail-closed auth، allowlisted routes، owner scoping | تدقيق اختراق مستقل |
| الأداء | قياسات CI والتقارير | تحمل إنتاجي واسع النطاق دون اختبار حمل مخصص |

## حدود الإغلاق التقني والفاصل عن الاعتماد الميداني

لا يجوز وصف نجاح CI أو benchmark مكتبي بأنه تحقق علمي ميداني. داخل المرحلة الخامسة تُستكمل الاختبارات الآلية والمقارنات المرجعية المتاحة وتُجهز بروتوكولات الاعتماد؛ أما الأنشطة التالية فتُنفذ في بوابة مستقلة بعد إغلاق المراحل الخمس وبموافقة منفصلة من المالك:
- المعايرة الحقلية ومقارنة تقديرات الأقمار بقياسات أرضية موثقة على مزارع حقيقية.
- اعتماد عتبات تشغيلية محلية للمحاصيل والمناطق والمواسم.
- تحقق هيدروليكي مستقل من التصريف وعمق الغمر وكميات/مدد الري التي يراد اعتمادها.
- اختبار EasyField وOffline والمزامنة على أجهزة Android فعلية مع مزارعين غير متخصصين.
- اختبار الاستخدام الفعلي وسلامة تجربة المزارع تحت ظروف الشبكة/الميدان.
- دمج تطبيق جنوة الأصلي ومصادقة المستخدم وBFF متعدد المستأجرين، وهو مسار تسليم منفصل يتطلب موافقة جنوة.
- اختبار حمل إنتاجي على بنية الاستضافة الفعلية.

## بوابة ما بعد المرحلة الخامسة

تُرفق حزمة التسليم بروتوكول التحقق الميداني وقبول المزارعين، وتُبيّن الاختبارات المؤجلة بوضوح. لا تبدأ التجارب أو جمع بيانات المزارع الحقيقية إلا بعد موافقة منفصلة من المالك ووفق docs/FINAL_FIELD_AND_FARMER_ACCEPTANCE_GATE_AR.md. لا تُسجل البوابة ناجحة ولا تُعلن الدقة الحقلية قبل تنفيذها فعلياً ومراجعة نتائجها.

## مخرجات التسليم

- Backend test report (JUnit).
- Backend coverage report (XML).
- OpenAPI contract generated from the running FastAPI application.
- RootPulse APK.
- Genoua host sandbox APK.
- RootPulse Integration AAR.
- Android instrumentation reports.
- تقارير workflows للمصادر الحية، كل مصدر على حدة.

## حالة المرحلة

لا تُعلن مكتملة حتى ينجح workflow `RootPulse Phase 5 Full-System Validation and Delivery` على آخر commit، وتُراجع artifacts وتقارير JUnit/Android. نجاح بعض الوظائف أو تشغيل CI سابق لا يغلق المرحلة الخامسة.


## التحقق التكاملي بعد دمج تغييرات المرحلة الأولى — 27 ديسمبر 2026

**النتيجة النهائية:** [PR #148](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/pull/148) مدمج إلى main بالالتزام `7bbc4e3fd4f24ec7c6b2bb8722742f8ef44aca9e`. التحقق المتكامل [workflow run #52065451152](https://github.com/0alialsalmi0-stack/RootPulse-Intelligence/actions/runs/52065451152) على head `1d5d884419e11279329650f650b89df66b1241b8` انتهى `completed/success`. جميع الوظائف الخمس ناجحة، بما فيها Phase 5 Acceptance Gate.

### النتائج

- Backend: 876 tests passed، 611 warnings، line coverage 84%، مع JUnit/Coverage artifact.
- PostgreSQL: 21 tests passed في cache persistence/sharing/TTL وfarmer migrations/ownership وfarmer-store/idempotency/owner isolation.
- Android: 77 instrumentation tests passed على محاكي API 30 (RootPulse 63، integration AAR 12، Genoua Sandbox 2)، مع نجاح APKs وrelease AAR وGradle checks.
- Hadramout: 3 AOI fixtures اصطناعية تمثل الساحل والوادي والهضبة، واجتازت قبول المصادر المطلوبة في النوافذ الثلاث.
- WaPOR v3: اختبارات مضلع L1-RSM-D وL2-RSM-D نجحت؛ الإحصاءات وعدد البكسلات والوحدات والـscale/offset والتغطية طابقت استخراجاً مستقلاً باستخدام Rasterio.
- Sentinel-2 L2A indicators وSentinel-1 GRD terrain-corrected GAMMA0 اجتازا اختبارات وصول/معالجة على AOI اصطناعي، مع رفع التقارير.
- Artifacts: Backend reports، Android APK/AAR، instrumentation reports، live source report، Hadramout multi-AOI، WaPOR L1/L2، Sentinel-1/2. كلها متاحة في صفحة تشغيل #52065451152.

### حالات التدهور والحدود العلمية

- CHIRPS v3 المباشر كان `unavailable_external_transport` بسبب timeout عند الاتصال بـ`data.chc.ucsb.edu`. لذلك يصف التقرير الكلي حالة مصادر المطر بأنها `degraded_external_provider_unavailable`. ClimateSERV CHIRPS v2 lineage وOpen-Meteo ERA5 وNASA POWER نجحت كمصادر مستقلة، ولم يُسمَّ أي منها CHIRPS v3 أو يُستخدم بديلاً صامتاً عنه.
- NASA POWER SMAP daily alias لم يعطِ بكسلات يمنية صالحة (0 valid days)؛ لا تُحوّل الفجوة إلى قيمة صفر أو تُملأ من مصدر آخر. مسار NSIDC SMAP L4 Harmony مسار مستقل مختلف.
- AOIs اصطناعية وليست قطع مزارع؛ المنتجات الشبكية ليست متوسطات مضلع قطعة. NDVI/NDMI مؤشرات نباتية سطحية وليست رطوبة جذور، وWaPOR RSM تقدير نسبي وليس رطوبة حجمية مباشرة، وSentinel-1 backscatter ليس قياساً لرطوبة التربة.
- التقارير تمنع إصدار توصية تشغيلية (`operational_recommendation_allowed=false`) ولا تدّعي تحققاً حقلياً (`field_accuracy_validated=false`).

### الحالة

نجحت بوابة Phase 5 الآلية على شجرة #144+#145 معاً. هذا يثبت النجاح التقني للنطاقات التي غطتها الاختبارات فقط. التحقق الميداني واختبارات الهاتف الحقيقي وقبول المستخدم مؤجلة عمداً إلى البوابة النهائية بعد إغلاق المراحل الخمس، ولا يمكن اعتبارها مجتازة حالياً. لا يثبت هذا التشغيل دقة الحدود أو ملاءمة التوصية لمحصول معين ولا يعني أن التطبيق الأصلي لجنوة مدمج، وتظل بيئة الإنتاج دون أي تغيير.

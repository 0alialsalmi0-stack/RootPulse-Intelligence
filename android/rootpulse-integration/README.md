# RootPulse Android Integration AAR

هذه وحدة Android library قابلة للدمج في تطبيق Java مضيف مثل جنوة. هي عميل لخادم جنوة الوسيط (BFF)، وليست عميلًا يحمل سر خدمة RootPulse.

## المتطلبات

- Android minSdk 23 أو أحدث.
- Java 17.
- Gson 2.11.0.
- عنوان HTTPS لخادم جنوة.
- صلاحية `android.permission.INTERNET`؛ تعلنها الوحدة في Manifest ليتم دمجها تلقائيًا عند استهلاك AAR.
- تنفيذ BFF على خادم جنوة للمسارات `/api/rootpulse/v1/*`.
- `AccessTokenProvider` مربوط بجلسة المستخدم قصيرة العمر في التطبيق المضيف.

## إضافة الوحدة داخل هذا المستودع

في مشروع RootPulse:
```kotlin
dependencies {
    implementation(project(":android:rootpulse-integration"))
}
```

لبناء AAR:
```bash
./gradlew :android:rootpulse-integration:assembleRelease
```

المخرج:
`android/rootpulse-integration/build/outputs/aar/rootpulse-integration-release.aar`

## مثال الاستخدام

```java
AccessTokenProvider session = () -> hostAuthSession.getShortLivedAccessToken();

RootPulseGatewayClient client = new RootPulseGatewayClient(
        "https://api.jinoh.example",
        session
);

// يجب تنفيذ الطلبات داخل Executor أو WorkManager، وليس على Main Thread.
RootPulseGatewayClient.GatewayResponse response =
        client.collectFarmEvidence(requestJson);
```

لا تستخدم عنوانًا تجريبيًا أو النطاق المثال أعلاه. يمرر مالك جنوة عنوان خادمه الحقيقي بعد إتاحة BFF.

## المسارات المدعومة

- `GET /api/rootpulse/v1/data-sources`
- `POST /api/rootpulse/v1/plots/validate`
- `POST /api/rootpulse/v1/agronomy/farm-evidence/collect`
- `POST /api/rootpulse/v1/agronomy/farm-evidence/evaluate`
- `POST /api/rootpulse/v1/agronomy/irrigation-advisory/daily`
- `POST /api/rootpulse/v1/earth-observation/search` و`/earth-observation/sentinel-2/process`
- `GET /api/rootpulse/v1/earth-observation/wapor/mapsets` و`POST /api/rootpulse/v1/earth-observation/wapor/summary`
- `POST /api/rootpulse/v1/agronomy/weather-hazards/assess`
- `POST /api/rootpulse/v1/hydrology/srtm/catchment/analyze` و`/hydrology/imerg/basin/aggregate` و`/hydrology/flash-flood/screen`
- `POST /api/rootpulse/v1/agronomy/references/yemen/resolve`
- واجهات مراقبة صحة المحصول الخمس الخاصة بالنخيل والمانجو/الجوافة والقهوة والذرة الرفيعة.

على BFF التحقق من المستخدم وملكية `farm_id` و`plot_id`، ثم تمرير الطلب إلى RootPulse من الخادم إلى الخادم باستخدام `ROOTPULSE_API_TOKEN` المحفوظ على الخادم فقط. لا تمرر رمز المستخدم إلى RootPulse بوصفه رمز خدمة، ولا ترسل سر RootPulse إلى التطبيق.

## سياسة الشبكة والأمان

- HTTPS فقط؛ يرفض العميل HTTP وURL الذي يتضمن credentials أو query أو fragment.
- تعلن الوحدة صلاحية INTERNET عبر Manifest؛ لا تحتاج صلاحيات موقع أو تخزين إضافية للاتصال بالـBFF.
- يستخدم العميل قائمة سماح صريحة للمسارات، ويرفض المسارات غير المعروفة أو محاولات traversal حتى عند ترميزها، كما يمنع استخدام POST على مسارات GET.
- مسارات API ثابتة ومقيدة بإصدار.
- رمز الجلسة يطلب عند كل استدعاء ولا يُخزن داخل العميل.
- تعطيل HTTP redirects لمنع إعادة توجيه Authorization إلى مضيف آخر.
- لا توجد إعادة محاولة تلقائية لطلبات POST؛ يجب أن يقرر المستدعي إعادة المحاولة وفق نوع الخطأ/idempotency.
- أخطاء 401 تعني انتهاء/غياب جلسة المستخدم وتُعالج بتجديد الجلسة؛ 403 تعني رفض صلاحية ولا يعاد إرسال الحدث تلقائيًا. أخطاء 400/403/404/409/422 دائمة أو تتطلب مراجعة، بينما 408/425/429 و5xx قابلة لإعادة المحاولة بعد معالجة مناسبة.
- لا يسجل العميل Authorization header أو محتوى الرمز.
- لا تنفذ أي طلب على واجهة Android الرئيسية.

## عرض جمع الأدلة
استخدم `RootPulseGatewayClient.evaluateFarm(...)` لإرسال سياق المزرعة وتاريخ التقييم وسجل العمليات وميزان الماء الاختياري في طلب موحد. استخدم `FarmEvidencePresentation.fromJson(...)` لعرض حالة التقييم ومصادر البيانات المتاحة/غير المتاحة وأسباب التأجيل. لا تعرض هذه الطبقة قيم ري تشغيلية، وتوضح أن اكتمال التقييم البرمجي لا يعني اعتمادًا ميدانيًا.

## بوابة عرض قرار الري والأخطار

استخدم `IrrigationAdvisoryPresentation.fromJson(...)` عند تحويل استجابة التقييم إلى نموذج عرض. إذا كانت الحالة `BLOCKED_BY_EVIDENCE` أو غاب أحد علمي السماح والإفراج، تُحجب قيم العمق والحجم وزمن التشغيل حتى لو ظهرت أرقام متناقضة في JSON. إذا كانت الاستجابة التشغيلية غير مكتملة أو غير متسقة، تُرفض للعرض الكمي.

استخدم `RiskScreeningPresentation.fromWeatherHazards(...)` و`fromFlashFloodScreen(...)` لعرض نتائج الأخطار. يعرض `getAlertSummariesArabic()` نوع الخطر ودرجة المتابعة والفترة والقيمة المرصودة والعتبة ومصدر الطقس. غياب القواعد المحلية أو عدم التقييم لا يتحول إلى «لا يوجد خطر». تجاوز محفز مطري محلي يظهر كفحص محفز فقط، وليس إنذارًا رسميًا أو احتمال فيضان أو عمق غمر.

استخدم `CropHealthPresentation.fromJson(...)` لنتائج مراقبة صحة المحصول. إشارات المصائد/المراقبة تعرض كإحالة لفحص مختص لا كإثبات إصابة، وغياب محفز مراقبة لا يعني غياب الآفة، وخارج نطاق الدراسة يبقى خارج المرجع. لا تصدر هذه الطبقة تشخيصًا نهائيًا أو توصية مبيد.

## واجهات حفظ سجلات المزرعة في RootPulse

أضيفت إلى عميل AAR طرق نقل صريحة لواجهات الحفظ التي أصبحت موجودة في RootPulse:

- `createFarm(request, idempotencyKey)` يرسل `POST /farms`. يجب أن يتضمن الجسم `client_farm_id` ثابتاً مشتقاً من معرّف المزرعة المحلي.
- `createPlot(remoteFarmId, request, idempotencyKey)` يرسل `POST /farms/{farm_id}/plots`. يجب أن يتضمن الجسم `client_plot_id` ثابتاً.
- `createFarmOperation(remoteFarmId, request, idempotencyKey)` يرسل `POST /farms/{farm_id}/operations`. يجب أن يتضمن الجسم `client_operation_id` بصيغة UUID ثابتة لكل عملية منطقية.

تتحقق الوحدة من أن معرّفات المزرعة في المسار UUID قبل فتح الاتصال. ويُعاد استخدام مفتاح Idempotency-Key نفسه عند إعادة إرسال الحدث نفسه. يدعم الخادم الآن `client_operation_id`: إعادة الطلب بالمعرّف نفسه والمحتوى نفسه تعيد السجل ذاته، أما إعادة استخدامه لمحتوى مختلف فترفض بتعارض HTTP 409.

**حدود هذه الإضافة:** هذه واجهات النقل ومعرّفات إعادة التشغيل الآمن، وليست عامل مزامنة مكتملًا. لم يُنفذ بعد Worker يربط أحداث SQLite بترتيبها ويحل معرفات المزارع/القطع المحلية إلى المعرفات البعيدة ويعالج كل حالات المصادقة والتعارض. كما أن مسارات تخزين المزارع الحالية تتطلب هوية JWT التجريبية التي يتحقق منها RootPulse؛ لا يجوز افتراض توافقها مع جلسة جنوة قبل الاتفاق على عقد BFF والهوية مع مالك التطبيق.

## مسؤولية التطبيق المضيف

هذه الوحدة لا تنفذ هوية جنوة، أو BFF، أو تخزين المزارع السحابي، أو outbox للمزامنة. يجب أن يربطها مالك جنوة بنظام الجلسات وطبقة البيانات المحلية لديه، وأن يختبر دورة المزرعة كاملة قبل اعتماد الدمج.


## Offline sync outbox

تتضمن الوحدة `GatewaySyncOutbox` مخزن أحداث يعمل فوق **قاعدة SQLite الخاصة بالتطبيق المضيف**. لا تنشئ قاعدة بيانات منفصلة، كي يستطيع التطبيق تسجيل تعديل المزرعة/القطعة/العملية وإضافة حدث المزامنة في المعاملة نفسها:

```java
SQLiteDatabase db = hostDatabase.getWritableDatabase();
db.beginTransaction();
try {
    // نفّذ تعديل المزرعة باستخدام db نفسها هنا (لا تفتح اتصال SQLite ثانيًا).
    GatewaySyncOutbox.installSchema(db); // نفّذها ضمن migration مرة واحدة، لا في كل تعديل
    String eventId = GatewaySyncOutbox.enqueue(
        db, opaqueAccountSubject, "FARM", updatedFarm.getId(),
        "FARM_UPDATED", payloadJson, stableIdempotencyKey, System.currentTimeMillis()
    );
    db.setTransactionSuccessful();
} finally {
    db.endTransaction();
}
```

المثال توضيحي؛ استبدل السطر التعليقي بتعديل Repository حقيقي يقبل نفس `SQLiteDatabase`. لا توجد في هذا المستودع دالة `updateWithinTransaction` جاهزة. يجب أن يكون تعديل المجال وإضافة الحدث في اتصال SQLite والمعاملة نفسيهما حتى يكونا ذريين فعلًا. لا تستدعِ `enqueue` بعد إغلاق المعاملة.

### دورة المزامنة المطلوبة في التطبيق المضيف

1. جدولة عامل WorkManager فريد لكل حساب مع شرط اتصال الشبكة.
2. فتح معاملة SQLite، واستدعاء `claimBatch(db, accountSubject, now, leaseMs, limit)`، ثم اعتماد المعاملة.
3. إرسال كل حدث إلى نقطة BFF مملوكة لجنوة، مثل `POST /api/sync/v1/events`، مع رمز جلسة المستخدم و`Idempotency-Key` نفسه. هذا المسار **مقترح على خادم جنوة** وليس endpoint موجودًا في RootPulse.
4. لا تؤكد الحدث محليًا إلا بعد إقرار خادمي دائم. استخدم `acknowledge` داخل معاملة جديدة.
5. عند فشل مؤقت استخدم `retryLater`. عند 401 استخدم `releaseForAuthentication` ثم اطلب تجديد الجلسة. عند 403 أو 400/404/409/422 استخدم `rejectPermanently` وانقل الحدث إلى `DEAD_LETTER` للمراجعة؛ لا تعاود إرسال حدث لا يملك المستخدم صلاحية تطبيقه. لا تسجل الرمز في قاعدة البيانات.
6. عند موت العملية، تسمح مدة lease بإعادة التقاط الحدث بعد انتهائها. المفتاح الثابت يمنع تطبيق الحدث مرتين على الخادم.
7. الأحداث التي تتجاوز حد المحاولات تنتقل إلى `DEAD_LETTER` للمراجعة؛ لا تُحذف بصمت.

### ضوابط إلزامية

- `ownerScope` يجب أن يكون subject opaque ثابتًا من هوية جنوة، وليس اسم المزارع أو رقم هاتفه. استدعاء claim محصور بهذا الحساب.
- يجب أن تكون إضافة الحدث في نفس معاملة SQLite الخاصة بتعديل المجال؛ وإلا قد يُحفظ التعديل دون حدث مزامنة عند انهيار التطبيق.
- يجب أن يخزن BFF نتيجة المفتاح idempotency بصورة دائمة ومقيدة بالمستخدم، ويرفض إعادة استخدام المفتاح مع payload مختلف.
- على BFF التحقق من ملكية المزرعة والقطعة في كل حدث، والتحقق من نسخة السجل/ETag، وتطبيق سياسة تعارض صريحة؛ لا تعتمد على معرفات Android وحدها.
- لا يرسل التطبيق سجلات كل المستخدمين معًا، ولا يزامن قبل التحقق من جلسة المستخدم.
- هذه الوحدة تنفذ التخزين والـclaim والـlease والـack والـretry محليًا. لا تدعي أن BFF جنوة أو مصادقتها أو حل التعارضات قد نُشرت؛ ذلك يتطلب ربط خادم Befarm الحقيقي.

اختبارات المحاكي تغطي عزل الحسابات، المعاملة، التكرار، انتهاء lease، الإقرار مرة واحدة، إعادة المحاولة، وحالات فشل المصادقة.


## تحديث تنفيذ مزامنة Outbox

أضيفت الآن طبقة تنفيذ محلية داخل AAR:

- `GatewayRemoteIdMap`: جدول SQLite دائم يربط معرفات FARM/PLOT المحلية بمعرفات RootPulse UUID البعيدة، مع عزل حسب `ownerScope` ومنع تبديل الربط بعد تثبيته.
- `GatewaySyncRunner`: ينفذ دفعة أحداث بالتتابع خارج معاملات SQLite، ويؤكد الحدث فقط بعد عودة معالج الحدث بنجاح. أخطاء الشبكة و5xx والحدود المؤقتة تعاد بآلية exponential backoff، و401 يوقف الدفعة ويحرر الأحداث للمصادقة، بينما 403 وأخطاء التحقق/التعارض الدائمة تنتقل إلى DEAD_LETTER. عند تعثر أي حدث، لا يرسل المحرك الأحداث التابعة اللاحقة؛ يعيد الأحداث التي حجزها ولم ينفذها إلى PENDING. ويحافظ الاستعلام على FIFO عبر محاولات الإعادة: لا يسمح بمرور حدث أحدث على حدث أقدم ينتظر موعد الإعادة أو بقي في IN_FLIGHT أو DEAD_LETTER. كما يمنع `claimBatch` عاملاً متزامناً آخر من تجاوز حدث ذي lease نشط للحساب نفسه. الحدث المحجوز في DEAD_LETTER يوقف تدفق الحساب حتى تتم مراجعته ومعالجته صراحةً، بدلاً من إرسال أحداث قد تعتمد عليه.
- يبقى على معالج التطبيق المضيف تحويل event payload إلى طلبات `createFarm` و`createPlot` و`createFarmOperation`، وحفظ UUID البعيد عبر `GatewayRemoteIdMap` قبل إرجاع نجاح الحدث. وبذلك لا يفترض AAR أسماء حقول أو بنية بيانات محلية خاصة بتطبيق جنوة.
- أضيفت اختبارات Instrumentation للمزامنة التسلسلية، وإيقاف الدفعة بعد 401، وتصنيف الأخطاء، وعزل ربط المعرفات.

**حدود الدمج:** لم تتم إضافة WorkManager إلى AAR؛ مالك التطبيق المضيف هو من يجدول `GatewaySyncRunner.runOnce(...)` من Worker لديه، ويمرر subject موثوقًا من جلسة المستخدم. لا تزال مطابقة هوية BFF في جنوة، ونماذج أحداث قاعدة بيانات جنوة الفعلية، وسياسة فض التعارضات بحاجة إلى اتفاق وتطبيق في المضيف. هذه الإضافة لا تدعي أن المزامنة مع خادم جنوة أصبحت منشورة أو مختبرة ميدانيًا.

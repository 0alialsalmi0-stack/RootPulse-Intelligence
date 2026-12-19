# RootPulse Android Integration AAR

هذه وحدة Android library قابلة للدمج في تطبيق Java مضيف مثل جنوة. هي عميل لخادم جنوة الوسيط (BFF)، وليست عميلًا يحمل سر خدمة RootPulse.

## المتطلبات

- Android minSdk 23 أو أحدث.
- Java 17.
- Gson 2.11.0.
- عنوان HTTPS لخادم جنوة.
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
- مسارات API ثابتة ومقيدة بإصدار.
- رمز الجلسة يطلب عند كل استدعاء ولا يُخزن داخل العميل.
- تعطيل HTTP redirects لمنع إعادة توجيه Authorization إلى مضيف آخر.
- لا توجد إعادة محاولة تلقائية لطلبات POST؛ يجب أن يقرر المستدعي إعادة المحاولة وفق نوع الخطأ/idempotency.
- أخطاء 401/403 تميز عن أخطاء الشبكة والخادم؛ 408/425/429 و5xx قابلة لإعادة المحاولة بعد معالجة مناسبة.
- لا يسجل العميل Authorization header أو محتوى الرمز.
- لا تنفذ أي طلب على واجهة Android الرئيسية.

## عرض جمع الأدلة
استخدم `RootPulseGatewayClient.evaluateFarm(...)` لإرسال سياق المزرعة وتاريخ التقييم وسجل العمليات وميزان الماء الاختياري في طلب موحد. استخدم `FarmEvidencePresentation.fromJson(...)` لعرض حالة التقييم ومصادر البيانات المتاحة/غير المتاحة وأسباب التأجيل. لا تعرض هذه الطبقة قيم ري تشغيلية، وتوضح أن اكتمال التقييم البرمجي لا يعني اعتمادًا ميدانيًا.

## بوابة عرض قرار الري والأخطار

استخدم `IrrigationAdvisoryPresentation.fromJson(...)` عند تحويل استجابة التقييم إلى نموذج عرض. إذا كانت الحالة `BLOCKED_BY_EVIDENCE` أو غاب أحد علمي السماح والإفراج، تُحجب قيم العمق والحجم وزمن التشغيل حتى لو ظهرت أرقام متناقضة في JSON. إذا كانت الاستجابة التشغيلية غير مكتملة أو غير متسقة، تُرفض للعرض الكمي.

استخدم `RiskScreeningPresentation.fromWeatherHazards(...)` و`fromFlashFloodScreen(...)` لعرض نتائج الأخطار. يعرض `getAlertSummariesArabic()` نوع الخطر ودرجة المتابعة والفترة والقيمة المرصودة والعتبة ومصدر الطقس. غياب القواعد المحلية أو عدم التقييم لا يتحول إلى «لا يوجد خطر». تجاوز محفز مطري محلي يظهر كفحص محفز فقط، وليس إنذارًا رسميًا أو احتمال فيضان أو عمق غمر.

استخدم `CropHealthPresentation.fromJson(...)` لنتائج مراقبة صحة المحصول. إشارات المصائد/المراقبة تعرض كإحالة لفحص مختص لا كإثبات إصابة، وغياب محفز مراقبة لا يعني غياب الآفة، وخارج نطاق الدراسة يبقى خارج المرجع. لا تصدر هذه الطبقة تشخيصًا نهائيًا أو توصية مبيد.

## مسؤولية التطبيق المضيف

هذه الوحدة لا تنفذ هوية جنوة، أو BFF، أو تخزين المزارع السحابي، أو outbox للمزامنة. يجب أن يربطها مالك جنوة بنظام الجلسات وطبقة البيانات المحلية لديه، وأن يختبر دورة المزرعة كاملة قبل اعتماد الدمج.

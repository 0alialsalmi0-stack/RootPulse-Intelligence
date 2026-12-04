# المرحلة الرابعة — طبقة البيانات المرجعية لمحافظة حضرموت

الحالة: تنفيذ أولي لطبقة القراءة والتحقق، وليس اعتماداً زراعياً محلياً.

## الملفات

1. `android/rootpulse/src/main/java/com/rootpulse/intelligence/data/reference/CropReferenceCatalog.java`
   - قارئ JSON مستقل لكتالوج المحاصيل.
   - يحافظ على القيم المفقودة والنطاقات والتقريبات المرجعية.
   - يتحقق من تكرار رموز المحاصيل والمصادر غير المعرفة.
   - لا يحوّل السجل المرجعي إلى CropProfile تشغيلي.

2. `android/rootpulse/src/main/assets/crop_reference_catalog.json`
   - ملف كتالوج المحاصيل الموجود مسبقاً في المستودع.
   - يجب الاحتفاظ به وعدم استبداله دون مراجعة بياناته.

3. `android/rootpulse/src/main/assets/data_source_registry_hadramout.json`
   - سجل مصادر البيانات المقترحة والدقة وطرق الوصول والقيود.

4. `android/rootpulse/src/main/assets/hadramout_agroecological_zones.json`
   - تقسيم وظيفي أولي للمناطق البيئية في حضرموت.
   - ليس ملف حدود إدارية أو GIS رسمياً.

5. `android/rootpulse/src/main/java/com/rootpulse/intelligence/data/reference/CropReferenceCatalogLoader.java`
   - تحميل كتالوج المحاصيل من Android Assets دون اتصال بالإنترنت.

6. `android/rootpulse/src/test/java/com/rootpulse/intelligence/data/reference/CropReferenceCatalogTest.java`
   - اختبارات القراءة والقيم المفقودة والنطاقات وصحة الإحالات.

## اعتماد Gson

أضيفت مكتبة Gson لقراءة JSON:

`implementation("com.google.code.gson:gson:2.11.0")`

## لماذا لا نستخدم CropProfile مباشرة؟

CropProfile نموذج تشغيلي يحتاج معاملات رقمية ومدد نمو محددة.
أما الكتالوج العلمي فقد يحتوي على قيم مفردة ونطاقات وتقريبات جماعية وحقول null.

تم فصل البيانات إلى:
- مرجع علمي منشور.
- قياس محلي.
- قيمة مشتقة من نموذج.
- ملف تشغيلي لا يُنشأ إلا عند اكتمال المدخلات اللازمة.

## سياسة البيانات

- لا تستبدل null بصفر أو متوسط نطاق أو قيمة افتراضية.
- لا تعتبر SoilGrids قياساً حقلياً.
- لا تعتبر NDVI أو NDMI قياساً مباشراً لرطوبة منطقة الجذور.
- لا تستخدم كفاءة ري مرجعية لتحديد زمن تشغيل المضخة دون قياس تدفق النظام.
- سجّل المصدر وتاريخ الاستخراج والدقة والمعالجة والوحدات.
- افحص ترخيص كل مجموعة بيانات قبل إعادة توزيعها أو استخدامها تجارياً.

## اختبارات المرحلة

من جذر المستودع:

```bash
./gradlew :android:rootpulse:testDebugUnitTest
./gradlew :android:rootpulse:assembleDebug
./gradlew check

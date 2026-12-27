# تشغيل فحص جاهزية RootPulse — FastAPI Cloud وSupabase

**الغرض:** التحقق من اتصال الخادم وقاعدة بيانات سجلات المزارع قبل تجربة التطبيق على هاتف Android.

## العناوين الحالية

- واجهة API: https://rootpulse-intelligence.fastapicloud.dev/
- التوثيق التفاعلي: https://rootpulse-intelligence.fastapicloud.dev/docs
- فحص بقاء الخدمة: https://rootpulse-intelligence.fastapicloud.dev/healthz
- فحص جاهزية قاعدة المزارع: https://rootpulse-intelligence.fastapicloud.dev/readyz

## ما هو تطبيق FastAPI Cloud الموجود لديك؟

FastAPI Cloud هو مكان استضافة Backend API على الإنترنت. عنوان `rootpulse-intelligence.fastapicloud.dev` هو عنوان الخادم؛ أما `/docs` فهو Swagger UI الذي يعرض عقد OpenAPI ويسمح بتجربة المسارات المحمية بعد المصادقة. هذا ليس تطبيق Android ولا يعني أن RootPulse أصبح مدمجاً في تطبيق جنوة.

في هذا المستودع يقع تطبيق FastAPI في:
- ملف التطبيق: `backend/chirps/api.py`
- ملف المتطلبات: `backend/chirps/requirements.txt`
- مجلد التطبيق الذي يجب أن يحدده FastAPI Cloud: `backend/chirps`

من لوحة FastAPI Cloud افتح التطبيق ثم **Settings → Application Directory** وتحقق من أن المسار هو `backend/chirps`. إذا كان المسار فارغاً أو `backend` فقط، فقد لا يبني المنصة التطبيق الموجود فعلاً في هذا المجلد. راجع [دليل Application Directory الرسمي](https://fastapicloud.com/docs/builds-and-deployments/application-directory/).

### كيف يعمل ربط FastAPI Cloud مع GitHub؟

يوجد مساران مختلفان يجب عدم الخلط بينهما:

1. **الربط الأصلي من لوحة FastAPI Cloud:** عند ربط المستودع، تنشر المنصة commits التي تصل إلى الفرع الافتراضي فقط. لا تنشر PRs أو الفروع التجريبية تلقائياً. لذلك نجاح PR في GitHub لا يعني أن هذا الكود وصل إلى عنوان FastAPI Cloud. راجع [دليل GitHub Integration](https://fastapicloud.com/docs/source-control/github-integration/).
2. **النشر اليدوي من GitHub Actions:** يوجد workflow باسم `RootPulse FastAPI Cloud Manual Deploy`. يتطلب أسرار GitHub `FASTAPI_CLOUD_TOKEN` و`FASTAPI_CLOUD_APP_ID` ويستخدمهما لنشر الكود إلى التطبيق المحدد بالـApp ID. أضيف حاجزاً يمنع هذا workflow من نشر أي فرع غير `main` إلى التطبيق المستهدف. لا تشغله قبل التأكد من أن App ID يعود إلى التطبيق المقصود وخطة النشر معتمدة. هذا المسار ليس مطلوباً إذا كنت تعتمد الربط الأصلي وحده.

### ما هو Render ولماذا يوجد ملف render.yaml؟

Render منصة استضافة أخرى مستقلة عن FastAPI Cloud. ملف `render.yaml` هو Blueprint يصف خدمة RootPulse يمكن إنشاؤها على Render؛ لا يعني وجوده أن Render متصل أو مستخدم بالفعل. إذا كان FastAPI Cloud هو المضيف الذي اخترته، فلا تحتاج إلى إنشاء خدمة Render موازية لمجرد أن الملف موجود. اختر مضيف Staging أساسياً واحداً حتى لا تختلط قواعد البيانات والأسرار والعناوين وسجلات النشر. إذا كان Render مربوطاً فعلاً بالمستودع، فتحقق من إعدادات Auto Deploy لديه قبل الدمج إلى `main`.

### مسار الجمع الظاهر في رابط /docs

الرابط الذي يشير إلى `collect_farm_evidence_endpoint_v1_agronomy_farm_evidence_collect_post` يطابق المسار:

`POST /v1/agronomy/farm-evidence/collect`

هذا المسار يتطلب مصادقة Bearer، ويستقبل سياق مزرعة وتاريخ تقييم ومدة توقع لا تتجاوز سبعة أيام. يجمع أدلة الطقس والأقمار الصناعية من سياق الطلب ويرجع المصدر والحالة والبيانات، لكنه **لا يحفظ** لقطة في قاعدة Farmer Store؛ ويعيد صراحةً `operational_recommendation_allowed=false`. أي أنه endpoint لجمع الأدلة فقط، وليس أمراً بالري أو توصية كمية معتمدة.

لجمع الأدلة **وحفظها** لمزرعة وقطعة محفوظتين ومملوكتين للحساب، المسار الآخر هو:

`POST /v1/farms/{farm_id}/plots/{plot_id}/evidence/collect`

هذا المسار يتحقق من هوية مالك المزرعة والقطعة، وينشئ Evidence Snapshot محفوظاً في PostgreSQL. ولتقييم الأدلة وحفظ تقييم زراعي مرتبط بالقطعة، يوجد:

`POST /v1/farms/{farm_id}/plots/{plot_id}/assessments/evaluate`

هذان المساران يتطلبان تهيئة قاعدة المزارع ونجاح `/readyz` وجلسة مزارع صالحة؛ ورغم الحفظ، يظلان لا يسمحان بتوصية ري تشغيلية معتمدة.

### متغيرات البيئة والأسرار: أين توضع؟

**في FastAPI Cloud App → Environment Variables** (أو لوحة المضيف الذي تم اختياره) افحص وجود أسماء المتغيرات التالية فقط؛ لا ترسل القيم أو لقطات تظهرها:

- `ROOTPULSE_API_TOKEN`: رمز خدمة API الداخلي. يختلف عن رمز جلسة حساب المزارع.
- `ROOTPULSE_PILOT_AUTH_ENABLED`, `ROOTPULSE_PILOT_USERNAME`, `ROOTPULSE_PILOT_PASSWORD_HASH`, `ROOTPULSE_PILOT_JWT_SECRET`: إعداد حساب التجربة وتوقيع جلساته؛ لا تفعّل المصادقة التجريبية قبل ضبط جميع عناصرها.
- `ROOTPULSE_FARM_DATABASE_URL`: قاعدة البيانات الدائمة للمزارع والقطع؛ هذا أهم اعتماد للجاهزية.
- `ROOTPULSE_PROVIDER_CACHE_DATABASE_URL`: مخزن مؤقت مستقل لاستجابات المزودين، وليس قاعدة بيانات المزارع.
- `ROOTPULSE_OPEN_METEO_ACCESS_MODE=NON_COMMERCIAL`: وضع الاستخدام الحالي الذي اعتمده صاحب المشروع.
- `ROOTPULSE_SCHEDULER_TOKEN`: سر المجدول على Backend.

**في GitHub → Settings → Secrets and variables → Actions** توجد أسماء مختلفة بحسب مسار النشر:
- `FASTAPI_CLOUD_TOKEN` و`FASTAPI_CLOUD_APP_ID`: مطلوبان فقط للـworkflow اليدوي أعلاه.
- `ROOTPULSE_SCHEDULER_TOKEN`: نفس سر المجدول الموجود على Backend، ويجب أن يظل متطابقاً دون عرضه.
- `ROOTPULSE_SCHEDULER_URL`: أصل خدمة Backend بصيغة HTTPS فقط، دون مسار أو query string.

بيانات اعتماد NASA Earthdata وCopernicus CDSE لا تضفها إلا عند تفعيل الموصلات التي تحتاجها، وتوضع على Backend فقط. لا تضع أي سر في Android أو Git.


## فصل قواعد البيانات

يوجد إعدادان منفصلان، حتى لو كانا يشيران إلى مشروع PostgreSQL نفسه:

- `ROOTPULSE_FARM_DATABASE_URL`: حفظ حساب المزارع والمزارع والقطع والعمليات وسجل التقييمات.
- `ROOTPULSE_PROVIDER_CACHE_DATABASE_URL`: ذاكرة مؤقتة مشتركة لاستجابات مزودي البيانات فقط.

لا يعني نجاح Provider Cache أن Farmer Store متصل. يجب ألا يوضع أي DSN في Git أو التطبيق أو المحادثة.

## حالة ترحيل قاعدة بيانات المزارع

سجل GitHub Actions السابق يوثق نجاح الترحيل الأساسي `2026_12_21_001` في قاعدة الاختبار التي استخدمها ذلك التشغيل؛ ولا يثبت أن FastAPI Cloud يستخدم DSN الصحيح أو أن الترحيل الأحدث مطبق على قاعدة Cloud.

تحتاج نسخة Phase 1.4 إلى تسلسل ترحيلين:
1. `2026_12_21_001_persistent_farm_records.sql`: ينشئ حسابات المزارعين والمزارع والقطع والعمليات والتقييمات.
2. `2026_12_24_001_evidence_snapshots.sql`: يضيف لقطات أدلة المزارع وسجل تحديث الأدلة المجدول، ويعتمد على الجداول الأساسية من الترحيل الأول.

في رأس PR #130 تم إصلاح `scripts/migrate_farmer_database.py` ليطبق الترحيلين بالترتيب تحت قفل PostgreSQL واحد، ثم يتحقق من تسجيل الإصدارين. لا تشغّل ملف SQL منفرداً ولا تشغّل workflow على قاعدة إنتاج. يتطلب التشغيل المخصص Secret منفصلاً باسم `ROOTPULSE_STAGING_FARM_DATABASE_URL` داخل GitHub Environment باسم `staging`، وتأكيداً نصياً `APPLY_STAGING`.

### تشغيل Staging من فرع التطوير بأمان

ملف workflow نفسه موجود بالفعل على `main` في المسار `.github/workflows/supabase-farmer-db-migration.yml`، ولذلك يظهر خيار التشغيل اليدوي في GitHub Actions. لكن نسخة `main` الحالية هي مسار الترحيل القديم المرتبط بسر قاعدة المزارع الأساسية؛ أما فرع PR #130 فيحتوي النسخة المقيدة ببيئة Staging وسرها المنفصل.

لذلك، عند الحاجة إلى تشغيل Staging فقط:

1. افتح **Actions** ثم صفحة **Supabase Farmer Database Migration**.
2. اضغط **Run workflow**، واختر من قائمة **Branch** الفرع `phase-01/1-4-licensing-staging-readiness-2026-12-26`.
3. تحقق من أن الوصف/نسخة الملف المختارة تطلب التأكيد `APPLY_STAGING`. إذا اخترت `main` أو ظهر لك تأكيد `APPLY` فتوقف ولا تشغّلها.
4. لا تتابع إلا بعد أن يكون GitHub Environment باسم `staging` مضبوطاً، ويحتوي على السر المنفصل `ROOTPULSE_STAGING_FARM_DATABASE_URL` الذي يشير حصراً إلى قاعدة اختبار مستقلة. يوصى بتفعيل Required reviewers للبيئة قبل التنفيذ.
5. أدخل `APPLY_STAGING` فقط بعد التأكد من اسم الفرع والبيئة والسر. يحتوي فرع PR #130 كذلك على حاجز برمجي يرفض أي `GITHUB_REF` غير فرع Phase 1.4 المحدد.

تعليمات GitHub الرسمية تؤكد أن ملف `workflow_dispatch` يجب أن يكون موجوداً في الفرع الافتراضي لظهور زر التشغيل، وأنه يمكن اختيار فرع آخر من قائمة Branch عند التشغيل. لا يعني ذلك أن اختيار `main` آمن لهذا الغرض؛ استخدم فرع Phase 1.4 وحده.

## معنى فحوص الخادم

- `/healthz` يفحص أن عملية التطبيق تستجيب. لا يتصل بقاعدة المزارع.
- `/readyz` في كود Phase 1.4 يفحص إعداد قاعدة المزارع واتصال PostgreSQL والجداول المطلوبة، بما فيها `rootpulse_evidence_snapshots`، ويتطلب سجل الترحيل `2026_12_24_001`. يعيد HTTP 200 عند الجاهزية، أو HTTP 503 عند نقص الإعداد/المخطط. لا يعرض DSN أو بيانات الاعتماد.

### التحقق من نسخة التطبيق المنشورة

في صفحة Deployments داخل FastAPI Cloud راجع commit SHA للنسخة المنشورة وقارنه برأس PR #127 / PR #130. لا تفترض أن `/docs` يعرض أحدث فرع؛ الربط الأصلي لـFastAPI Cloud ينشر commits التي تصل إلى الفرع الافتراضي فقط، ولا ينشر PRs أو الفروع الأخرى. ما دام PR #127 غير مدمج في `main`، فإن مسارات حفظ Evidence Snapshot الجديدة قد لا تكون موجودة في النسخة المنشورة، حتى لو كانت موجودة في فرع التطوير. لا تدمج أو تنشر قبل اكتمال اختبارات CI وموافقة خطة قاعدة البيانات.

## اختبار تسجيل الدخول والمزارع

1. افتح `/docs`.
2. نفّذ `POST /api/rootpulse/v1/auth/token` ببيانات حساب التجربة الموجودة في إعدادات الخادم.
3. انسخ قيمة `access_token` محلياً فقط. لا تشاركها.
4. اضغط Authorize وأدخل قيمة الرمز الخام فقط؛ لا تكتب `Bearer ` لأن Swagger يضيفها تلقائياً.
5. نفّذ `GET /v1/farms`.

تفسير النتيجة:

- HTTP 200: المصادقة وقاعدة بيانات المزارع تعملان لطلب القائمة.
- HTTP 401: مشكلة في الرمز أو إعداد المصادقة؛ لا تعني أن ترحيل قاعدة البيانات فشل.
- HTTP 503 بعد نجاح الدخول: راجع `/readyz`؛ قد يكون متغير قاعدة المزارع غير مضبوط أو الاتصال غير متاح أو المخطط غير مكتمل.
- HTTP 429 عند تسجيل الدخول: تم تفعيل حد المحاولات؛ لا تكرر الطلبات بسرعة.

## إعدادات FastAPI Cloud المطلوبة

تأكد من وجود هذه المتغيرات في إعدادات التطبيق، دون إرسال قيمها لأي شخص:

- `ROOTPULSE_FARM_DATABASE_URL`
- `ROOTPULSE_PILOT_AUTH_ENABLED`
- `ROOTPULSE_PILOT_USERNAME`
- `ROOTPULSE_PILOT_PASSWORD_HASH`
- `ROOTPULSE_PILOT_JWT_SECRET`

ولا تخلط `ROOTPULSE_API_TOKEN` مع كلمة مرور حساب المزارع أو رمز دخول JWT؛ لكل منها وظيفة مستقلة.

## حدود الاعتماد

نجاح الاختبارات البرمجية والاتصال الحي بمزودي البيانات لا يساوي معايرة ميدانية. لا يصدر التطبيق قرار ري تشغيلي معتمد قبل اختبار قطع حقيقية وقياسات تربة متزامنة ومراجعة زراعية مستقلة.


## تحديث تشغيلي — 27 ديسمبر 2026 (يعلو على أسماء الفروع التاريخية أعلاه)

مسار التحقق الحالي هو PR #144 والفرع `phase-01/easyfield-location-review-2026-12-27`، وليس فرع PR #130 القديم. تم فحص سر قاعدة البيانات `ROOTPULSE_STAGING_FARM_DATABASE_URL` على GitHub Actions ونجح تحديده كمشروع `RootPulse-Staging` منفصل عن Production. لا تعِد استخدام DSN الإنتاج.

آخر Staging Readiness run (#52054785943) لم يصل إلى `/readyz`: أصل `ROOTPULSE_SCHEDULER_URL` صحيح، لكن `ROOTPULSE_SCHEDULER_TOKEN` وصل فارغاً للوظيفة. يجب ضبطه كـ **Environment secret** داخل `staging` بالاسم الحرفي، لا كمتغير عادي؛ لا ترسل قيمته أو تسجله. بعد ضبطه، أعد `RootPulse Phase 1.4 Staging Readiness` على الفرع أعلاه مع `VERIFY_STAGING`.

لتطبيق مخطط قاعدة Staging، استخدم workflow `Staging Farmer Database Migrations` على الفرع نفسه مع `APPLY_STAGING` فقط بعد التأكد من أن السر يشير إلى `RootPulse-Staging`. لم يثبت بعد أن migration `2026_12_24_001` طُبقت على هذه القاعدة؛ يجب أن يثبت ذلك سجل workflow ثم `/readyz`. لا تشغّل هذا المسار على Production.

CI للرأس `dba0393f9e0590c926865b663994a3b7c90ead71`: Android وCHIRPS integration نجحا؛ Rainfall/API وBackend فشلا بسبب اختبارين قديمين لا يطابقان workflow الحالي؛ Phase 5 فشل تبعاً لذلك. راجع آخر تحقق في `docs/ROOTPULSE_EXECUTION_TRACKER_AR.md` ولا تعتمد نتائج الرؤوس السابقة.
## توحيد عقد readiness في بيئة Staging — 27 ديسمبر 2026

قد يعرض Staging الحقل القديم migration_version=2026_12_21_001 للتوافق مع عميل أقدم، ويعرض الحقل latest_migration_version=2026_12_24_001 لإثبات ترحيل Evidence Snapshots. يجب أن تتحقق بوابة Phase 1.4 من latest_migration_version أولاً، وتستخدم migration_version كبديل فقط إذا كانت قيمته نفسها 2026_12_24_001. لا يعتبر وجود DSN وحده أو نجاح الاتصال دليلاً على تطبيق الترحيلين.
# سجل شروط مزودي البيانات والوصول — RootPulse

**تاريخ المراجعة:** 26 ديسمبر 2026  
**النطاق:** مصادر المرحلة الأولى ذات الأولوية والموصلات التي تتطلب مصادقة أو شروط خدمة.  
**قاعدة حاكمة:** ترخيص البيانات، وشروط واجهة الخدمة، وحق الوصول/المصادقة، والملاءمة العلمية أربعة أمور مختلفة. لا يُستنتج أحدها من الآخر. هذا سجل فني تشغيلي وليس رأياً قانونياً.

## الحالة التنفيذية المختصرة

| المصدر | حقوق البيانات المنشورة | الوصول/الخدمة | الحالة في RootPulse |
|---|---|---|---|
| Open-Meteo | بيانات CC BY 4.0؛ Free API غير تجاري فقط. | Free API محدود؛ API العملاء للغرض التجاري، وخطة Professional أو Enterprise للبيانات التاريخية/التنبؤ التاريخي. | **غير محسوم للجهة المشغلة**؛ ROOTPULSE_OPEN_METEO_ACCESS_MODE يجب أن يبقى غير مضبوط حتى اعتماد التصنيف أو ورود تأكيد مكتوب. |
| NASA POWER Daily | NASA تصف بيانات POWER بأنها مجانية ومتاحة عالمياً؛ افحص قيود كل منتج/مصدر أساسي. | API عام بلا مفتاح؛ توجد حدود خدمة ودقة مصدرية يجب احترامها. | متاح برمجياً، مع حفظ lineage وresolution وبيانات المصدر. |
| NASA Earthdata (SMAP/GPM granules) | بيانات NASA EOSDIS متاحة عادة مجاناً ومفتوحة، إلا إذا حدد سجل المجموعة UseConstraints أو EULA أو حقوق طرف ثالث. | تسجيل Earthdata Login مطلوب لتنزيل بعض مجموعات DAAC؛ المصادقة لا تعني أن كل منتج له نفس الشروط. | بيانات اعتماد اختيارية؛ تخزن في Backend فقط، وتظل حالات AUTH_REQUIRED/AUTH_FAILED واضحة. |
| Copernicus Sentinel-1/2 | بيانات Sentinel free/full/open بموجب الإشعار القانوني الأوروبي، بما يشمل إعادة الإنتاج والتوزيع والتعديل والدمج حيث يكون الاستخدام قانونياً. | تسجيل/مصادقة CDSE مطلوبة لبعض عمليات STAC والأصول والمعالجة؛ شروط الخدمة والـquotas مستقلة عن حقوق البيانات. | مصدر مفتوح البيانات؛ يلزم الاحتفاظ بمعرف المشهد والمنتج والإسناد، وعدم تعميم هذا الحكم على كل محتوى بوابة CDSE. |
| CHIRPS v3 | مركز المناخ يعلن CC BY 4.0 ويطلب الإسناد والاقتباس. | ملفات COG عامة؛ لا يعتمد الموصل على مفتاح. | متاح مع citation/version/lineage؛ لا يُعامل خلية 0.05° كمتوسط مزرعة صغيرة. |
| FAO WaPOR v3 | FAO تصف قاعدة WaPOR بأنها Open Access؛ صفحات الوصول العامة التي راجعتها لا تعرض ترخيص CC واحداً شاملاً لكل طبقة ومشتق. | FAO تنص على أن WaPOR v3 API لا يحتاج token أو credentials. | وصول عام؛ احفظ metadata لكل layer، واطلب توضيحاً قبل إعادة توزيع bulk أو إعادة تغليف مشتقات تجارية. |
| ISRIC SoilGrids | خرائط SoilGrids تحت CC BY 4.0 مع إسناد ISRIC. | WCS/WebDAV بحسب الخدمة؛ REST API معلن أنه متوقف مؤقتاً في صفحة ISRIC الحالية، ولا يستخدمه RootPulse. | مرجع تربة نموذجي فقط؛ ISRIC لا توصي باستخدامه منفرداً على مستوى المزرعة الفردية. |

## التفاصيل ومصادر التحقق الرسمية

### 1. Open-Meteo

- الشروط الرسمية: https://open-meteo.com/en/terms
- صفحة الأسعار والخطط: https://open-meteo.com/en/pricing
- توضيح مسؤول Open-Meteo في 22 أكتوبر 2026: https://github.com/open-meteo/open-meteo/discussions/2245
- البيانات تحت CC BY 4.0، وتتطلب الإسناد. Free API مخصص لغير التجاري، وتذكر الشروط حدوداً تصل إلى 600 استدعاء/دقيقة و5,000/ساعة و10,000/يوم؛ صفحة الأسعار تعرض أيضاً حداً شهرياً قدره 300,000 للطبقة المجانية. احتساب الاستدعاءات موزون حسب حجم البيانات، وقد تتشارك تطبيقات الاستضافة عنوان IP وتبلغ حدّ الخدمة مبكراً.
- أوضح مسؤول المزود أن الخدمة الزراعية التي تقدم توصيات مرتبطة بالطقس قد تحتاج اشتراكاً عندما تدعم نشاطاً تجارياً أو منتجاً/خدمة مدفوعة أو عملاً للعملاء أو نشاطاً ترويجياً. كون المزارع لا يدفع وحده لا يحسم التصنيف.
- Forecast التجاري متاح من Standard فأعلى؛ Historical Weather وHistorical Forecast يتطلبان Professional أو Enterprise وفق صفحة الأسعار الحالية.
- **قرار RootPulse:** لا توجد قيمة افتراضية للإعداد. إذا كانت طبيعة تشغيل Genoua/RootPulse غير واضحة، يجب الحصول على تأكيد كتابي يصف التطبيق والجهة المشغلة وطريقة استخدام توصيات الطقس. لا يُفعل NON_COMMERCIAL لمجرد أن التطبيق مجاني للمزارع، ولا يُفعل COMMERCIAL دون خطة ومفتاح صحيحين.

### 2. NASA POWER وNASA Earthdata

- NASA POWER Docs: https://power.larc.nasa.gov/docs/
- خدمات POWER: https://power.larc.nasa.gov/docs/services/
- إرشاد طلبات API: https://power.larc.nasa.gov/docs/tutorials/service-data-request/api/
- قواعد Use Constraints في NASA CMR: https://wiki.earthdata.nasa.gov/spaces/CMR/pages/121311158/Use+Constraints
- تسجيل Earthdata Login: https://urs.earthdata.nasa.gov/documentation/what_do_i_need_to_know
- تصف NASA POWER بياناتها بأنها مجانية ومتاحة عالمياً لتطبيقات الزراعة والطاقة والبنية التحتية. لكن الدقة المصدرية المنشورة حالياً هي 0.5 × 0.625 درجة للمتغيرات الجوية و1 × 1 درجة للمتغيرات الشمسية؛ لا تطلب بيانات أدق من المصدر ولا تحول الاستجابة النقطية إلى قياس حقل.
- تحذر NASA من كثرة الطلبات المتزامنة، وقد تحجب الوصول إذا أثر الاستعمال في أداء الخدمة. كما أن POWER يحدّث ويستبدل بعض البيانات الأولية بمنتجات مناخية أفضل خلال 2–3 أشهر؛ يجب حفظ lineage والتاريخ وعدم افتراض ثبات القيم القديمة.
- NASA POWER Daily العام لا يحتاج API key. أما تنزيل granules من بعض DAACs مثل SMAP/GPM فيحتاج Earthdata Login. حساب Earthdata بوابة مصادقة، وليس بديلاً عن قراءة UseConstraints وEULA لكل مجموعة بيانات.

### 3. Copernicus Sentinel وCDSE

- شروط بوابة CDSE: https://dataspace.copernicus.eu/terms-and-conditions
- الإشعار القانوني لبيانات Sentinel: https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice
- يقرر الإشعار القانوني أن الوصول إلى بيانات Sentinel واستخدامها free, full and open، ويشمل النسخ والتوزيع والإتاحة العامة والتعديل والدمج حيث يكون الاستخدام قانونياً، دون ضمان للجودة أو الملاءمة.
- تميّز شروط CDSE بين بيانات Sentinel المفتوحة وبين محتويات أخرى في البوابة قد تكون مخصصة للاستخدام غير التجاري ولا تسمح بإعادة بيعها أو إعادة توزيعها. لذلك لا تخلط حقوق البيانات الفضائية مع حقوق الصور/المستندات/المواد الأخرى أو شروط خدمة المعالجة.
- احتفظ بـcollection، item ID، acquisition time، المنتج، مصدر المعالجة، وإسناد Copernicus. لا تضع CDSE credentials أو OAuth secrets في Android أو Git.

### 4. CHIRPS v3

- صفحة CHC الرسمية: https://www.chc.ucsb.edu/data/chirps3
- مركز المناخ يعلن أن CHIRPS v3 تحت CC BY 4.0، ويقدم citation/DOI للمستودع والورقة العلمية. سجّل تاريخ الوصول وإصدار المنتج ونوعه (RNL أو SAT) وlineage.
- منتج RNL اليومي مشتق من توزيع مجاميع خماسية باستخدام ERA5، وليس رصداً مستقلاً لكل يوم. كما أن شبكة 0.05° قد تكون أكبر بكثير من قطعة المزارع؛ لا تعرض بكسلاً محيطاً على أنه متوسط مضلع صغير.

### 5. FAO WaPOR v3

- صفحة بيانات WaPOR: https://www.fao.org/in-action/remote-sensing-for-water-productivity/wapor-data/en
- صفحة الوصول والأسئلة: https://www.fao.org/in-action/remote-sensing-for-water-productivity/wapor-data-access/en
- تصف FAO قاعدة البيانات بأنها Open Access. كما تنص صفحة الأسئلة بأن WaPOR v3 API لا يحتاج إلى access token أو credentials؛ الإرشادات القديمة التي تطلب token تخص ترتيبات سابقة/الإصدار السابق.
- تختلف التغطية والدقة والدورية حسب المستوى والطبقة؛ L1 عالمي 300m، وL2 لعدة مناطق تشمل Near East بدقة 100m، وL3 لمناطق فرعية محددة بدقة 20m. راجع metadata لكل mapset/raster ووقت توفر NRT/final.
- صفحات الوصول التي راجعتها لا تعرض ترخيص CC موحداً لكل طبقات ومشتقات WaPOR. لذلك لا تدّع حق إعادة توزيع bulk أو إعادة تغليف مشتقات تجارية قبل مراجعة شروط الطبقة أو أخذ توضيح من FAO. احفظ اسم الطبقة ورقم الإصدار والوحدة والدقة والفترة والإسناد.

### 6. ISRIC SoilGrids

- صفحة SoilGrids الرسمية: https://isric.org/explore/soilgrids/
- أسئلة SoilGrids: https://docs.isric.org/globaldata/soilgrids/SoilGrids_faqs_04.html
- خرائط SoilGrids تحت CC BY 4.0 مع إسناد ISRIC. وهي توقعات خرائط تربة عالمية مبنية على نمذجة وتُظهر عدم اليقين؛ ليست قياساً حقلّياً.
- تشير وثائق ISRIC إلى أن SoilGrids بدقة 250m مصمم للتطبيقات العالمية، وأن استخدامه على مستوى المزرعة الفردية غير موصى به. لذلك يحفظ RootPulse هذه الطبقات كمرجع إقليمي/سابق احتمالي، ولا يقدمها للمزارع على أنها تحليل تربة خاص بقطعة أو كأساس وحيد لكمية ري.

## ضوابط هندسية تم تنفيذها في فرع 1.4

- أُزيل اختيار NON_COMMERCIAL الافتراضي من render.yaml؛ صار ROOTPULSE_OPEN_METEO_ACCESS_MODE متغيراً يدوياً بلا قيمة. يبقى backend fail-closed عند غياب التصنيف.
- أُعلن ROOTPULSE_SCHEDULER_TOKEN في Render كسر يدوي sync: false، دون قيمة داخل المستودع.
- أُضيف متغير المجدول الفارغ إلى .env.example.
- Workflow المجدول يرفض URL الذي لا يمثل أصل HTTPS خالصاً (لا userinfo ولا path ولا query ولا fragment) قبل إرسال secret إلى endpoint، مع تقييد curl إلى HTTPS.
- إعدادات CI التي تستخدم NON_COMMERCIAL تخص اختبارات smoke داخل بيئة CI فقط؛ لا تنشئ تصنيفاً لإنتاج Genoua/RootPulse.

## ما لا يزال BLOCKED_EXTERNAL

1. يحدد مالك/مشغل الخدمة الفعلي هل الاستخدام غير تجاري أم أنه يدعم نشاطاً تجارياً؛ وعند الالتباس يطلب رداً كتابياً من Open-Meteo. لا يمكن للوكيل استنتاج هذا القرار من مجانية التطبيق للمزارع.
2. يضيف مالك البيئة ROOTPULSE_OPEN_METEO_ACCESS_MODE المناسب في Staging، وأي API key/plan تجاري عند الحاجة، من لوحة الاستضافة فقط.
3. ينشئ مالك البيئة قاعدة Staging مصرحاً بها، ويضبط ROOTPULSE_FARM_DATABASE_URL وROOTPULSE_SCHEDULER_TOKEN هناك، ويضبط ROOTPULSE_SCHEDULER_URL كـGitHub Actions secret.
4. لا يطبق أي migration على قاعدة تشغيل حقيقية دون تفويض منفصل ونسخة احتياطية وخطة رجوع.
5. يجب إثبات /readyz وتشغيل refresh يدوي ثم مجدول ضد خدمة Staging، ومراجعة سجلات التشغيل دون أي أسرار.

**لا تعني وثيقة هذا السجل أن قرار الترخيص اتخذ، أو أن أسرار Staging ضُبطت، أو أن migration طُبقت، أو أن scheduler يعمل في بيئة حية.**

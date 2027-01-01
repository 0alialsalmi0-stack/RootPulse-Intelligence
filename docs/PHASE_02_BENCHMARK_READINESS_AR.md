# جاهزية المقارنات العلمية ومصادر الحقيقة المرجعية — المرحلة الثانية

**تاريخ التحديث:** 2 يناير 2027  
**الحالة:** مراجعة مصادر + تكامل WaPOR AETI/GBWP؛ ليست شهادة دقة ميدانية.

## 1. مراجع يمنية محلية جديدة

### خريطة البنك الدولي للمحاصيل في اليمن 2019–2024
- تغطي اليمن كله بدقة 10 م وخرائط سنوية للأراضي النشطة وغير النشطة وأنواع المحاصيل.
- أُنتجت بالشراكة مع DrivenData باستخدام الاستشعار عن بعد والتعلم الآلي.
- المنهجية المنشورة تذكر تصنيفاً هرمياً يشمل الحبوب والقات والبن والبساتين والأعلاف والبيوت المحمية والمحاصيل المختلطة.
- يذكر فريق DrivenData تسميات خبراء من صور عالية الدقة لأكثر من 210 كم² في ثمانية مواقع، استُخدمت لتدريب النموذج الوطني.
- الترخيص: Open Database License (ODbL)، مع التزامات الإسناد وإعادة التوزيع بالمثل.

**قرار الاستخدام:** مرجع وطني مهم وطبقة weak-label/prior. لا تعتبر الخريطة حقيقة حقلية مستقلة؛ لا تستخدم تسميات التدريب أو المواقع المتداخلة لاختبار مستقل. لم يثبت بعد رابط raster مباشر، class codes أو NoData أو held-out labels.

المراجع:
- https://datacatalog.worldbank.org/search/dataset/0067057/yemen-agriculture-crop-map-and-crop-type-2019-2024
- https://blog.drivendata.org/case-studies/mapping-agricultural-trends-in-yemen-during-crisis/

### خريطة FAO الوطنية الجديدة لغطاء الأرض في اليمن
- منشورة في 27 نوفمبر 2026، بدقة 10 م و33 فئة، وتشمل سقطرى.
- تميز الأراضي الزراعية بحسب الري المطري/الاصطناعي، وتعرض المحاصيل العشبية والشجيرية والنخيل والبساتين.
- سجل FAO LCLR يعرض أسطورة وطنية يمنية LCCS3 صالحة (2024).

**قرار الاستخدام:** مرجع مكاني مستقل محتمل للمقارنة، وليس حقيقة حقلية أو إثباتاً لصنف المحصول داخل قطعة. لم يثبت بعد رابط raster آلياً أو شروط إعادة التوزيع.

المراجع:
- https://www.fao.org/agroinformatics/open-data-and-knowledge/data-sets/data-sets-detail/new-land-cover-data-for-yemen
- https://data.apps.fao.org/?lang=en&share=f-960aa916-afa6-42bc-9186-1b7e3e520dbd
- https://data.apps.fao.org/lclr-tool/en/index.html

### FAO ASIS — سياق إقليمي للإجهاد والجفاف
- منظومة FAO تنشر ASI وVHI وVCI وDrought Intensity وCrop/Pasture Phenology.
- وثائق FAO لليمن تذكر مؤشرات نباتية تقارب 1 كم منذ 2007؛ ومدخلات الأمطار أخشن مكانياً.
- ASI يدمج VHI عبر مراحل المحصول ويستخدم معاملات محصول مرتبطة بالطور.
- WMTS موثق، لكن لم يثبت في هذه الدفعة الوصول إلى raster رقمي خام وطبقات الجودة. لا يجوز تحويل ألوان WMTS إلى قيم ASI.

**قرار الاستخدام:** corroboration إقليمي فقط؛ ليس حقيقة مرجعية مستقلة لأنّه منتج استشعار عن بعد.

المراجع:
- https://www.fao.org/giews/earthobservation/country/index.jsp?code=YEM&type=33
- https://www.fao.org/giews/earthobservation/access.jsp
- https://www.fao.org/giews/earthobservation/faq.jsp

### FAO/IIASA HWSD v2.2
- مخزون تربة عالمي يقارب 1 كم، بسبع طبقات عمق حتى 200 سم.
- يتضمن خصائص مثل القوام وpH والكربون العضوي والكثافة الظاهرية وCEC، مع تحسينات في rootable depth وavailable water capacity.
- قائمة المتغيرات المنشورة لا تثبت وجود EC صالح لقياس ملوحة القطعة.

**قرار الاستخدام:** prior ثابت للتربة وAWC وعمق الجذور، وليس رطوبة آنية أو قياس EC.

المراجع:
- https://www.fao.org/agroinformatics/open-data-and-knowledge/data-sets/data-sets-detail/new-version-of-the-harmonized-world-soil-database
- https://www.fao.org/land-water/resources/tools/databases/hwsd/en/

## 2. تكامل WaPOR v3 المنفذ في هذه الدفعة

- **AETI:** يُقبل فقط بوحدة mm/day ومعنى Actual Evapotranspiration and Interception وفترة مكتملة ودعم مكاني كافٍ. يعرض المتوسط اليومي والعمق الحسابي للفترة (المتوسط اليومي × عدد الأيام). يتضمن التبخر من التربة والنتح واعتراض المطر؛ ليس transpiration وحده ولا احتياج الري.
- **GBWP:** يُقبل فقط بوحدة kg/m³ ومعنى Gross Biomass Water Productivity وفترة موسمية/سنوية. يبقى مؤشراً مشتقاً للكتلة الحيوية لكل ماء مستهلك، وليس محصولاً تسويقياً أو عائداً اقتصادياً.
- أصبح اختيار raster يدعم TIME metadata للمنتجات الموسمية/السنوية، بدلاً من الاعتماد على نمط dekadal في اسم الملف وحده.
- AETI وGBWP وRSM منتجات منفصلة؛ لا خلط للوحدات أو الفترات أو الدقة، ولا تحويل إلى كمية ري.

مراجع:
- https://www.fao.org/in-action/remote-sensing-for-water-productivity/wapor-data-access/en
- https://www.fao.org/in-action/remote-sensing-for-water-productivity/wapor-data/en
- https://developers.google.com/earth-engine/datasets/catalog/FAO_WAPOR_3_L1_AETI_D

## 3. مصفوفة الحالة العلمية

| المخرج | الأدلة المتاحة | ما يجوز الآن | ما لا يجوز ادعاؤه |
|---|---|---|---|
| المحصول/الصنف | World Bank Yemen crop maps 10m (2019–2024)، وFAO Yemen land cover 10m/33 classes | taxonomy mapping وbenchmark مكاني بعد تنزيل rasters والـlabels والتحقق من الاستقلال | تصنيف محلي معاير أو cultivar-level accuracy قبل فحص ملفات المصدر والـheld-out labels |
| الغطاء/الإجهاد | Sentinel-2 NDVI/NDMI، وFAO ASIS كمرجع إقليمي عند توفر raster رقمي | وصف التغير وفحص التوافق الإقليمي | تشخيص إجهاد أو معدل إنذار كاذب محلي من خرائط أقمار فقط |
| أحداث الري | Sentinel-1/2 + المطر + سجلات عمليات المزرعة | فاحص استجابة سطحية محتملة وغير مؤكدة | تأكيد الحدث أو توقيته أو كميته أو precision/recall محلي دون سجلات أحداث مستقلة |
| منطقة الجذور | نموذج الميزان + SoilGrids + WaPOR RSM + مرشحو SMAP L4/SWI | تقدير مشروط وتحليل حساسية مع فصل المصدر والدقة | اعتبار WaPOR أو SMAP أو SWI حقيقة أرضية مستقلة أو قياساً مباشراً |
| إنتاجية المياه | WaPOR AETI وGBWP منفصلان عند توفر raster وتحقق وحدات/تغطية | عرض سياق مشتق موسمي/فتراتي | yield أو ربحية أو كفاءة ري تشغيلية دون مرجع مستقل |
| الملوحة | HWSD/SoilGrids خصائص عامة؛ لا يوجد EC parcel-level موثوق في هذه الدفعة | إبقاء EC/Salinity NOT_ASSESSED | خريطة ملوحة مزرعة أو توصية غسيل أملاح |

## 4. بروتوكول benchmark
1. تنزيل الملفات الأصلية وتثبيت الإصدار، license، checksum، CRS، grid، class legend، nodata، scale/offset، epoch، quality layers.
2. إنشاء mapping بين أصناف البنك الدولي و33 فئة FAO وRootPulse crop taxonomy؛ الفئات غير المتطابقة تبقى UNKNOWN/OTHER.
3. حجز مناطق كاملة مكانياً للاختبار، ومنع تداخل pixels متجاورة بين التدريب والاختبار.
4. لا تستخدم labels التي درّبت عليها خريطة البنك الدولي لاختبار RootPulse إذا كان هناك تداخل أو تسرب من المنتج/المشاهد نفسها.
5. أبلغ macro-F1 وper-class precision/recall وconfusion matrix وcoverage وNoData لكل منطقة/سنة.
6. لا تستخدم ASIS أو خريطة FAO المصنفة كـground truth؛ هي مراجع مقارنة مستقلة المصدر لكنها منتجات استشعار/تصنيف.
7. لحدث الري والإجهاد ورطوبة الجذور، لا توجد حالياً حقيقة مرجعية مستقلة على مستوى القطعة في حضرموت؛ تظل المعايرة المحلية خارج هذه الدفعة.
8. إذا تعذر الوصول إلى raster أو metadata أو labels، تسجل الحالة BLOCKED_EXTERNAL/NOT_ASSESSED ولا يتم تصنيع قيم أو دقة.

## 5. قرار المرحلة الثانية
تم تنفيذ تكامل WaPOR AETI/GBWP برمجياً مع اختبارات وحدات وعقود، ويجب إثبات التوفر الحي على AOIs. مصادر اليمن الجديدة موثقة في كتالوج المصادر، لكن endpoints والملفات الأصلية والـclass schemas لم تثبت بعد؛ لذلك لم يتم تدريب مصنف أو الادعاء بنتائج benchmark محلية.

تبقى المرحلة الثانية IN_PROGRESS / NOT_ACCEPTED حتى نجاح CI على SHA نهائي، والتحقق الحي من WaPOR، واسترجاع ملفات اليمن الأصلية وفحص ترخيصها وlegend وNoData، وتنفيذ benchmark مكاني مستقل للمحاصيل حيث توجد labels محجوبة. وتبقى الإجهاد/أحداث الري/منطقة الجذور/الملوحة NOT_ASSESSED عند غياب الحقيقة المرجعية المناسبة.


**إضافة تحقق حي:** أضيف إلى اختبار مناطق حضرموت فحص مستقل لمنتجي AETI وGBWP على نافذة متوسطة واحدة في كل من الساحل والوادي والهضبة. يعيد الفحص قراءة COG مباشرة بـRasterio، ويقارن الإحصاءات والبكسلات والوحدة وscale/offset والتغطية، ثم يتحقق من المعنى والوحدة والفترة. هذه نافذة تحقق إقليمية اصطناعية وليست قطعة مزرعة ولا تحققاً حقلياً.
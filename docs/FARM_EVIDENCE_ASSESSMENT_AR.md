# Farm-scoped multi-source evidence assessment

## Purpose

The first integration layer aligns already-normalized observations to one farm,
crop and assessment date. It keeps weather, root-zone water balance, Sentinel-2,
WaPOR, SoilGrids and seasonal-calendar evidence separate, then derives a
non-operational crop-soil water-capacity reference envelope while exposing a common status
and provenance envelope.

## Important boundaries

- This is an evidence-context endpoint/module, not a new irrigation controller.
- ET0 is atmospheric reference demand; it is not crop ET or root-zone moisture.
- Sentinel-2 NDVI/NDMI are spectral vegetation/canopy indicators. They are not
  direct measurements of soil water content.
- WaPOR relative soil moisture is a remote-sensing/model estimate and is not
  direct volumetric root-zone water content.
- The crop phenology reference uses the farm's already stored planting date, when present, with FAO-56 Table 11 stage-duration scenarios. It reports a reference stage/Kc range only; it does not claim observed phenology or local calibration.
- SoilGrids wv0033 (33 kPa) and wv1500 (1500 kPa) remain static model predictions
  with separate depth/quantile layers; they are not field or laboratory
  measurements.
- The crop-soil capacity envelope combines marginal Q0.05/Q0.95 values with
  the FAO reference root-depth range. It is a deterministic outer sensitivity
  envelope, not a statistical confidence interval or current stage-specific TAW.
- A monthly crop calendar is seasonal context, not a daily farm operation.
- No provider values are averaged. No satellite index is converted into
  field capacity, wilting point or root-zone depletion. SoilGrids retention
  quantiles are kept separate and are not treated as joint probability samples.
- If a farm operation occurred after the stored water-balance state, the state
  is marked for replay. A recommendation must not use that stale state.
- This module always sets
  `operational_irrigation_instruction_allowed=false`. The separate
  agronomic evidence gate remains authoritative.

## Input contract

The normalized payload has `farm`, `assessment_date`, and optional
`weather`, `water_balance`, `operations`, `sentinel2`, `wapor`, `calendar`,
and `soilgrids` sections. Each source carries a source identifier and evidence
classification. Timestamps must be timezone-aware ISO-8601 strings.

## Status interpretation

- `ROOT_ZONE_BALANCE_AT_TRIGGER`: a continuous, date-aligned balance reports
  depletion at or above RAW. This is a model state, not an automatic command.
- `ROOT_ZONE_BALANCE_BELOW_TRIGGER`: the same balance reports depletion below
  RAW.
- `BALANCE_REPLAY_REQUIRED`: one or more logged field operations occurred
  after the balance state and must be incorporated before reassessment.
- `INSUFFICIENT_ROOT_ZONE_STATE`: no usable continuous state exists for the
  assessment date.

Satellite evidence is reported as supporting context only. It does not alter
the root-zone balance until a separately validated calibration/model is added.

## Next integration step

Connect the automatic collection endpoint to the saved Android farm context
and operation log, then feed the normalized evidence into the assessment and
daily balance pipeline. Stage-specific root depth, crop-stage timing and
effective rainfall still need validated models before any operational
irrigation instruction can be released.


## نقطة تجميع وتقييم الأدلة في طلب واحد

يوفر المسار `POST /v1/agronomy/farm-evidence/evaluate` جمع المصادر المتاحة
ثم تمرير الأدلة المتوافقة فقط إلى التقييم. يعيد الاستجابة نتائج الجمع الأصلية
مع حالة التقييم وقائمة واضحة بالمصادر التي أمكن تطبيعها والمصادر التي بقيت
محفوظة دون تحويل.

- يمرر ET₀ من توقعات Open-Meteo فقط عند تطابق هوية المصدر والحالة وتاريخ
  التقييم ووجود القيمة.
- يحتفظ بسجل ERA5-Seamless اليومي وبيانات مصدره.
- يمرر مؤشرات مشهد Sentinel-2 المعالج وبيانات SoilGrids المرجعية.
- يحتفظ ببيانات WaPOR دون تحويلها حالياً إلى رطوبة نسبية؛ يلزم أولاً التحقق
  الصريح من المتغير والوحدة والفترة الزمنية.
- لا يستنتج منطقة التقويم الزراعي اليمني تلقائياً في هذه المرحلة.
- لا ينشئ ميزان ماء للجذور عند غياب حالة مائية موثوقة وسجل العمليات.
- لا يصدر تعليمات ري، وتبقى قيمة
  `operational_recommendation_allowed=false`.

المسار محمي بآلية المصادقة نفسها المستخدمة لبقية نقاط API الزراعية.


### محاكاة حساسية ميزان ماء الجذور لعدة أيام

عند توفر التوقعات اليومية ونطاق السعة المائية المرجعي للتربة والمحصول، يعيد
المسار أيضاً نطاق حساسية يومياً لما يصل إلى سبعة أيام مستقبلية.

- يحسب سيناريوهات الحدود الدنيا والعليا للسعة المائية وKc والاستنزاف والمطر
  الفعال المحتمل.
- إذا لم تتوفر حالة استنزاف حالية مستمرة بتاريخ التقييم، يبدأ من النطاق
  الكامل `0..TAW_max` ويصنف النتيجة
  `SENSITIVITY_ONLY_INITIAL_STATE_NOT_SUPPLIED`.
- المطر الخام لا يعامل كمطر فعال؛ يستخدم فقط حداً بين صفر وكمية المطر الخام.
- Kc يبقى مرجعياً غير معدل محلياً، وTAW يمثل سعة محتملة عند عمق الجذور المرجعي
  وليس قياساً لحالة منطقة الجذور الحالية.
- أعداد السيناريوهات ليست احتمالات أو فترات ثقة.

هذه المحاكاة لا تصدر عمق ري أو توقيته أو مدة تشغيل المضخة، وتبقى
`operational_recommendation_allowed=false`. إذا نقصت الأيام أو انقطعت
السلسلة الزمنية، يؤجل هذا الجزء دون إسقاط بقية الأدلة.


### تمرير عمليات الري المسجلة

يمكن للمحاكاة الانطلاق من حالة مائية مستمرة بتاريخ يوم التقييم أو اليوم المحلي
السابق. وعند الانطلاق من حالة اليوم السابق:
- يحل سجل المطر المقاس محل مطر التوقع لذلك اليوم؛ لا يتم جمع المصدرين أو
  حساب متوسط بينهما. أما المطر التقديري فيبقى محفوظاً ولا يحل محل نطاق مطر التوقع.
- عمق الري المقاس يعامل كعمق إجمالي مطبق، ويكون صافي الماء الداخل إلى منطقة
  الجذور ضمن نطاق من صفر إلى العمق المقاس، لأن كفاءة التطبيق والماء المحتفظ
  به غير مقاسين بشكل مستقل. أما كمية الري التقديرية أو غير المحددة فتوسع
  النطاق إلى صفر وحتى كامل TAW.
- عملية الري غير محددة الكمية توسع النطاق إلى صفر وحتى كامل TAW.
- تحول أوقات العمليات إلى المنطقة الزمنية للمزرعة وتطابق مع المزرعة/الحقل.
- إذا تعذر معرفة ترتيب عملية اليوم بالنسبة إلى حالة مائية مسجلة في اليوم نفسه،
  لا يستخدم النظام قيمة الاستنزاف لذلك اليوم؛ يبدأ من نطاق كامل غير معلوم لليوم
  السابق ثم يمرر عملية اليوم.
- إذا كانت الحالة أقدم من اليوم المحلي السابق، لا يعيد النظام استخدامها؛ يبدأ
  من نطاق كامل غير معلوم لليوم السابق، ولا يدعي إعادة تشغيل العمليات الأقدم،
  لكنه يمرر عمليات اليوم الحالي.

غياب سجل الري لا يثبت أن المزرعة لم تُروَ؛ إنه يعني فقط عدم وجود عملية ري
مسجلة في ذلك اليوم.


صيغة العملية المطبّعة تتضمن `operation_id` و`farm_id` و`plot_id` الاختياري
و`type` ووقتاً يتضمن المنطقة الزمنية `occurred_at` و`water_depth_mm`
الاختياري و`quantity_basis`. لا تمرر العمليات الخاصة بحقل معين إلى ميزان
المزرعة العام؛ تطبق فقط عند تحديد الحقل المطابق في حالة ميزان الماء.


- يعرض التقييم `stage_climate_context` لمتوسطات RHmin والرياح على مستوى مرحلة النمو عندما تكون نافذة المرحلة محسومة. المتوسطات أثناء استمرار المرحلة موسومة `PROVISIONAL_STAGE_TO_DATE` ولا تستخدم كمتوسط مرحلة مكتمل أو كتوصية ري.


### معاملات Kc المعدلة مناخياً

يعرض التقييم `evidence.climate_adjusted_crop_coefficients` عند توفر مرجع
للمحصول. لا يستخدم إلا متوسطات مكتملة وموثقة لمرحلة منتصف الموسم ونهايته
من ERA5-Seamless، ويطبق لكل مرحلة معادلتها المستقلة من نسخة FAO-56 المنقحة
لعام 2025.

- لا تستخدم المتوسطات المؤقتة أو السجلات ذات الفجوات لتعديل Kc.
- يحافظ النظام على نطاقات Kc وارتفاع النبات وسيناريوهات الإدارة ولا يختار
  قيمة وسطية اعتباطية.
- ارتفاع النبات هنا مرجع منشور وليس قياساً من المزرعة.
- إذا اكتملت بيانات منتصف الموسم فقط، يمكن إظهار تعديل Kc_mid مع إبقاء
  Kc_end غير محسوم إلى أن تكتمل بيانات نهاية الموسم.
- تظل النتيجة مرجعية فقط ولا تصدر توصية ري أو كمية مياه.

التفاصيل والمعادلات وحدود التطبيق في
`docs/CROP_KC_CLIMATE_ADJUSTMENT_AR.md`.

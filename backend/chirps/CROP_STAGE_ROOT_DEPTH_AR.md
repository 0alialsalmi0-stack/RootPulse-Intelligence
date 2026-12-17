# مرجع عمق الجذور حسب مرحلة نمو المحصول

## ما الذي أُضيف؟

أضيفت دالة مرجعية مستقلة في \`crop_stage_root_depth.py\` للمحاصيل السنوية التي لها تطابق واضح مع إعدادات AquaCrop ذات التقويم اليومي:

- الذرة الشامية \`MAIZE_GRAIN\` ← \`Maize\`
- الذرة الرفيعة \`SORGHUM_GRAIN\` ← \`Sorghum\`
- القمح الربيعي \`WHEAT_SPRING\` ← \`Wheat\`
- البطاطس \`POTATO\` ← \`Potato\`
- الطماطم \`TOMATO\` ← \`Tomato\`

لم تتم إضافة منحنيات عامة للسمسم أو البطيخ أو الأشجار أو المحاصيل المعمرة أو المحاصيل التي لا تملك تطابقاً واضحاً. هذه الحالات تعيد حالة غير مدعومة بدلاً من تخمين منحنى.

## طريقة الحساب

تتبع الدالة صيغة توسع منطقة الجذور في دليل AquaCrop:

\[
Z = Z_0 + (Z_x-Z_0)
\left(\frac{t-t_0/2}{t_x-t_0/2}\right)^{1/n}
\]

وتستخدم إعدادات AquaCrop المنشورة للمحصول: \`Zmin\` و\`Zmax\` و\`EmergenceCD\` و\`MaxRootingCD\` و\`fshape_r\`. كما تستخدم قيمة البرنامج الافتراضية \`PctZmin=70\%\` لتحديد نقطة بداية منحنى التوسع، وتطبق الحد الأدنى الفعال \`Zmin\`.

تُرجع الدالة نطاقاً لا قيمة وحيدة:
- الحد الأدنى: \`Zmin\`.
- الحد الأعلى: عمق الجذور المحتمل من منحنى AquaCrop في يوم النمو المطلوب.

الحد الأعلى يمثل توسعاً محتملاً في ظروف ملائمة، وليس ضماناً بأن الجذور وصلت إليه. الإجهاد المائي وطبقات التربة المقيدة وجفاف التربة العميقة ومنسوب المياه الجوفية قد تبطئ التوسع الفعلي.

## ضوابط التربة وعدم الاستقراء

إذا تجاوز \`Zmax\` عمق ملف التربة المتاح، تعيد الدالة \`DEFERRED_SOIL_PROFILE_TOO_SHALLOW\` ولا تقص العمق بصمت ولا تستقرئ خصائص التربة أسفل الملف. لهذا السبب، مرجع الذرة الشامية الحالي لا يُستخدم مع ملف SoilGrids الذي ينتهي عند 2 متر، لأن \`Zmax=2.3m\`.

## حدود الاستخدام

- هذه قيم افتراضية مرجعية من AquaCrop وليست قياسات محلية لأصناف اليمن.
- لا يوجد في هذه المرحلة ربط تلقائي بمحرك إعادة بناء ميزان الماء؛ يجب تمرير النطاق اليومي لاحقاً إلى بناء TAW من طبقات التربة.
- لا يُستخدم هذا المرجع وحده لإصدار توصية ري.
- لا تُحوّل القيم إلى دقة ميدانية أو مستوى ثقة إحصائي.

## المصادر والإسناد

1. FAO, *AquaCrop Reference Manual, Chapter 3 – Calculation Procedures*, Version 7.2, August 2024, Section 3.6.2 (root-zone expansion equation): https://www.fao.org/media/docs/aquacroplibraries/default-document-library/chapter3aquacropversion7-2.pdf
2. AquaCrop open-source crop parameter file, pinned commit \`0a80c7be932c855705dbbcdf0c7b8a5d673cc6fe\`: https://github.com/aquacropos/aquacrop/blob/0a80c7be932c855705dbbcdf0c7b8a5d673cc6fe/aquacrop/entities/crops/crop_params.py
3. AquaCrop crop-class defaults, pinned commit \`ce9a4d801fb1b9ee44addd8354e7da64c38791a3\`: https://github.com/aquacropos/aquacrop/blob/ce9a4d801fb1b9ee44addd8354e7da64c38791a3/aquacrop/entities/crop.py
4. AquaCrop root-development implementation, pinned commit \`d4d109d6fd0ca025307f3844df81024a892cd428\`: https://github.com/aquacropos/aquacrop/blob/d4d109d6fd0ca025307f3844df81024a892cd428/aquacrop/solution/root_development.py

AquaCrop source repository is distributed under Apache License 2.0. RootPulse uses the referenced parameter values with attribution; it does not bundle the AquaCrop software.

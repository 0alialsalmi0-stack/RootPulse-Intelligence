package com.rootpulse.intelligence.science;

import java.util.Locale;

/**
 * Converts weather-provider evidence into a farmer-readable, non-operational
 * explanation. Weather forecasts alone must never be treated as a measured
 * root-zone water balance or as authority for irrigation amounts.
 */
public final class FarmWeatherNarrative {

    private FarmWeatherNarrative() {
    }

    public static String build(
            String cropCode,
            String localDate,
            Double et0MmPerDay,
            Double rawPrecipitationMm,
            Double minimumTemperatureC,
            Double maximumTemperatureC
    ) {
        return build(
                cropCode, null, localDate, et0MmPerDay,
                rawPrecipitationMm, minimumTemperatureC, maximumTemperatureC
        );
    }

    public static String build(
            String cropCode,
            String cropNameArabic,
            String localDate,
            Double et0MmPerDay,
            Double rawPrecipitationMm,
            Double minimumTemperatureC,
            Double maximumTemperatureC
    ) {
        validateNonNegativeFinite(et0MmPerDay, "ET0");
        validateNonNegativeFinite(rawPrecipitationMm, "Precipitation");
        validateFinite(minimumTemperatureC, "Minimum temperature");
        validateFinite(maximumTemperatureC, "Maximum temperature");

        if (minimumTemperatureC != null && maximumTemperatureC != null
                && minimumTemperatureC > maximumTemperatureC) {
            throw new IllegalArgumentException(
                    "Minimum temperature cannot exceed maximum temperature."
            );
        }

        String crop = cropCode == null || cropCode.trim().isEmpty()
                ? "غير محدد" : cropCode.trim();
        String date = localDate == null || localDate.trim().isEmpty()
                ? "غير متاح" : localDate.trim();

        StringBuilder report = new StringBuilder();
        report.append("قراءة الطقس للمزرعة\n");
        String displayCropName = cropNameArabic == null || cropNameArabic.trim().isEmpty()
                ? crop : cropNameArabic.trim();
        report.append("المحصول المسجل: ").append(displayCropName);
        if (!displayCropName.equals(crop)) {
            report.append(" (").append(crop).append(")");
        }
        report.append("\n");
        if (!displayCropName.equals(crop)) {
            report.append("اسم المحصول العربي من كتالوج المراجع؛ لم تُستخدم معاملات الكتالوج لحساب توصية ري في هذا التقييم.\n");
        }
        report.append("التاريخ المحلي: ").append(date).append("\n\n");
        report.append("ماذا تخبرنا البيانات؟\n");

        if (et0MmPerDay == null) {
            report.append("• تقدير ET0 غير متاح لهذا اليوم. لا يمكن تقييم الطلب التبخري من هذه الاستجابة.\n");
        } else {
            report.append("• الطلب التبخري الجوي المرجعي (ET0): ")
                    .append(number(et0MmPerDay))
                    .append(" مم/يوم. هذا مؤشر للغلاف الجوي على سطح مرجعي، وليس كمية الماء التي يحتاجها محصولك مباشرة.\n");
        }

        if (rawPrecipitationMm == null) {
            report.append("• توقع الهطول غير متاح.\n");
        } else {
            report.append("• الهطول المتوقع: ")
                    .append(number(rawPrecipitationMm))
                    .append(" مم. هذه كمية مطر خام متوقعة، وليست قياسًا ميدانيًا أو مطرًا فعالًا يمكن خصمه مباشرة من ميزان مياه التربة.\n");
        }

        if (minimumTemperatureC != null && maximumTemperatureC != null) {
            report.append("• نطاق الحرارة المتوقع: ")
                    .append(number(minimumTemperatureC))
                    .append(" إلى ")
                    .append(number(maximumTemperatureC))
                    .append(" درجة مئوية.\n");
        } else {
            report.append("• نطاق الحرارة غير مكتمل في بيانات اليوم.\n");
        }

        report.append("\nما الذي يمكنك فعله الآن؟\n");
        report.append("1. تابع مزرعتك كالمعتاد، وإذا لاحظت تغيراً واضحاً في النبات أو التربة فسجّل ملاحظة بسيطة. لا تحتاج إلى إدخال قياسات علمية.\n");
        report.append("2. لا تغيّر موعد الري اعتماداً على توقع الطقس وحده؛ هذه البيانات الجوية لا تكفي وحدها لتحديد احتياج الجذور للماء.\n");
        if (rawPrecipitationMm != null && rawPrecipitationMm > 0.0) {
            report.append("3. بعد هطول المطر فعليًا، تحقّق من الكمية الفعلية إن أمكن، ثم سجّلها في سجل المزرعة. لا تعتمد على توقع المطر وحده.\n");
        } else {
            report.append("3. يمكنك تسجيل أي ري أو مطر فعلي من سجل المزرعة إذا رغبت.\n");
        }

        report.append("\nحدود هذا التقييم\n");
        report.append("المتاح هنا توقعات جوية فقط. لا تتوفر في هذا التقييم قراءة مباشرة لرطوبة منطقة الجذور أو سجل مكتمل للري الفعلي والمطر الفعال وخصائص التربة. لذلك لا يمكن تحديد كمية الري أو موعده أو مدة تشغيل المضخة من هذه البيانات وحدها.\n");
        report.append("درجة الثقة: محدودة — تقييم جوي أولي، وليس تشخيصًا كاملًا لحالة المحصول.");
        return report.toString();
    }

    private static String number(Double value) {
        return String.format(Locale.ROOT, "%.1f", value);
    }

    private static void validateNonNegativeFinite(Double value, String name) {
        validateFinite(value, name);
        if (value != null && value < 0.0) {
            throw new IllegalArgumentException(name + " cannot be negative.");
        }
    }

    private static void validateFinite(Double value, String name) {
        if (value != null && (Double.isNaN(value) || Double.isInfinite(value))) {
            throw new IllegalArgumentException(name + " must be finite.");
        }
    }
}

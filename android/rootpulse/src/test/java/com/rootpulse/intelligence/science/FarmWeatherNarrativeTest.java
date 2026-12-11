package com.rootpulse.intelligence.science;

import org.junit.Test;

import static org.junit.Assert.*;

public class FarmWeatherNarrativeTest {

    @Test
    public void explainsForecastValuesWithoutCallingEt0CropWaterNeed() {
        String report = FarmWeatherNarrative.build(
                "TOMATO", "2026-12-10", 5.2, 4.5, 21.0, 32.0
        );

        assertTrue(report.contains("المحصول المسجل: TOMATO"));
        assertTrue(report.contains("5.2 مم/يوم"));
        assertTrue(report.contains("ليس كمية الماء التي يحتاجها محصولك مباشرة"));
        assertTrue(report.contains("4.5 مم"));
        assertTrue(report.contains("ليست"));
        assertTrue(report.contains("لا تتوفر في هذا التقييم قراءة مباشرة لرطوبة منطقة الجذور"));
        assertTrue(report.contains("لا تحتاج إلى إدخال قياسات علمية"));
        assertFalse(report.contains("بالحساس"));
        assertTrue(report.contains("درجة الثقة: محدودة"));
        assertTrue(report.contains("لا يمكن تحديد كمية الري"));
    }

    @Test
    public void displaysArabicCropNameWithoutApplyingUnverifiedCropCoefficients() {
        String report = FarmWeatherNarrative.build(
                "TOMATO", "الطماطم", "2026-12-10",
                5.2, 0.0, 21.0, 32.0
        );

        assertTrue(report.contains("المحصول المسجل: الطماطم (TOMATO)"));
        assertTrue(report.contains("لم تُستخدم معاملات الكتالوج لحساب توصية ري"));
        assertTrue(report.contains("درجة الثقة: محدودة"));
    }

    @Test
    public void fallsBackToRegisteredCropCodeWhenArabicNameIsUnavailable() {
        String report = FarmWeatherNarrative.build(
                "UNKNOWN_CROP", null, "2026-12-10",
                3.0, 0.0, 20.0, 30.0
        );

        assertTrue(report.contains("المحصول المسجل: UNKNOWN_CROP"));
        assertFalse(report.contains("null"));
    }

    @Test
    public void handlesMissingWeatherValuesWithoutInventingDefaults() {
        String report = FarmWeatherNarrative.build(
                "WHEAT", "2026-12-10", null, null, null, null
        );

        assertTrue(report.contains("ET0 غير متاح"));
        assertTrue(report.contains("توقع الهطول غير متاح"));
        assertTrue(report.contains("نطاق الحرارة غير مكتمل"));
        assertFalse(report.contains("0.0 مم/يوم"));
    }

    @Test
    public void distinguishesForecastRainFromObservedEffectiveRain() {
        String report = FarmWeatherNarrative.build(
                "DATE_PALM", "2026-12-10", 4.1, 2.0, 18.0, 29.0
        );

        assertTrue(report.contains("تحقق من الكمية الفعلية"));
        assertTrue(report.contains("لا تعتمد على توقع المطر وحده"));
        assertTrue(report.contains("ليست قياسًا ميدانيًا أو مطرًا فعالًا"));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNegativeEt0() {
        FarmWeatherNarrative.build("TOMATO", "2026-12-10",
                -1.0, 0.0, 20.0, 30.0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsInvertedTemperatureRange() {
        FarmWeatherNarrative.build("TOMATO", "2026-12-10",
                3.0, 0.0, 31.0, 20.0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNonFinitePrecipitation() {
        FarmWeatherNarrative.build("TOMATO", "2026-12-10",
                3.0, Double.NaN, 20.0, 30.0);
    }
}

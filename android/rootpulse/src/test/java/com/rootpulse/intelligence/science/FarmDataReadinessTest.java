package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.FarmProfile;
import org.junit.Test;

import static org.junit.Assert.*;

public class FarmDataReadinessTest {

    @Test
    public void identifiesMissingEvidenceWithoutInventingValues() {
        FarmProfile farm = FarmProfile.create(
                "مزرعة جديدة", null, null, 2.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );

        String report = FarmDataReadiness.build(farm);

        assertTrue(report.contains("الموقع غير مسجل"));
        assertTrue(report.contains("تاريخ الزراعة غير مسجل"));
        assertTrue(report.contains("FC وWP) غير متوفرة"));
        assertTrue(report.contains("طريقة الري غير محددة"));
        assertTrue(report.contains("معدل تدفق شبكة الري غير مسجل"));
        assertTrue(report.contains("لم تُربط بعد بملف المزرعة"));
        assertTrue(report.contains("ليس حكمًا على صحة المحصول"));
    }

    @Test
    public void treatsUserEnteredSoilParametersAsUnverified() {
        FarmProfile farm = FarmProfile.create(
                "مزرعة الوادي", 15.3694, 49.1659, 1.5, "DATE_PALM",
                "برحي", "2025-08-01", "Sandy loam",
                0.30, 0.15, "User-entered values",
                "DRIP", 3.5, 0.85, FarmProfile.LOCATION_MANUAL
        );

        String report = FarmDataReadiness.build(farm);

        assertTrue(report.contains("موقع المزرعة مسجل"));
        assertTrue(report.contains("تاريخ الزراعة مسجل"));
        assertTrue(report.contains("مدخلة لكنها غير متحققة مستقلًا"));
        assertTrue(report.contains("لا تُعامل كقياسات مخبرية مؤكدة"));
        assertTrue(report.contains("سجل كميات ومواعيد الري"));
        assertTrue(report.contains("لا يمكن تقدير زمن تشغيل المضخة")
                == false);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNullFarmProfile() {
        FarmDataReadiness.build(null);
    }
}

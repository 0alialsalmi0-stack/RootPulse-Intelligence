package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.FarmOperation;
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
        assertTrue(report.contains("لا تظهر عملية ري ضمن أحدث السجلات المعروضة"));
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
        assertTrue(report.contains("لا تظهر عملية ري ضمن أحدث السجلات المعروضة"));
        assertTrue(report.contains("لا يمكن تقدير زمن تشغيل المضخة")
                == false);
    }

    @Test
    public void reportsPresenceOfObservedOperationsWithoutTreatingThemAsVerified() {
        FarmProfile farm = FarmProfile.create(
                "مزرعة الوادي", null, null, 1.0, "DATE_PALM",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        java.util.List<FarmOperation> operations = java.util.Arrays.asList(
                FarmOperation.create(
                        farm.getFarmId(), FarmOperation.Type.IRRIGATION,
                        1765000000000L, 6.0,
                        FarmOperation.QuantityBasis.ESTIMATED,
                        "تقدير المزارع", ""
                ),
                FarmOperation.create(
                        farm.getFarmId(), FarmOperation.Type.OBSERVED_RAINFALL,
                        1765001000000L, 4.0,
                        FarmOperation.QuantityBasis.MEASURED,
                        "مقياس مطر", ""
                )
        );

        String report = FarmDataReadiness.build(farm, operations);

        assertTrue(report.contains("تظهر عملية ري ضمن أحدث السجلات المعروضة"));
        assertTrue(report.contains("أساس الكمية ومصدرها"));
        assertTrue(report.contains("تظهر أمطار مرصودة ضمن أحدث السجلات"));
        assertTrue(report.contains("قياسات رطوبة منطقة الجذور المباشرة غير مرتبطة"));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNullFarmProfile() {
        FarmDataReadiness.build(null);
    }
}

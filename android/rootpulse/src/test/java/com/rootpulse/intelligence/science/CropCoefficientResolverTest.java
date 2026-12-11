package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;

import org.junit.Test;

import static org.junit.Assert.*;

public class CropCoefficientResolverTest {

    private static final String CATALOG_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST\","
            + "\"region\":\"Hadramout\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"operational_use_allowed\":false,"
            + "\"sources\":[{\"id\":\"FAO\",\"citation\":\"FAO56\"}],"
            + "\"crops\":["
            + "{"
            + "\"code\":\"MAIZE\","
            + "\"name_ar\":\"ذرة\","
            + "\"name_en\":\"Maize\","
            + "\"kc_ini\":{\"value\":0.3},"
            + "\"kc_mid\":{\"value\":1.2},"
            + "\"kc_end\":{\"values\":[0.3,0.65]},"
            + "\"root_depth_m\":{\"min\":0.6,\"max\":1.5},"
            + "\"p_at_etc_5\":0.5,"
            + "\"crop_height_m\":{\"min\":2.5,\"max\":3.5},"
            + "\"sources\":[\"FAO\"]"
            + "},"
            + "{"
            + "\"code\":\"DATE_PALM\","
            + "\"name_ar\":\"نخيل\","
            + "\"name_en\":\"Date palm\","
            + "\"kc_ini\":null,"
            + "\"kc_mid\":null,"
            + "\"kc_end\":null,"
            + "\"root_depth_m\":null,"
            + "\"p_at_etc_5\":0.5,"
            + "\"crop_height_m\":null,"
            + "\"sources\":[\"FAO\"],"
            + "\"management_scenarios\":[{"
            + "\"id\":\"young\","
            + "\"label\":\"Young date palms\","
            + "\"conditions\":\"Age below 10 years\","
            + "\"kc_ini\":{\"value\":0.45},"
            + "\"kc_mid\":{\"value\":0.45},"
            + "\"kc_end\":{\"value\":0.45},"
            + "\"ground_cover_fraction\":{\"min\":0.0,\"max\":0.2},"
            + "\"crop_height_m\":{\"min\":0.0,\"max\":4.0},"
            + "\"plant_density_per_ha\":null,"
            + "\"plant_age_years\":{\"min\":0.0,\"max\":10.0},"
            + "\"source_id\":\"FAO\""
            + "}]"
            + "}"
            + "]"
            + "}";

    private CropReferenceRecord crop(String code) {
        return CropReferenceCatalog.fromJson(CATALOG_JSON).findCrop(code);
    }

    @Test
    public void rejectsPendingKcReferenceForOperationalResolution() {
        String pendingCatalog = CATALOG_JSON.replace(
                "\\"kc_mid\\":{\\"value\\":1.2}",
                "\\"kc_mid\\":{\\"value\\":1.2,\\"kind\\":\\"PENDING\\"}"
        );
        CropReferenceRecord pendingCrop =
                CropReferenceCatalog.fromJson(pendingCatalog).findCrop("MAIZE");

        try {
            CropCoefficientResolver.resolve(
                    pendingCrop,
                    null,
                    CropCoefficientResolver.GrowthStage.INITIAL,
                    null,
                    null,
                    null,
                    null
            );
            fail("Pending reference must not be used operationally.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("not validated"));
        }
    }

    @Test
    public void acceptsPublishedFao56KcReference() {
        String validatedCatalog = CATALOG_JSON.replace(
                "\\"kc_mid\\":{\\"value\\":1.2}",
                "\\"kc_mid\\":{\\"value\\":1.2,\\"kind\\":\\"FAO56_REV1_2025_TABLE_6_2_STANDARD\\"}"
        );
        CropReferenceRecord validatedCrop =
                CropReferenceCatalog.fromJson(validatedCatalog).findCrop("MAIZE");

        CropCoefficientResolver.ResolvedCoefficient result =
                CropCoefficientResolver.resolve(
                        validatedCrop,
                        null,
                        CropCoefficientResolver.GrowthStage.MID,
                        null,
                        3.0,
                        3.0,
                        35.0
                );

        assertEquals(1.20, result.getBaseKc(), 0.000001);
    }

    @Test
    public void appliesFaoClimateCorrectionToKcMid() {
        CropCoefficientResolver.ResolvedCoefficient result =
                CropCoefficientResolver.resolve(
                        crop("MAIZE"),
                        null,
                        CropCoefficientResolver.GrowthStage.MID,
                        null,
                        3.0,
                        3.0,
                        35.0
                );

        assertEquals(1.20, result.getBaseKc(), 0.000001);
        assertEquals(0.08, result.getClimateAdjustment(), 0.000001);
        assertEquals(1.28, result.getAdjustedKc(), 0.000001);
        assertEquals("FAO", result.getSourceId());
    }

    @Test
    public void initialKcDoesNotRequireClimateOrCropHeight() {
        CropCoefficientResolver.ResolvedCoefficient result =
                CropCoefficientResolver.resolve(
                        crop("MAIZE"),
                        null,
                        CropCoefficientResolver.GrowthStage.INITIAL,
                        null,
                        null,
                        null,
                        null
                );

        assertEquals(0.30, result.getAdjustedKc(), 0.000001);
        assertEquals(0.0, result.getClimateAdjustment(), 0.000001);
        assertNull(result.getCropHeightMeters());
    }

    @Test
    public void requiresExplicitSelectionForHarvestConditionAlternatives() {
        try {
            CropCoefficientResolver.resolve(
                    crop("MAIZE"),
                    null,
                    CropCoefficientResolver.GrowthStage.END,
                    null,
                    3.0,
                    2.0,
                    45.0
            );
            fail("Expected conditional Kc selection to be required.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("explicit value"));
        }
    }

    @Test
    public void acceptsOnlyPublishedKcAlternatives() {
        CropCoefficientResolver.ResolvedCoefficient result =
                CropCoefficientResolver.resolve(
                        crop("MAIZE"),
                        null,
                        CropCoefficientResolver.GrowthStage.END,
                        0.65,
                        3.0,
                        2.0,
                        45.0
                );

        assertEquals(0.65, result.getAdjustedKc(), 0.000001);

        try {
            CropCoefficientResolver.resolve(
                    crop("MAIZE"),
                    null,
                    CropCoefficientResolver.GrowthStage.END,
                    0.80,
                    3.0,
                    2.0,
                    45.0
            );
            fail("Expected out-of-list Kc value to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("published alternatives"));
        }
    }

    @Test
    public void orchardRequiresExplicitMatchingManagementScenario() {
        try {
            CropCoefficientResolver.resolve(
                    crop("DATE_PALM"),
                    null,
                    CropCoefficientResolver.GrowthStage.MID,
                    null,
                    3.0,
                    2.0,
                    45.0
            );
            fail("Expected orchard scenario to be required.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("management scenario"));
        }
    }

    @Test
    public void resolvesDatePalmScenarioAndPreservesSource() {
        CropCoefficientResolver.ResolvedCoefficient result =
                CropCoefficientResolver.resolve(
                        crop("DATE_PALM"),
                        "young",
                        CropCoefficientResolver.GrowthStage.MID,
                        null,
                        3.0,
                        2.0,
                        45.0
                );

        assertEquals(0.45, result.getBaseKc(), 0.000001);
        assertEquals(0.45, result.getAdjustedKc(), 0.000001);
        assertEquals("young", result.getManagementScenarioId());
        assertEquals("FAO", result.getSourceId());
    }

    @Test
    public void rejectsCropHeightOutsidePublishedRange() {
        try {
            CropCoefficientResolver.resolve(
                    crop("MAIZE"),
                    null,
                    CropCoefficientResolver.GrowthStage.MID,
                    null,
                    4.0,
                    2.0,
                    45.0
            );
            fail("Expected crop height outside range to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("outside the reference range"));
        }
    }

    @Test
    public void rejectsMissingClimateInputsForMidStage() {
        try {
            CropCoefficientResolver.resolve(
                    crop("MAIZE"),
                    null,
                    CropCoefficientResolver.GrowthStage.MID,
                    null,
                    3.0,
                    null,
                    45.0
            );
            fail("Expected missing wind input to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("Wind speed"));
        }
    }
}

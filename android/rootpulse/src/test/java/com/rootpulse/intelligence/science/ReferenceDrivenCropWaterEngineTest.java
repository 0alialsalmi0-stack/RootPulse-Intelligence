package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.reference.CropReferenceCatalog;
import com.rootpulse.intelligence.data.reference.CropReferenceCatalog.CropReferenceRecord;
import com.rootpulse.intelligence.models.SoilProfile;

import org.junit.Test;

import static org.junit.Assert.*;

public class ReferenceDrivenCropWaterEngineTest {

    private static final String CATALOG_JSON =
            "{"
            + "\"schema_version\":\"1.0.0\","
            + "\"catalog_id\":\"TEST\","
            + "\"region\":\"Hadramout\","
            + "\"status\":\"REFERENCE_ONLY\","
            + "\"operational_use_allowed\":false,"
            + "\"sources\":[{\"id\":\"FAO\",\"citation\":\"FAO56\"}],"
            + "\"crops\":[{"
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
            + "}]"
            + "}";

    private CropReferenceRecord maize() {
        return CropReferenceCatalog.fromJson(CATALOG_JSON)
                .findCrop("MAIZE");
    }

    private SoilProfile measuredSoil() {
        return new SoilProfile(
                "PLOT-001",
                SoilProfile.SoilType.LOAM,
                0.30,
                0.15,
                12.0,
                1.35,
                SoilProfile.ParameterQuality.LABORATORY_MEASURED,
                SoilProfile.ParameterQuality.LABORATORY_MEASURED,
                SoilProfile.ParameterQuality.FIELD_MEASURED,
                SoilProfile.ParameterQuality.LABORATORY_MEASURED,
                "Soil laboratory report SOIL-001",
                "Synthetic test fixture only"
        );
    }

    private ReferenceDrivenCropWaterEngine.Input validInput() {
        return new ReferenceDrivenCropWaterEngine.Input(
                maize(),
                null,
                CropCoefficientResolver.GrowthStage.MID,
                null,
                3.0,
                5.0,
                2.0,
                45.0,
                null,
                1.0,
                ReferenceDrivenCropWaterEngine.RootDepthEvidenceType.PUBLISHED_REFERENCE_SELECTED,
                "FAO56 Table 6.2; field root-depth observation",
                measuredSoil(),
                60.0,
                0.0,
                0.0
        );
    }

    @Test
    public void connectsKcEtcDepletionAndRootZoneBalance() {
        ReferenceDrivenCropWaterEngine.Assessment result =
                ReferenceDrivenCropWaterEngine.assess(validInput());

        assertEquals(1.20, result.coefficient.getAdjustedKc(), 0.000001);
        assertEquals(6.0, result.etcMmPerDay, 0.000001);
        assertEquals(0.46, result.depletionFraction.getAdjustedP(), 0.000001);
        assertEquals(150.0, result.waterBalance.totalAvailableWaterMm, 0.000001);
        assertEquals(69.0, result.waterBalance.readilyAvailableWaterMm, 0.000001);
        assertEquals(66.0, result.waterBalance.newDepletionMm, 0.000001);
        assertFalse(result.waterBalance.irrigationRequired);
        assertFalse(result.isOperationalRecommendationAllowed());
        assertTrue(result.isSoilHydraulicsFieldMeasured());
    }

    @Test
    public void triggersIrrigationAtReadilyAvailableWaterThreshold() {
        ReferenceDrivenCropWaterEngine.Input base = validInput();
        ReferenceDrivenCropWaterEngine.Input input =
                new ReferenceDrivenCropWaterEngine.Input(
                        base.crop,
                        base.managementScenarioId,
                        base.growthStage,
                        base.selectedKc,
                        base.selectedCropHeightMeters,
                        base.et0MmPerDay,
                        base.windSpeedAt2mMetersPerSecond,
                        base.minimumRelativeHumidityPercent,
                        base.selectedReferenceP,
                        base.selectedRootDepthMeters,
                        base.rootDepthEvidenceType,
                        base.rootDepthEvidenceSource,
                        base.soil,
                        70.0,
                        0.0,
                        0.0
                );

        ReferenceDrivenCropWaterEngine.Assessment result =
                ReferenceDrivenCropWaterEngine.assess(input);

        assertTrue(result.waterBalance.irrigationRequired);
        assertEquals(80.0 / 81.0,
                result.waterBalance.waterStressCoefficient, 0.000001);
        assertEquals(6.0 * (80.0 / 81.0),
                result.waterBalance.actualCropEvapotranspirationMm, 0.000001);
        assertEquals(70.0 + (6.0 * (80.0 / 81.0)),
                result.waterBalance.netIrrigationToRefillMm, 0.000001);
    }

    @Test
    public void usesOnlyExplicitEffectiveRainfallInput() {
        ReferenceDrivenCropWaterEngine.Input base = validInput();
        ReferenceDrivenCropWaterEngine.Input input =
                new ReferenceDrivenCropWaterEngine.Input(
                        base.crop,
                        base.managementScenarioId,
                        base.growthStage,
                        base.selectedKc,
                        base.selectedCropHeightMeters,
                        base.et0MmPerDay,
                        base.windSpeedAt2mMetersPerSecond,
                        base.minimumRelativeHumidityPercent,
                        base.selectedReferenceP,
                        base.selectedRootDepthMeters,
                        base.rootDepthEvidenceType,
                        base.rootDepthEvidenceSource,
                        base.soil,
                        60.0,
                        4.0,
                        0.0
                );

        ReferenceDrivenCropWaterEngine.Assessment result =
                ReferenceDrivenCropWaterEngine.assess(input);

        // Previous depletion + ETc - effective rainfall = 62 mm.
        assertEquals(62.0, result.waterBalance.newDepletionMm, 0.000001);
    }

    @Test
    public void rejectsMissingRootDepthEvidenceSource() {
        ReferenceDrivenCropWaterEngine.Input base = validInput();
        ReferenceDrivenCropWaterEngine.Input input =
                new ReferenceDrivenCropWaterEngine.Input(
                        base.crop,
                        base.managementScenarioId,
                        base.growthStage,
                        base.selectedKc,
                        base.selectedCropHeightMeters,
                        base.et0MmPerDay,
                        base.windSpeedAt2mMetersPerSecond,
                        base.minimumRelativeHumidityPercent,
                        base.selectedReferenceP,
                        base.selectedRootDepthMeters,
                        ReferenceDrivenCropWaterEngine.RootDepthEvidenceType.PUBLISHED_REFERENCE_SELECTED,
                        "",
                        base.soil,
                        base.previousDepletionMm,
                        base.effectiveRainfallMm,
                        base.netIrrigationMm
                );

        try {
            ReferenceDrivenCropWaterEngine.assess(input);
            fail("Expected root-depth evidence source to be required.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("evidence source"));
        }
    }

    @Test
    public void rejectsRootDepthOutsideCropReferenceRange() {
        ReferenceDrivenCropWaterEngine.Input base = validInput();
        ReferenceDrivenCropWaterEngine.Input input =
                new ReferenceDrivenCropWaterEngine.Input(
                        base.crop,
                        base.managementScenarioId,
                        base.growthStage,
                        base.selectedKc,
                        base.selectedCropHeightMeters,
                        base.et0MmPerDay,
                        base.windSpeedAt2mMetersPerSecond,
                        base.minimumRelativeHumidityPercent,
                        base.selectedReferenceP,
                        2.0,
                        ReferenceDrivenCropWaterEngine.RootDepthEvidenceType.FIELD_MEASURED,
                        "Field root observation record",
                        base.soil,
                        base.previousDepletionMm,
                        base.effectiveRainfallMm,
                        base.netIrrigationMm
                );

        try {
            ReferenceDrivenCropWaterEngine.assess(input);
            fail("Expected root depth outside the reference range to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("outside the published"));
        }
    }

    @Test
    public void keepsUserEnteredSoilValuesNonMeasured() {
        SoilProfile unverifiedSoil = new SoilProfile(
                "PLOT-UNVERIFIED",
                SoilProfile.SoilType.LOAM,
                0.30,
                0.15,
                null,
                null,
                SoilProfile.ParameterQuality.USER_ENTERED_UNVERIFIED,
                SoilProfile.ParameterQuality.USER_ENTERED_UNVERIFIED,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                "User-entered values; source not independently verified",
                "Synthetic test fixture"
        );

        ReferenceDrivenCropWaterEngine.Input base = validInput();
        ReferenceDrivenCropWaterEngine.Input input =
                new ReferenceDrivenCropWaterEngine.Input(
                        base.crop,
                        base.managementScenarioId,
                        base.growthStage,
                        base.selectedKc,
                        base.selectedCropHeightMeters,
                        base.et0MmPerDay,
                        base.windSpeedAt2mMetersPerSecond,
                        base.minimumRelativeHumidityPercent,
                        base.selectedReferenceP,
                        base.selectedRootDepthMeters,
                        base.rootDepthEvidenceType,
                        base.rootDepthEvidenceSource,
                        unverifiedSoil,
                        base.previousDepletionMm,
                        base.effectiveRainfallMm,
                        base.netIrrigationMm
                );

        ReferenceDrivenCropWaterEngine.Assessment result =
                ReferenceDrivenCropWaterEngine.assess(input);

        assertFalse(result.isSoilHydraulicsFieldMeasured());
        assertEquals(
                SoilProfile.ParameterQuality.USER_ENTERED_UNVERIFIED,
                result.fieldCapacityQuality
        );
        assertFalse(result.isOperationalRecommendationAllowed());
    }

    @Test
    public void rejectsUnknownSoilWaterRetention() {
        SoilProfile unknownSoil = new SoilProfile(
                "PLOT-UNKNOWN",
                SoilProfile.SoilType.UNKNOWN,
                null,
                null,
                null,
                null,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                "",
                "No measurements"
        );

        ReferenceDrivenCropWaterEngine.Input base = validInput();
        ReferenceDrivenCropWaterEngine.Input input =
                new ReferenceDrivenCropWaterEngine.Input(
                        base.crop,
                        base.managementScenarioId,
                        base.growthStage,
                        base.selectedKc,
                        base.selectedCropHeightMeters,
                        base.et0MmPerDay,
                        base.windSpeedAt2mMetersPerSecond,
                        base.minimumRelativeHumidityPercent,
                        base.selectedReferenceP,
                        base.selectedRootDepthMeters,
                        base.rootDepthEvidenceType,
                        base.rootDepthEvidenceSource,
                        unknownSoil,
                        base.previousDepletionMm,
                        base.effectiveRainfallMm,
                        base.netIrrigationMm
                );

        try {
            ReferenceDrivenCropWaterEngine.assess(input);
            fail("Expected unknown soil retention to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("field capacity"));
        }
    }
}

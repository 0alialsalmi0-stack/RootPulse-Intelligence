package com.rootpulse.intelligence.models;

import org.junit.Test;

import static org.junit.Assert.*;

public class FarmProfileTest {

    private FarmProfile validFarm() {
        return FarmProfile.create(
                "مزرعة الوادي",
                15.3694,
                49.1659,
                1.5,
                "date_palm",
                "برحي",
                "2025-08-01",
                "Sandy loam",
                0.30,
                0.15,
                "User-entered soil lab reference; not independently verified",
                "DRIP",
                3.5,
                0.85,
                FarmProfile.LOCATION_MANUAL
        );
    }


    @Test
    public void acceptsDeviceLocationProvenanceForApproximateProviderFix() {
        FarmProfile farm = FarmProfile.create(
                "Farm",
                14.5,
                49.1,
                1.0,
                "TOMATO",
                "",
                "",
                "",
                null,
                null,
                "",
                "",
                null,
                null,
                FarmProfile.LOCATION_DEVICE
        );

        assertEquals(FarmProfile.LOCATION_DEVICE, farm.getLocationSource());
    }

    @Test
    public void createsFarmWithValidatedAndNormalizedCropCode() {
        FarmProfile farm = validFarm();

        assertEquals("DATE_PALM", farm.getCropCode());
        assertEquals("مزرعة الوادي", farm.getName());
        assertEquals(1.5, farm.getAreaHectares(), 0.000001);
        assertEquals(0.30, farm.getFieldCapacity(), 0.000001);
        assertEquals(0.15, farm.getWiltingPoint(), 0.000001);
        assertEquals(FarmProfile.LOCATION_MANUAL, farm.getLocationSource());
        assertEquals("USER_ENTERED_UNVERIFIED", farm.getSoilParameterQuality());
        assertTrue(farm.getSoilParameterSource().contains("not independently verified"));
        assertTrue(farm.getCreatedAtEpochMillis() > 0);
    }

    @Test
    public void allowsUnknownOptionalScientificInputs() {
        FarmProfile farm = FarmProfile.create(
                "مزرعة جديدة",
                null,
                null,
                2.0,
                "TOMATO",
                "",
                "",
                "",
                null,
                null,
                "",
                "",
                null,
                null,
                FarmProfile.LOCATION_UNKNOWN
        );

        assertNull(farm.getLatitude());
        assertNull(farm.getLongitude());
        assertNull(farm.getFieldCapacity());
        assertNull(farm.getWiltingPoint());
        assertNull(farm.getFlowRateM3PerHour());
        assertNull(farm.getApplicationEfficiency());
    }

    @Test
    public void allowsUnknownFarmAreaUntilPlotBoundaryIsSaved() {
        FarmProfile farm = FarmProfile.create(
                "Farm with unknown area", null, null, null, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        assertNull(farm.getAreaHectares());
    }

    @Test
    public void rejectsOnlyOneCoordinate() {
        try {
            FarmProfile.create(
                    "Farm", 15.0, null, 1.0, "MAIZE",
                    "", "", "", null, null, "", "", null, null,
                    FarmProfile.LOCATION_MANUAL
            );
            fail("Expected coordinate pair validation.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("both be provided"));
        }
    }

    @Test
    public void rejectsCoordinatesOutsideWgs84() {
        try {
            FarmProfile.create(
                    "Farm", 95.0, 49.0, 1.0, "MAIZE",
                    "", "", "", null, null, "", "", null, null,
                    FarmProfile.LOCATION_MANUAL
            );
            fail("Expected invalid latitude to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("WGS84"));
        }
    }

    @Test
    public void rejectsInvalidSoilRetentionPair() {
        try {
            FarmProfile.create(
                    "Farm", null, null, 1.0, "MAIZE",
                    "", "", "", 0.15, 0.30, "manual", "", null, null,
                    FarmProfile.LOCATION_UNKNOWN
            );
            fail("Expected FC/WP ordering to be validated.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("WP < FC"));
        }
    }

    @Test
    public void rejectsSoilWaterValuesWithoutSource() {
        try {
            FarmProfile.create(
                    "Farm", null, null, 1.0, "MAIZE",
                    "", "", "", 0.30, 0.15, "", "", null, null,
                    FarmProfile.LOCATION_UNKNOWN
            );
            fail("Expected soil parameter source to be required.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("source description"));
        }
    }

    @Test
    public void rejectsIncompleteSoilRetentionPair() {
        try {
            FarmProfile.create(
                    "Farm", null, null, 1.0, "MAIZE",
                    "", "", "", 0.30, null, "", "", null, null,
                    FarmProfile.LOCATION_UNKNOWN
            );
            fail("Expected both FC and WP to be required together.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("both be provided"));
        }
    }

    @Test
    public void rejectsInvalidPlantingDate() {
        try {
            FarmProfile.create(
                    "Farm", null, null, 1.0, "MAIZE",
                    "", "2025-02-30", "", null, null, "", "", null, null,
                    FarmProfile.LOCATION_UNKNOWN
            );
            fail("Expected invalid calendar date to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("yyyy-MM-dd"));
        }
    }

    @Test
    public void rejectsEfficiencyOutsideFractionRange() {
        try {
            FarmProfile.create(
                    "Farm", null, null, 1.0, "MAIZE",
                    "", "", "", null, null, "", "", null, 1.2,
                    FarmProfile.LOCATION_UNKNOWN
            );
            fail("Expected efficiency greater than one to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("(0, 1]"));
        }
    }

    @Test
    public void rejectsNonPositiveFlowRate() {
        try {
            FarmProfile.create(
                    "Farm", null, null, 1.0, "MAIZE",
                    "", "", "", null, null, "", "", 0.0, null,
                    FarmProfile.LOCATION_UNKNOWN
            );
            fail("Expected zero flow to be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("positive"));
        }
    }
}

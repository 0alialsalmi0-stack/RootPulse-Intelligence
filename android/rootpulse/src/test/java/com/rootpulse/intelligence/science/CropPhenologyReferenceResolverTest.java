package com.rootpulse.intelligence.science;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.io.InputStream;
import java.util.Arrays;

public class CropPhenologyReferenceResolverTest {

    private InputStream catalog() {
        InputStream stream = getClass().getClassLoader()
                .getResourceAsStream("crop_phenology_reference.json");
        assertTrue("FAO-56 phenology reference asset must be on the test classpath.",
                stream != null);
        return stream;
    }

    @Test
    public void maizeStageResolvesFromPlantingDate() {
        CropPhenologyReferenceResolver.Result result =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "MAIZE_GRAIN", "2026-12-15", "2027-01-05");

        assertEquals("STAGE_RESOLVED", result.getStatus());
        assertEquals(Arrays.asList("INITIAL"), result.getPossibleStages());
        assertEquals(Integer.valueOf(21), result.getDaysAfterPlanting());
        assertFalse(result.isOperationalUseAllowed());
        assertTrue(result.isReferenceOnly());
    }

    @Test
    public void sorghumUsesAridMarchAprilReferenceWindow() {
        CropPhenologyReferenceResolver.Result result =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "SORGHUM_GRAIN", "2026-03-01", "2026-05-15");

        assertEquals("STAGE_RESOLVED", result.getStatus());
        assertEquals(Arrays.asList("MID_SEASON"), result.getPossibleStages());
    }

    @Test
    public void potatoDurationRangeRemainsAmbiguous() {
        CropPhenologyReferenceResolver.Result result =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "POTATO", "2026-11-01", "2027-01-30");

        assertEquals("STAGE_AMBIGUOUS", result.getStatus());
        assertTrue(result.getPossibleStages().contains("MID_SEASON"));
        assertTrue(result.getPossibleStages().contains("LATE_SEASON"));
    }

    @Test
    public void sorghumPublishedTotalConflictIsNotSilentlyCorrected() {
        CropPhenologyReferenceResolver.Result conflict =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "SORGHUM_GRAIN", "2026-03-01", "2026-07-14");

        assertEquals("REFERENCE_DURATION_CONFLICT", conflict.getStatus());
        assertNull(conflict.getPossibleStages().isEmpty()
                ? null : conflict.getPossibleStages().stream()
                .filter(stage -> !"REFERENCE_DURATION_CONFLICT".equals(stage))
                .findFirst().orElse(null));

        CropPhenologyReferenceResolver.Result completed =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "SORGHUM_GRAIN", "2026-03-01", "2026-07-24");
        assertEquals("REFERENCE_CYCLE_COMPLETE", completed.getStatus());
    }

    @Test
    public void missingPlantingDateDoesNotInventCurrentStage() {
        CropPhenologyReferenceResolver.Result result =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "MAIZE_GRAIN", null, "2026-12-17");

        assertEquals("PLANTING_DATE_MISSING", result.getStatus());
        assertTrue(result.getPossibleStages().isEmpty());
    }

    @Test
    public void plantingMonthOutsideReferenceWindowRemainsUnresolved() {
        CropPhenologyReferenceResolver.Result result =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "MAIZE_GRAIN", "2026-05-15", "2026-06-01");

        assertEquals("NO_APPLICABLE_PLANTING_WINDOW", result.getStatus());
    }

    @Test
    public void perennialCropIsNotForcedIntoAnAnnualCycle() {
        CropPhenologyReferenceResolver.Result result =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "DATE_PALM", "2026-01-01", "2026-06-01");

        assertEquals("STAGE_DURATION_REFERENCE_UNAVAILABLE", result.getStatus());
    }

    @Test
    public void invalidDatesAndMissingCatalogAreReportedWithoutCrashing() {
        CropPhenologyReferenceResolver.Result invalidDate =
                CropPhenologyReferenceResolver.resolve(
                        catalog(), "MAIZE_GRAIN", "15/12/2026", "2026-12-17");
        assertEquals("INVALID_PLANTING_DATE", invalidDate.getStatus());

        CropPhenologyReferenceResolver.Result missingCatalog =
                CropPhenologyReferenceResolver.resolve(
                        null, "MAIZE_GRAIN", "2026-12-15", "2026-12-17");
        assertEquals("REFERENCE_CATALOG_UNAVAILABLE", missingCatalog.getStatus());
    }
}

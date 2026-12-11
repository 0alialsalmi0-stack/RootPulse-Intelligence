package com.rootpulse.intelligence.models;

import org.junit.Test;

import static org.junit.Assert.*;

public class PlotWaterBalanceStateTest {
    private static final String PROVENANCE =
            "{\"method\":\"TEST_SENSITIVITY_GRID\","
                    + "\"source_ids\":[\"soil:prior-1\",\"crop:reference-1\"]}";

    @Test
    public void rejectsInvalidDateAndMissingProvenanceSources() {
        try {
            PlotWaterBalanceState.createInitial(
                    "plot-1", "2026-02-30", 0, 100, 100, 120,
                    null, null,
                    PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                    "test-v1", PROVENANCE,
                    PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                    "Physical initial envelope."
            );
            fail("Invalid calendar dates must be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("yyyy-MM-dd"));
        }

        try {
            PlotWaterBalanceState.createInitial(
                    "plot-1", "2026-02-28", 0, 100, 100, 120,
                    null, null,
                    PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                    "test-v1",
                    "{\"method\":\"NO_SOURCE\",\"source_ids\":[]}",
                    PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                    "Physical initial envelope."
            );
            fail("Provenance without source IDs must be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("source ID"));
        }
    }

    @Test
    public void rejectsNonPhysicalRangesAndDecisiveStatusesWithoutValidScenarios() {
        try {
            PlotWaterBalanceState.createPropagated(
                    "plot-1", "2026-11-30",
                    0.0, 121.0, 100.0, 120.0,
                    null, null,
                    PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                    10, 10, "test-v1", PROVENANCE
            );
            fail("Depletion cannot exceed the maximum TAW bound.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("TAW"));
        }

        try {
            PlotWaterBalanceState.createPropagated(
                    "plot-1", "2026-11-30",
                    0.0, 100.0, 100.0, 120.0,
                    null, null,
                    PlotWaterBalanceState.Status.IRRIGATION_TRIGGERED_ACROSS_GRID,
                    10, 0, "test-v1", PROVENANCE
            );
            fail("A decisive grid result requires valid scenarios.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("valid scenarios"));
        }
    }

    @Test
    public void conflictedStateCannotAdvanceAndInitialEnvelopeCan() {
        PlotWaterBalanceState initial = PlotWaterBalanceState.createInitial(
                "plot-1", "2026-11-30", 0.0, 120.0, 100.0, 120.0,
                null, null,
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                "test-v1", PROVENANCE,
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                "No measured soil-water content; retain full physical envelope."
        );
        assertTrue(initial.isUsableForNextDay());

        PlotWaterBalanceState conflicted = PlotWaterBalanceState.createPropagated(
                "plot-1", "2026-12-01",
                null, null, null, null, null, null,
                PlotWaterBalanceState.Status.CONFLICTED,
                100, 0, "test-v1", PROVENANCE
        );
        assertFalse(conflicted.isUsableForNextDay());
    }
}

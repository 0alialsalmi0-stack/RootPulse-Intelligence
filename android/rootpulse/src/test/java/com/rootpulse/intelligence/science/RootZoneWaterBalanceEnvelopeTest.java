package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.PlotWaterBalanceState;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

public class RootZoneWaterBalanceEnvelopeTest {
    private RootZoneWaterBalanceEnvelope.Input input(
            double depletionMin,
            double depletionMax,
            double tawMin,
            double tawMax,
            double pMin,
            double pMax,
            double etcMin,
            double etcMax,
            double rainMin,
            double rainMax,
            double irrigationMin,
            double irrigationMax
    ) {
        return new RootZoneWaterBalanceEnvelope.Input(
                new RootZoneWaterBalanceEnvelope.Range(
                        depletionMin, depletionMax, "depletion"
                ),
                new RootZoneWaterBalanceEnvelope.Range(tawMin, tawMax, "taw"),
                new RootZoneWaterBalanceEnvelope.Range(pMin, pMax, "p"),
                new RootZoneWaterBalanceEnvelope.Range(etcMin, etcMax, "etc"),
                new RootZoneWaterBalanceEnvelope.Range(rainMin, rainMax, "rain"),
                new RootZoneWaterBalanceEnvelope.Range(
                        irrigationMin, irrigationMax, "irrigation"
                )
        );
    }

    @Test
    public void computesConservativeDailyDepletionAndNoTriggerAcrossEnvelope() {
        RootZoneWaterBalanceEnvelope.Result result =
                RootZoneWaterBalanceEnvelope.calculate(input(
                        20.0, 30.0,
                        100.0, 120.0,
                        0.4, 0.5,
                        4.0, 5.0,
                        0.0, 2.0,
                        0.0, 0.0
                ));

        assertEquals(22.0, result.getDepletionMinMm(), 0.000001);
        assertEquals(35.0, result.getDepletionMaxMm(), 0.000001);
        assertEquals(40.0, result.getRawMinMm(), 0.000001);
        assertEquals(60.0, result.getRawMaxMm(), 0.000001);
        assertEquals(
                PlotWaterBalanceState.Status.NO_IRRIGATION_TRIGGER_ACROSS_GRID,
                result.getStatus()
        );
    }

    @Test
    public void detectsTriggerOnlyWhenEntireDepletionEnvelopeExceedsRaw() {
        RootZoneWaterBalanceEnvelope.Result result =
                RootZoneWaterBalanceEnvelope.calculate(input(
                        70.0, 80.0,
                        100.0, 120.0,
                        0.4, 0.5,
                        5.0, 6.0,
                        0.0, 1.0,
                        0.0, 0.0
                ));

        assertEquals(74.0, result.getDepletionMinMm(), 0.000001);
        assertEquals(60.0, result.getRawMaxMm(), 0.000001);
        assertEquals(
                PlotWaterBalanceState.Status.IRRIGATION_TRIGGERED_ACROSS_GRID,
                result.getStatus()
        );
    }

    @Test
    public void retainsUncertaintyWhenDepletionEnvelopeOverlapsRawRange() {
        RootZoneWaterBalanceEnvelope.Result result =
                RootZoneWaterBalanceEnvelope.calculate(input(
                        35.0, 50.0,
                        100.0, 120.0,
                        0.4, 0.5,
                        5.0, 6.0,
                        0.0, 3.0,
                        0.0, 0.0
                ));

        assertEquals(
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                result.getStatus()
        );
    }

    @Test
    public void capsDepletionAtZeroAndTawAfterLargeWaterInputsOrDemand() {
        RootZoneWaterBalanceEnvelope.Result wet =
                RootZoneWaterBalanceEnvelope.calculate(input(
                        10.0, 20.0,
                        100.0, 120.0,
                        0.4, 0.5,
                        0.0, 1.0,
                        30.0, 40.0,
                        10.0, 20.0
                ));
        assertEquals(0.0, wet.getDepletionMinMm(), 0.000001);
        assertEquals(0.0, wet.getDepletionMaxMm(), 0.000001);

        RootZoneWaterBalanceEnvelope.Result dry =
                RootZoneWaterBalanceEnvelope.calculate(input(
                        90.0, 110.0,
                        100.0, 120.0,
                        0.4, 0.5,
                        30.0, 40.0,
                        0.0, 0.0,
                        0.0, 0.0
                ));
        assertEquals(100.0, dry.getDepletionMinMm(), 0.000001);
        assertEquals(120.0, dry.getDepletionMaxMm(), 0.000001);
    }

    @Test
    public void rejectsNegativeRainfallAndInvertedDepletionRanges() {
        try {
            input(
                    20.0, 30.0, 100.0, 120.0,
                    0.4, 0.5, 4.0, 5.0,
                    -1.0, 2.0, 0.0, 0.0
            );
            fail("Negative effective rainfall must be rejected.");
        } catch (IllegalArgumentException expected) {
            assertEquals(true, expected.getMessage().contains("cannot be negative"));
        }

        try {
            input(
                    30.0, 20.0, 100.0, 120.0,
                    0.4, 0.5, 4.0, 5.0,
                    0.0, 2.0, 0.0, 0.0
            );
            fail("Inverted depletion range must be rejected.");
        } catch (IllegalArgumentException expected) {
            assertEquals(true, expected.getMessage().contains("reversed"));
        }
    }

    @Test
    public void rejectsPreviousDepletionBeyondMaximumTaw() {
        try {
            input(
                    0.0, 121.0, 100.0, 120.0,
                    0.4, 0.5, 4.0, 5.0,
                    0.0, 2.0, 0.0, 0.0
            );
            fail("Previous depletion cannot exceed TAW.");
        } catch (IllegalArgumentException expected) {
            assertEquals(true, expected.getMessage().contains("within the TAW"));
        }
    }
}

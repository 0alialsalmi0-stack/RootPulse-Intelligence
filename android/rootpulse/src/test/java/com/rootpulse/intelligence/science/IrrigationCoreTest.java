
package com.rootpulse.intelligence.science;

import org.junit.Test;

import static org.junit.Assert.*;

public class IrrigationCoreTest {

    private static final double DELTA = 0.000001;

    @Test
    public void rootZoneCalculatesAvailableWater() {

        RootZoneWaterBalance.Input input =
                new RootZoneWaterBalance.Input(
                        0.30,
                        0.15,
                        0.60,
                        0.50,
                        40.0,
                        5.0,
                        0.0,
                        0.0
                );

        RootZoneWaterBalance.Result result =
                RootZoneWaterBalance.calculate(input);

        assertEquals(
                90.0,
                result.totalAvailableWaterMm,
                DELTA
        );

        assertEquals(
                45.0,
                result.readilyAvailableWaterMm,
                DELTA
        );

        assertEquals(
                45.0,
                result.newDepletionMm,
                DELTA
        );

        assertTrue(result.irrigationRequired);

        assertEquals(
                45.0,
                result.netIrrigationToRefillMm,
                DELTA
        );
    }

    @Test
    public void rootZoneDoesNotTriggerBelowThreshold() {

        RootZoneWaterBalance.Input input =
                new RootZoneWaterBalance.Input(
                        0.30,
                        0.15,
                        0.60,
                        0.50,
                        20.0,
                        5.0,
                        0.0,
                        0.0
                );

        RootZoneWaterBalance.Result result =
                RootZoneWaterBalance.calculate(input);

        assertFalse(result.irrigationRequired);

        assertEquals(
                0.0,
                result.netIrrigationToRefillMm,
                DELTA
        );
    }

    @Test
    public void irrigationCalculatorConvertsDepthToVolume() {

        IrrigationCalculator.Input input =
                new IrrigationCalculator.Input(
                        20.0,
                        2.0,
                        0.80,
                        10.0
                );

        IrrigationCalculator.Result result =
                IrrigationCalculator.calculate(input);

        assertEquals(400.0, result.netVolumeM3, DELTA);
        assertEquals(500.0, result.grossVolumeM3, DELTA);
        assertEquals(500000.0, result.grossVolumeLiters, DELTA);
        assertEquals(25.0, result.grossIrrigationDepthMm, DELTA);
        assertTrue(result.durationAvailable);
        assertEquals(50.0, result.durationHours, DELTA);
        assertEquals(3000.0, result.durationMinutes, DELTA);
    }

    @Test
    public void irrigationDurationUnavailableWithoutFlow() {

        IrrigationCalculator.Input input =
                new IrrigationCalculator.Input(
                        10.0,
                        1.0,
                        0.75,
                        0.0
                );

        IrrigationCalculator.Result result =
                IrrigationCalculator.calculate(input);

        assertFalse(result.durationAvailable);
        assertEquals(-1.0, result.durationHours, DELTA);
    }

    @Test(expected = IllegalArgumentException.class)
    public void irrigationRejectsZeroEfficiency() {

        IrrigationCalculator.calculate(
                new IrrigationCalculator.Input(
                        10.0,
                        1.0,
                        0.0,
                        5.0
                )
        );
    }
}

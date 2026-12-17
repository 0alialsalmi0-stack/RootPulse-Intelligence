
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
    public void rootZoneReducesActualEtWhenDepletionExceedsReadilyAvailableWater() {
        RootZoneWaterBalance.Result result =
                RootZoneWaterBalance.calculate(
                        new RootZoneWaterBalance.Input(
                                0.30,
                                0.15,
                                0.60,
                                0.50,
                                70.0,
                                10.0,
                                0.0,
                                0.0
                        )
                );

        // TAW=90 mm, RAW=45 mm, Ks=(90-70)/(90-45)=0.4444...
        assertEquals(20.0 / 45.0, result.waterStressCoefficient, DELTA);
        assertEquals(10.0 * (20.0 / 45.0),
                result.actualCropEvapotranspirationMm, DELTA);
        assertEquals(10.0 - (10.0 * (20.0 / 45.0)),
                result.cropWaterStressDeficitMm, DELTA);
        assertEquals(70.0 + (10.0 * (20.0 / 45.0)),
                result.newDepletionMm, DELTA);
        assertTrue(result.irrigationRequired);
    }

    @Test
    public void rootZoneLimitsActualEtToWaterAvailableInRootZone() {
        RootZoneWaterBalance.Result result =
                RootZoneWaterBalance.calculate(
                        new RootZoneWaterBalance.Input(
                                0.11,
                                0.10,
                                0.05,
                                0.50,
                                0.49,
                                20.0,
                                0.0,
                                0.0
                        )
                );

        assertEquals(0.5, result.totalAvailableWaterMm, DELTA);
        assertEquals(0.01, result.actualCropEvapotranspirationMm, DELTA);
        assertEquals(19.99, result.cropWaterStressDeficitMm, DELTA);
        assertEquals(0.5, result.newDepletionMm, DELTA);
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

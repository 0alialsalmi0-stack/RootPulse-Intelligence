
package com.rootpulse.intelligence.science;

import org.junit.Test;

import static org.junit.Assert.assertEquals;

public class CropEvapotranspirationTest {

    private static final double DELTA = 0.000001;

    private CropEvapotranspiration.CropCurve createCurve() {
        return new CropEvapotranspiration.CropCurve(
                0.50,
                1.10,
                0.80,
                10,
                20,
                30,
                10
        );
    }

    @Test
    public void initialStageKeepsInitialCoefficient() {
        assertEquals(
                0.50,
                CropEvapotranspiration.calculateKc(
                        createCurve(),
                        10
                ),
                DELTA
        );
    }

    @Test
    public void developmentStageInterpolatesLinearly() {
        assertEquals(
                0.53,
                CropEvapotranspiration.calculateKc(
                        createCurve(),
                        11
                ),
                DELTA
        );
    }

    @Test
    public void developmentEndsAtMidSeasonCoefficient() {
        assertEquals(
                1.10,
                CropEvapotranspiration.calculateKc(
                        createCurve(),
                        30
                ),
                DELTA
        );
    }

    @Test
    public void midSeasonKeepsMidCoefficient() {
        assertEquals(
                1.10,
                CropEvapotranspiration.calculateKc(
                        createCurve(),
                        60
                ),
                DELTA
        );
    }

    @Test
    public void lateSeasonInterpolatesToEndCoefficient() {
        assertEquals(
                0.80,
                CropEvapotranspiration.calculateKc(
                        createCurve(),
                        70
                ),
                DELTA
        );
    }

    @Test
    public void calculatesCropEvapotranspiration() {

        CropEvapotranspiration.Result result =
                CropEvapotranspiration.calculate(
                        5.0,
                        createCurve(),
                        30
                );

        assertEquals(1.10, result.kc, DELTA);
        assertEquals(5.0, result.et0MmPerDay, DELTA);
        assertEquals(5.5, result.etcMmPerDay, DELTA);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsCropAgeOutsideSeason() {

        CropEvapotranspiration.calculate(
                5.0,
                createCurve(),
                71
        );
    }
}

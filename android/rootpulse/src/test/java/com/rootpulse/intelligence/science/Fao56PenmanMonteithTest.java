
package com.rootpulse.intelligence.science;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class Fao56PenmanMonteithTest {

    private static final double DELTA = 0.02;

    /**
     * FAO-56 Example 18:
     * Uccle, Belgium, 6 July.
     *
     * Expected ET0 is approximately 3.88 mm/day.
     */
    @Test
    public void matchesFao56Example18() {

        Fao56PenmanMonteith.Input input =
                new Fao56PenmanMonteith.Input(
                        187,
                        50.80,
                        100.0,
                        12.3,
                        21.5,
                        84.0,
                        63.0,
                        2.078,
                        22.07
                );

        Fao56PenmanMonteith.Result result =
                Fao56PenmanMonteith.calculate(input);

        assertEquals(
                3.88,
                result.et0MmPerDay,
                DELTA
        );

        assertEquals(
                1.409,
                result.actualVaporPressure,
                DELTA
        );

        assertEquals(
                0.589,
                result.vaporPressureDeficit,
                DELTA
        );

        assertTrue(
                Double.isFinite(result.netRadiation)
        );
    }

    @Test
    public void meanHumidityConstructorRemainsSupported() {

        Fao56PenmanMonteith.Input input =
                new Fao56PenmanMonteith.Input(
                        187,
                        50.80,
                        100.0,
                        12.3,
                        21.5,
                        73.5,
                        2.078,
                        22.07
                );

        Fao56PenmanMonteith.Result result =
                Fao56PenmanMonteith.calculate(input);

        assertTrue(result.et0MmPerDay >= 0.0);
        assertTrue(
                Double.isFinite(result.et0MmPerDay)
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsReversedHumidityValues() {

        Fao56PenmanMonteith.calculate(
                new Fao56PenmanMonteith.Input(
                        187,
                        50.80,
                        100.0,
                        12.3,
                        21.5,
                        60.0,
                        85.0,
                        2.078,
                        22.07
                )
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsHumidityAboveOneHundredPercent() {

        Fao56PenmanMonteith.calculate(
                new Fao56PenmanMonteith.Input(
                        187,
                        50.80,
                        100.0,
                        12.3,
                        21.5,
                        105.0,
                        60.0,
                        2.078,
                        22.07
                )
        );
    }
}

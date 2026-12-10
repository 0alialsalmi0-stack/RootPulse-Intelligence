package com.rootpulse.intelligence.models;

import org.junit.Test;

import static org.junit.Assert.*;

public class FarmOperationTest {

    @Test
    public void createsUnquantifiedIrrigationWithoutInventingWaterDepth() {
        FarmOperation operation = FarmOperation.create(
                "farm-1", FarmOperation.Type.IRRIGATION,
                1765000000000L, null,
                FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", "تم تشغيل الري دون قياس كمية المياه."
        );

        assertNull(operation.getWaterDepthMm());
        assertEquals(FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                operation.getQuantityBasis());
    }

    @Test
    public void recordsObservedRainfallWithExplicitSourceAndBasis() {
        FarmOperation operation = FarmOperation.create(
                "farm-1", FarmOperation.Type.OBSERVED_RAINFALL,
                1765000000000L, 7.5,
                FarmOperation.QuantityBasis.MEASURED,
                "مقياس مطر يدوي", ""
        );

        assertEquals(7.5, operation.getWaterDepthMm(), 0.000001);
        assertEquals("مقياس مطر يدوي", operation.getSourceDescription());
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsRainfallWithoutObservedDepth() {
        FarmOperation.create(
                "farm-1", FarmOperation.Type.OBSERVED_RAINFALL,
                1765000000000L, null,
                FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", "مطر متوقع"
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsQuantifiedIrrigationWithoutSource() {
        FarmOperation.create(
                "farm-1", FarmOperation.Type.IRRIGATION,
                1765000000000L, 10.0,
                FarmOperation.QuantityBasis.MEASURED,
                "", ""
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsForecastLikeFieldNoteAsRainfallMeasurement() {
        FarmOperation.create(
                "farm-1", FarmOperation.Type.OBSERVED_RAINFALL,
                1765000000000L, 5.0,
                FarmOperation.QuantityBasis.ESTIMATED,
                "", "توقعات الطقس"
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void requiresNotesForFieldObservation() {
        FarmOperation.create(
                "farm-1", FarmOperation.Type.FIELD_OBSERVATION,
                1765000000000L, null,
                FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", ""
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNonFiniteWaterDepth() {
        FarmOperation.create(
                "farm-1", FarmOperation.Type.IRRIGATION,
                1765000000000L, Double.NaN,
                FarmOperation.QuantityBasis.MEASURED,
                "flow meter", ""
        );
    }
}

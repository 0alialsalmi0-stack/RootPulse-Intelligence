
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.DataProvenance;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

import static org.junit.Assert.*;

public class ValidatedCropPlotRecommendationTest {

    private DataProvenance provenance(
            DataProvenance.QualityStatus quality
    ) {
        return new DataProvenance(
                "ET0",
                DataProvenance.SourceType.OPEN_WEATHER_DATA,
                quality,
                "Test weather dataset",
                "TEST-REFERENCE",
                "2026-12-01",
                null,
                "Daily",
                "Test",
                "mm/day",
                "Automated unit test only"
        );
    }

    private RecommendationQuality.Result quality(
            DataProvenance.QualityStatus status
    ) {
        return RecommendationQuality.assess(
                Collections.singletonList("ET0"),
                Collections.<String>emptyList(),
                Collections.singletonList(provenance(status))
        );
    }

    @Test
    public void estimatedCriticalDataMustBlockRecommendation() {

        RecommendationQuality.Result quality =
                quality(DataProvenance.QualityStatus.ESTIMATED);

        CropPlotIrrigationEngine.Input input =
                new CropPlotIrrigationEngine.Input(
                        null,
                        null,
                        null,
                        0.0,
                        1,
                        0.0,
                        0.0,
                        0.0,
                        1.0
                );

        ValidatedCropPlotRecommendation.Result result =
                ValidatedCropPlotRecommendation.evaluate(
                        input,
                        quality
                );

        assertEquals(
                ValidatedCropPlotRecommendation.DecisionStatus
                        .BLOCKED_BY_DATA_QUALITY,
                result.getStatus()
        );

        assertFalse(result.isQuantitativeDecisionAllowed());
        assertNull(result.getAssessment());
        assertFalse(result.hasIrrigationVolume());
    }

    @Test
    public void controlledCriticalDataMayPassQualityGate() {

        RecommendationQuality.Result quality =
                quality(
                        DataProvenance.QualityStatus.QUALITY_CONTROLLED
                );

        assertTrue(quality.isCalculable());
        assertTrue(
                quality.isQuantitativeRecommendationAllowed()
        );
    }

    @Test
    public void missingCriticalDataMustNotBeCalculable() {

        RecommendationQuality.Result quality =
                RecommendationQuality.assess(
                        Arrays.asList("ET0"),
                        Collections.<String>emptyList(),
                        Collections.<DataProvenance>emptyList()
                );

        assertFalse(quality.isCalculable());
        assertFalse(
                quality.isQuantitativeRecommendationAllowed()
        );

        assertEquals(
                RecommendationQuality.ConfidenceClass.INSUFFICIENT,
                quality.getConfidenceClass()
        );
    }
}

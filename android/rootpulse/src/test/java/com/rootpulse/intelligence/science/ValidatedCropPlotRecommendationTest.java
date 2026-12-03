
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.DataProvenance;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

import static org.junit.Assert.*;

public class ValidatedCropPlotRecommendationTest {

    private DataProvenance provenance(
            String variable,
            DataProvenance.QualityStatus quality
    ) {
        return new DataProvenance(
                variable,
                DataProvenance.SourceType.OPEN_WEATHER_DATA,
                quality,
                "RootPulse test dataset",
                "TEST-REFERENCE-" + variable,
                "2026-12-01",
                null,
                "Daily",
                "Test",
                "mm/day",
                "Automated unit test only"
        );
    }

    private RecommendationQuality.Result assess(
            DataProvenance.QualityStatus quality
    ) {
        return RecommendationQuality.assess(
                Collections.singletonList("ET0"),
                Collections.<String>emptyList(),
                Collections.singletonList(
                        provenance("ET0", quality)
                )
        );
    }

    @Test
    public void estimatedCriticalDataMustBlockRecommendation() {

        RecommendationQuality.Result quality =
                assess(DataProvenance.QualityStatus.ESTIMATED);

        CropPlotIrrigationEngine.Input input =
                new CropPlotIrrigationEngine.Input(
                        null, null, null,
                        0.0, 1,
                        0.0, 0.0, 0.0,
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
                assess(
                        DataProvenance.QualityStatus.QUALITY_CONTROLLED
                );

        assertTrue(quality.isCalculable());
        assertTrue(
                quality.isQuantitativeRecommendationAllowed()
        );

        assertEquals(
                RecommendationQuality.ConfidenceClass.HIGH,
                quality.getConfidenceClass()
        );
    }

    @Test
    public void missingCriticalDataMustNotBeCalculable() {

        RecommendationQuality.Result quality =
                RecommendationQuality.assess(
                        Collections.singletonList("ET0"),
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

        assertTrue(
                quality.getMissingCriticalVariables().contains("ET0")
        );
    }

    @Test
    public void unverifiedCriticalDataMustBlockQuantitativeDecision() {

        RecommendationQuality.Result quality =
                assess(DataProvenance.QualityStatus.UNVERIFIED);

        assertTrue(quality.isCalculable());
        assertFalse(
                quality.isQuantitativeRecommendationAllowed()
        );

        assertEquals(
                RecommendationQuality.ConfidenceClass.LOW,
                quality.getConfidenceClass()
        );

        assertTrue(
                quality.getUnverifiedCriticalVariables().contains("ET0")
        );
    }

    @Test
    public void preliminaryCriticalDataMustExposeItsLimitation() {

        RecommendationQuality.Result quality =
                assess(DataProvenance.QualityStatus.PRELIMINARY);

        assertTrue(quality.isCalculable());
        assertTrue(
                quality.isQuantitativeRecommendationAllowed()
        );

        assertEquals(
                RecommendationQuality.ConfidenceClass.MODERATE,
                quality.getConfidenceClass()
        );

        assertFalse(quality.getWarnings().isEmpty());
    }

    @Test
    public void missingSupportingDataMustReduceConfidence() {

        RecommendationQuality.Result quality =
                RecommendationQuality.assess(
                        Collections.singletonList("ET0"),
                        Collections.singletonList("RAIN"),
                        Collections.singletonList(
                                provenance(
                                        "ET0",
                                        DataProvenance.QualityStatus
                                                .QUALITY_CONTROLLED
                                )
                        )
                );

        assertTrue(quality.isCalculable());

        assertEquals(
                RecommendationQuality.ConfidenceClass.MODERATE,
                quality.getConfidenceClass()
        );

        assertTrue(
                quality.getMissingSupportingVariables().contains("RAIN")
        );
    }

    @Test
    public void duplicateCriticalVariablesMustBeRejected() {

        try {
            RecommendationQuality.assess(
                    Arrays.asList("ET0", "ET0"),
                    Collections.<String>emptyList(),
                    Collections.singletonList(
                            provenance(
                                    "ET0",
                                    DataProvenance.QualityStatus
                                            .QUALITY_CONTROLLED
                            )
                    )
            );

            fail("Duplicate critical variables must be rejected.");

        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("Duplicate"));
        }
    }

    @Test
    public void duplicateProvenanceRecordsMustBeRejected() {

        try {
            RecommendationQuality.assess(
                    Collections.singletonList("ET0"),
                    Collections.<String>emptyList(),
                    Arrays.asList(
                            provenance(
                                    "ET0",
                                    DataProvenance.QualityStatus
                                            .QUALITY_CONTROLLED
                            ),
                            provenance(
                                    "ET0",
                                    DataProvenance.QualityStatus
                                            .QUALITY_CONTROLLED
                            )
                    )
            );

            fail("Duplicate provenance records must be rejected.");

        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("Duplicate"));
        }
    }
}

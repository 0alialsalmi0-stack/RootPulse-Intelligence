
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.CropProfile;
import com.rootpulse.intelligence.models.DataProvenance;
import com.rootpulse.intelligence.models.IrrigationProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import org.junit.Test;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import static org.junit.Assert.*;

public class PlotRecommendationServiceTest {

    private static final String PLOT_ID = "TEST-PLOT-001";
    private static final String CROP_CODE = "TEST_CROP";

    private DataProvenance evidence(
            String code,
            DataProvenance.SourceType source,
            DataProvenance.QualityStatus quality
    ) {
        boolean missing =
                quality == DataProvenance.QualityStatus.MISSING;

        return new DataProvenance(
                code,
                missing
                        ? DataProvenance.SourceType.UNKNOWN
                        : source,
                quality,
                missing ? null : "Documented test source",
                missing ? null : "TEST-REFERENCE-001",
                null,
                null,
                "Daily",
                "Test",
                "documented units",
                "Automated service test"
        );
    }

    private DataProvenance controlled(String code) {
        return evidence(
                code,
                DataProvenance.SourceType.PUBLISHED_SCIENTIFIC_REFERENCE,
                DataProvenance.QualityStatus.QUALITY_CONTROLLED
        );
    }

    private CropProfile crop() {
        List<DataProvenance> records = new ArrayList<>();

        records.add(controlled("CROP." + CROP_CODE + ".KC_INITIAL"));
        records.add(controlled("CROP." + CROP_CODE + ".KC_MID"));
        records.add(controlled("CROP." + CROP_CODE + ".KC_END"));
        records.add(controlled("CROP." + CROP_CODE + ".INITIAL_DAYS"));
        records.add(controlled("CROP." + CROP_CODE + ".DEVELOPMENT_DAYS"));
        records.add(controlled("CROP." + CROP_CODE + ".MID_SEASON_DAYS"));
        records.add(controlled("CROP." + CROP_CODE + ".LATE_SEASON_DAYS"));
        records.add(controlled("CROP." + CROP_CODE + ".ROOT_DEPTH"));
        records.add(controlled("CROP." + CROP_CODE + ".DEPLETION_FRACTION"));

        return new CropProfile(
                CROP_CODE,
                "Test crop",
                CropProfile.CropCategory.FIELD_CROP,
                "Test cultivar",
                0.40,
                1.10,
                0.70,
                20,
                30,
                40,
                20,
                0.60,
                0.50,
                records,
                "Test profile only; not an agronomic recommendation."
        );
    }

    private SoilProfile soil() {
        return new SoilProfile(
                PLOT_ID,
                SoilProfile.SoilType.LOAM,
                0.30,
                0.15,
                10.0,
                1.30,
                SoilProfile.ParameterQuality.LABORATORY_MEASURED,
                SoilProfile.ParameterQuality.LABORATORY_MEASURED,
                SoilProfile.ParameterQuality.FIELD_MEASURED,
                SoilProfile.ParameterQuality.LABORATORY_MEASURED,
                "Documented test soil report",
                "Synthetic test fixture; not field data."
        );
    }

    private IrrigationProfile irrigation() {
        return new IrrigationProfile(
                PLOT_ID,
                IrrigationProfile.Method.DRIP,
                0.90,
                2.0,
                IrrigationProfile.ParameterQuality.FIELD_MEASURED,
                IrrigationProfile.ParameterQuality.FIELD_MEASURED,
                "Documented test irrigation report"
        );
    }

    private CropPlotIrrigationEngine.Input input() {
        return new CropPlotIrrigationEngine.Input(
                crop(),
                soil(),
                irrigation(),
                5.0,
                30,
                20.0,
                0.0,
                0.0,
                1.0
        );
    }

    private PlotRecommendationService.PlotEvidenceBundle completeEvidence() {
        List<PlotEvidenceRecord> records = Arrays.asList(
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.ET0),
                        5.0
                ),
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.PLOT_AREA),
                        1.0
                ),
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.DAY_AFTER_PLANTING),
                        30.0
                ),
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.PREVIOUS_DEPLETION),
                        20.0
                ),
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.EFFECTIVE_RAINFALL),
                        0.0
                ),
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.NET_IRRIGATION_APPLIED),
                        0.0
                )
        );

        return new PlotRecommendationService.PlotEvidenceBundle(
                PLOT_ID,
                records
        );
    }

    @Test
    public void completeEvidencePassesQualityGate() {
        ValidatedCropPlotRecommendation.Result result =
                PlotRecommendationService.evaluate(
                        input(),
                        completeEvidence()
                );

        assertNotNull(result);
        assertNotNull(result.getDataQuality());
        assertTrue(result.getDataQuality().isCalculable());
        assertTrue(
                result.getDataQuality()
                        .isQuantitativeRecommendationAllowed()
        );
        assertNotEquals(
                RecommendationQuality.ConfidenceClass.INSUFFICIENT,
                result.getDataQuality().getConfidenceClass()
        );
    }

    @Test
    public void missingOperationalEvidenceBlocksQuantitativeDecision() {
        List<PlotEvidenceRecord> records =
                new ArrayList<>(completeEvidence().getRecords());

        records.remove(0);

        records.add(new PlotEvidenceRecord(
                PLOT_ID,
                evidence(
                        PlotRecommendationService.ET0,
                        DataProvenance.SourceType.UNKNOWN,
                        DataProvenance.QualityStatus.MISSING
                ),
                null
        ));

        ValidatedCropPlotRecommendation.Result result =
                PlotRecommendationService.evaluate(
                        input(),
                        new PlotRecommendationService.PlotEvidenceBundle(
                                PLOT_ID,
                                records
                        )
                );

        assertEquals(
                ValidatedCropPlotRecommendation.DecisionStatus.BLOCKED_BY_DATA_QUALITY,
                result.getStatus()
        );

        assertFalse(result.isQuantitativeDecisionAllowed());

        assertTrue(
                result.getDataQuality()
                        .getMissingCriticalVariables()
                        .contains(PlotRecommendationService.ET0)
        );
    }

    @Test
    public void absentOperationalEvidenceIsReportedAsMissing() {
        List<PlotEvidenceRecord> records =
                new ArrayList<>(completeEvidence().getRecords());

        records.remove(0);

        ValidatedCropPlotRecommendation.Result result =
                PlotRecommendationService.evaluate(
                        input(),
                        new PlotRecommendationService.PlotEvidenceBundle(
                                PLOT_ID,
                                records
                        )
                );

        assertFalse(result.getDataQuality().isCalculable());

        assertTrue(
                result.getDataQuality()
                        .getMissingCriticalVariables()
                        .contains(PlotRecommendationService.ET0)
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void mismatchedEvidenceValueIsRejected() {
        List<PlotEvidenceRecord> records =
                new ArrayList<>(completeEvidence().getRecords());

        records.set(
                0,
                new PlotEvidenceRecord(
                        PLOT_ID,
                        controlled(PlotRecommendationService.ET0),
                        8.0
                )
        );

        PlotRecommendationService.evaluate(
                input(),
                new PlotRecommendationService.PlotEvidenceBundle(
                        PLOT_ID,
                        records
                )
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void duplicateOperationalEvidenceIsRejected() {
        List<PlotEvidenceRecord> records =
                new ArrayList<>(completeEvidence().getRecords());

        records.add(records.get(0));

        PlotRecommendationService.evaluate(
                input(),
                new PlotRecommendationService.PlotEvidenceBundle(
                        PLOT_ID,
                        records
                )
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void unsupportedEvidenceCodeIsRejected() {
        List<PlotEvidenceRecord> records =
                new ArrayList<>(completeEvidence().getRecords());

        records.add(new PlotEvidenceRecord(
                PLOT_ID,
                controlled("UNSUPPORTED.CODE"),
                1.0
        ));

        PlotRecommendationService.evaluate(
                input(),
                new PlotRecommendationService.PlotEvidenceBundle(
                        PLOT_ID,
                        records
                )
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void evidenceFromAnotherPlotIsRejected() {
        List<PlotEvidenceRecord> records =
                new ArrayList<>(completeEvidence().getRecords());

        records.set(
                0,
                new PlotEvidenceRecord(
                        "ANOTHER-PLOT",
                        controlled(PlotRecommendationService.ET0),
                        5.0
                )
        );

        PlotRecommendationService.evaluate(
                input(),
                new PlotRecommendationService.PlotEvidenceBundle(
                        PLOT_ID,
                        records
                )
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void evidenceBundleFromAnotherPlotIsRejected() {
        PlotRecommendationService.evaluate(
                input(),
                new PlotRecommendationService.PlotEvidenceBundle(
                        "ANOTHER-PLOT",
                        completeEvidence().getRecords()
                )
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void cropAgeBeyondSeasonIsRejected() {
        CropPlotIrrigationEngine.Input invalid =
                new CropPlotIrrigationEngine.Input(
                        crop(),
                        soil(),
                        irrigation(),
                        5.0,
                        111,
                        20.0,
                        0.0,
                        0.0,
                        1.0
                );

        PlotRecommendationService.evaluate(
                invalid,
                completeEvidence()
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void negativeEt0IsRejected() {
        CropPlotIrrigationEngine.Input invalid =
                new CropPlotIrrigationEngine.Input(
                        crop(),
                        soil(),
                        irrigation(),
                        -1.0,
                        30,
                        20.0,
                        0.0,
                        0.0,
                        1.0
                );

        PlotRecommendationService.evaluate(
                invalid,
                completeEvidence()
        );
    }
}

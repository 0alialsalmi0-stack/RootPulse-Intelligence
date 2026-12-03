
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.DataProvenance;
import com.rootpulse.intelligence.models.IrrigationProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

public final class PlotRecommendationService {

    public static final String ET0 = "ET0";
    public static final String PLOT_AREA = "PLOT.AREA_HA";
    public static final String DAY_AFTER_PLANTING =
            "CROP.DAY_AFTER_PLANTING";
    public static final String PREVIOUS_DEPLETION =
            "WATER.PREVIOUS_DEPLETION_MM";
    public static final String EFFECTIVE_RAINFALL =
            "WATER.EFFECTIVE_RAINFALL_MM";
    public static final String NET_IRRIGATION_APPLIED =
            "WATER.NET_IRRIGATION_APPLIED_MM";

    private static final double VALUE_TOLERANCE = 1.0e-9;

    private static final Set<String> OPERATIONAL_CODES =
            Collections.unmodifiableSet(
                    new HashSet<>(Arrays.asList(
                            ET0,
                            PLOT_AREA,
                            DAY_AFTER_PLANTING,
                            PREVIOUS_DEPLETION,
                            EFFECTIVE_RAINFALL,
                            NET_IRRIGATION_APPLIED
                    ))
            );

    public static final class PlotEvidenceBundle {

        private final String plotId;
        private final List<PlotEvidenceRecord> records;

        public PlotEvidenceBundle(
                String plotId,
                List<PlotEvidenceRecord> records
        ) {
            if (plotId == null || plotId.trim().isEmpty()) {
                throw new IllegalArgumentException(
                        "Evidence plot ID is required."
                );
            }

            if (records == null) {
                throw new IllegalArgumentException(
                        "Evidence records are required."
                );
            }

            List<PlotEvidenceRecord> copy = new ArrayList<>();

            for (PlotEvidenceRecord record : records) {
                if (record == null) {
                    throw new IllegalArgumentException(
                            "Evidence record cannot be null."
                    );
                }
                copy.add(record);
            }

            this.plotId = plotId.trim();
            this.records = Collections.unmodifiableList(copy);
        }

        public String getPlotId() {
            return plotId;
        }

        public List<PlotEvidenceRecord> getRecords() {
            return records;
        }
    }

    private PlotRecommendationService() {
    }

    public static ValidatedCropPlotRecommendation.Result evaluate(
            CropPlotIrrigationEngine.Input input,
            PlotEvidenceBundle evidence
    ) {
        validateInput(input);
        validatePlotScope(input, evidence);

        Map<String, Double> expectedValues =
                expectedOperationalValues(input);

        List<DataProvenance> provenanceRecords = new ArrayList<>();

        provenanceRecords.addAll(
                input.crop.getAllProvenanceRecords()
        );

        for (PlotEvidenceRecord record : evidence.getRecords()) {
            String code = record.getVariableCode();

            Double expected = expectedValues.get(code);
            Double actual = record.getNumericValue();

            if (actual != null
                    && !valuesMatch(expected, actual)) {
                throw new IllegalArgumentException(
                        "Evidence value differs from calculation input: "
                                + code
                );
            }

            // Missing evidence is deliberately retained.
            // RecommendationQuality will classify it as missing.
            provenanceRecords.add(record.getProvenance());
        }

        provenanceRecords.add(createSoilEvidence(
                "SOIL.FIELD_CAPACITY",
                input.soil.getFieldCapacity(),
                input.soil.getFieldCapacityQuality(),
                input.soil.getParameterSource(),
                "m3/m3"
        ));

        provenanceRecords.add(createSoilEvidence(
                "SOIL.WILTING_POINT",
                input.soil.getWiltingPoint(),
                input.soil.getWiltingPointQuality(),
                input.soil.getParameterSource(),
                "m3/m3"
        ));

        provenanceRecords.add(createIrrigationEvidence(
                "IRRIGATION.EFFICIENCY",
                input.irrigation.getApplicationEfficiency(),
                input.irrigation.getEfficiencyQuality(),
                input.irrigation.getParameterSource(),
                "fraction"
        ));

        provenanceRecords.add(createSoilEvidence(
                "SOIL.INFILTRATION_RATE",
                input.soil.getInfiltrationRateMmPerHour(),
                input.soil.getInfiltrationQuality(),
                input.soil.getParameterSource(),
                "mm/hour"
        ));

        provenanceRecords.add(createSoilEvidence(
                "SOIL.BULK_DENSITY",
                input.soil.getBulkDensityGPerCm3(),
                input.soil.getBulkDensityQuality(),
                input.soil.getParameterSource(),
                "g/cm3"
        ));

        provenanceRecords.add(createIrrigationEvidence(
                "IRRIGATION.FLOW_RATE",
                input.irrigation.getTotalFlowRateM3PerHour(),
                input.irrigation.getFlowRateQuality(),
                input.irrigation.getParameterSource(),
                "m3/hour"
        ));

        String cropPrefix =
                "CROP." + input.crop.getCropCode() + ".";

        List<String> critical = new ArrayList<>(Arrays.asList(
                ET0,
                PLOT_AREA,
                DAY_AFTER_PLANTING,
                PREVIOUS_DEPLETION,
                EFFECTIVE_RAINFALL,
                NET_IRRIGATION_APPLIED,
                "SOIL.FIELD_CAPACITY",
                "SOIL.WILTING_POINT",
                "IRRIGATION.EFFICIENCY",
                cropPrefix + "KC_INITIAL",
                cropPrefix + "KC_MID",
                cropPrefix + "KC_END",
                cropPrefix + "INITIAL_DAYS",
                cropPrefix + "DEVELOPMENT_DAYS",
                cropPrefix + "MID_SEASON_DAYS",
                cropPrefix + "LATE_SEASON_DAYS",
                cropPrefix + "ROOT_DEPTH",
                cropPrefix + "DEPLETION_FRACTION"
        ));

        List<String> supporting = Arrays.asList(
                "SOIL.INFILTRATION_RATE",
                "SOIL.BULK_DENSITY",
                "IRRIGATION.FLOW_RATE"
        );

        RecommendationQuality.Result quality =
                RecommendationQuality.assess(
                        critical,
                        supporting,
                        provenanceRecords
                );

        return ValidatedCropPlotRecommendation.evaluate(
                input,
                quality
        );
    }

    private static void validateInput(
            CropPlotIrrigationEngine.Input input
    ) {
        if (input == null
                || input.crop == null
                || input.soil == null
                || input.irrigation == null) {
            throw new IllegalArgumentException(
                    "Crop, soil and irrigation input are required."
            );
        }

        if (input.soil.getPlotId() == null
                || !input.soil.getPlotId().equals(
                        input.irrigation.getPlotId())) {
            throw new IllegalArgumentException(
                    "Soil and irrigation profiles belong to different plots."
            );
        }

        if (input.dayAfterPlanting < 1
                || input.dayAfterPlanting
                > input.crop.getTotalSeasonDays()) {
            throw new IllegalArgumentException(
                    "Crop age is outside the registered crop season."
            );
        }

        requireNonNegative(input.et0MmPerDay, "ET0");

        requireNonNegative(
                input.previousDepletionMm,
                "Previous depletion"
        );

        requireNonNegative(
                input.effectiveRainfallMm,
                "Effective rainfall"
        );

        requireNonNegative(
                input.netIrrigationAppliedMm,
                "Net irrigation applied"
        );

        if (!finite(input.fieldAreaHectares)
                || input.fieldAreaHectares <= 0.0
                || input.fieldAreaHectares > 100000.0) {
            throw new IllegalArgumentException(
                    "Plot area must be positive and within supported limits."
            );
        }
    }

    private static void validatePlotScope(
            CropPlotIrrigationEngine.Input input,
            PlotEvidenceBundle evidence
    ) {
        if (evidence == null) {
            throw new IllegalArgumentException(
                    "Plot evidence bundle is required."
            );
        }

        String plotId = input.soil.getPlotId();

        if (!plotId.equals(evidence.getPlotId())) {
            throw new IllegalArgumentException(
                    "Evidence bundle belongs to another plot."
            );
        }

        Set<String> seenCodes = new HashSet<>();

        for (PlotEvidenceRecord record : evidence.getRecords()) {
            if (!plotId.equals(record.getPlotId())) {
                throw new IllegalArgumentException(
                        "Evidence record belongs to another plot: "
                                + record.getVariableCode()
                );
            }

            String code = record.getVariableCode();

            if (code == null || !OPERATIONAL_CODES.contains(code)) {
                throw new IllegalArgumentException(
                        "Unsupported operational evidence code: " + code
                );
            }

            if (!seenCodes.add(code)) {
                throw new IllegalArgumentException(
                        "Duplicate operational evidence code: " + code
                );
            }
        }
    }

    private static Map<String, Double> expectedOperationalValues(
            CropPlotIrrigationEngine.Input input
    ) {
        Map<String, Double> values = new HashMap<>();

        values.put(ET0, input.et0MmPerDay);
        values.put(PLOT_AREA, input.fieldAreaHectares);
        values.put(
                DAY_AFTER_PLANTING,
                (double) input.dayAfterPlanting
        );
        values.put(
                PREVIOUS_DEPLETION,
                input.previousDepletionMm
        );
        values.put(
                EFFECTIVE_RAINFALL,
                input.effectiveRainfallMm
        );
        values.put(
                NET_IRRIGATION_APPLIED,
                input.netIrrigationAppliedMm
        );

        return values;
    }

    private static boolean valuesMatch(
            double expected,
            double actual
    ) {
        double scale = Math.max(
                1.0,
                Math.max(Math.abs(expected), Math.abs(actual))
        );

        return Math.abs(expected - actual)
                <= VALUE_TOLERANCE * scale;
    }

    private static DataProvenance createSoilEvidence(
            String code,
            Double value,
            SoilProfile.ParameterQuality quality,
            String source,
            String units
    ) {
        return createEvidence(
                code,
                value != null,
                quality.name(),
                source,
                units
        );
    }

    private static DataProvenance createIrrigationEvidence(
            String code,
            Double value,
            IrrigationProfile.ParameterQuality quality,
            String source,
            String units
    ) {
        boolean available = value != null;

        if ("IRRIGATION.FLOW_RATE".equals(code)) {
            available = value != null && value > 0.0;
        }

        return createEvidence(
                code,
                available,
                quality.name(),
                source,
                units
        );
    }

    private static DataProvenance createEvidence(
            String code,
            boolean available,
            String qualityName,
            String source,
            String units
    ) {
        if (!available) {
            return new DataProvenance(
                    code,
                    DataProvenance.SourceType.UNKNOWN,
                    DataProvenance.QualityStatus.MISSING,
                    null,
                    null,
                    null,
                    null,
                    null,
                    null,
                    units,
                    "Parameter is unavailable."
            );
        }

        DataProvenance.SourceType sourceType;
        DataProvenance.QualityStatus status;

        switch (qualityName) {
            case "FIELD_MEASURED":
                sourceType =
                        DataProvenance.SourceType.FIELD_MEASUREMENT;
                status = DataProvenance.QualityStatus.PRELIMINARY;
                break;

            case "LABORATORY_MEASURED":
                sourceType =
                        DataProvenance.SourceType.LABORATORY_MEASUREMENT;
                status = DataProvenance.QualityStatus.PRELIMINARY;
                break;

            case "PUBLISHED_REFERENCE":
                sourceType =
                        DataProvenance.SourceType
                                .PUBLISHED_SCIENTIFIC_REFERENCE;
                status = DataProvenance.QualityStatus.PRELIMINARY;
                break;

            case "ENGINEERING_ESTIMATE":
                sourceType =
                        DataProvenance.SourceType.MODEL_DERIVED;
                status = DataProvenance.QualityStatus.ESTIMATED;
                break;

            case "UNKNOWN":
                sourceType = DataProvenance.SourceType.UNKNOWN;
                status = DataProvenance.QualityStatus.UNVERIFIED;
                break;

            default:
                throw new IllegalArgumentException(
                        "Unsupported parameter quality: " + qualityName
                );
        }

        String cleanSource = source == null ? "" : source.trim();

        if (cleanSource.isEmpty()) {
            sourceType = DataProvenance.SourceType.UNKNOWN;
            status = DataProvenance.QualityStatus.UNVERIFIED;
        }

        return new DataProvenance(
                code,
                sourceType,
                status,
                sourceType == DataProvenance.SourceType.UNKNOWN
                        ? null : cleanSource,
                sourceType == DataProvenance.SourceType.UNKNOWN
                        ? null : cleanSource,
                null,
                null,
                null,
                null,
                units,
                "Evidence quality does not establish local calibration."
        );
    }

    private static void requireNonNegative(
            double value,
            String label
    ) {
        if (!finite(value) || value < 0.0) {
            throw new IllegalArgumentException(
                    label + " must be finite and non-negative."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}

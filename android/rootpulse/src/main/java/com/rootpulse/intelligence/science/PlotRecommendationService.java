
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.CropProfile;
import com.rootpulse.intelligence.models.DataProvenance;
import com.rootpulse.intelligence.models.IrrigationProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.List;

/**
 * Unified evidence and plot validation layer.
 *
 * Builds the evidence report from the actual calculation input.
 * No external RecommendationQuality.Result can be injected.
 *
 * Evidence quality does not establish local calibration.
 */
public final class PlotRecommendationService {

    public static final String ET0 = "ET0";
    public static final String PLOT_AREA = "PLOT.AREA_HA";
    public static final String PREVIOUS_DEPLETION =
            "WATER.PREVIOUS_DEPLETION_MM";
    public static final String EFFECTIVE_RAINFALL =
            "WATER.EFFECTIVE_RAINFALL_MM";
    public static final String NET_IRRIGATION_APPLIED =
            "WATER.NET_IRRIGATION_APPLIED_MM";

    public static final class PlotEvidenceBundle {

        private final String plotId;
        private final List<DataProvenance> records;

        public PlotEvidenceBundle(
                String plotId,
                Collection<DataProvenance> records
        ) {
            if (plotId == null || plotId.trim().isEmpty()) {
                throw new IllegalArgumentException(
                        "Evidence plot ID is required."
                );
            }

            if (records == null) {
                throw new IllegalArgumentException(
                        "Operational evidence records are required."
                );
            }

            this.plotId = plotId.trim();
            this.records = Collections.unmodifiableList(
                    new ArrayList<>(records)
            );
        }

        public String getPlotId() {
            return plotId;
        }

        public List<DataProvenance> getRecords() {
            return records;
        }
    }

    private PlotRecommendationService() {
    }

    /**
     * Evaluates the exact plot input and its associated evidence.
     *
     * Required operational evidence:
     * ET0
     * PLOT.AREA_HA
     * WATER.PREVIOUS_DEPLETION_MM
     * WATER.EFFECTIVE_RAINFALL_MM
     * WATER.NET_IRRIGATION_APPLIED_MM
     */
    public static ValidatedCropPlotRecommendation.Result evaluate(
            CropPlotIrrigationEngine.Input input,
            PlotEvidenceBundle evidence
    ) {
        validateInput(input);
        validateEvidenceScope(input, evidence);

        List<DataProvenance> records = new ArrayList<>();

        records.addAll(
                input.crop.getAllProvenanceRecords()
        );

        records.addAll(evidence.getRecords());

        records.add(createSoilEvidence(
                "SOIL.FIELD_CAPACITY",
                input.soil.getFieldCapacity(),
                input.soil.getFieldCapacityQuality(),
                input.soil.getParameterSource(),
                "m3/m3"
        ));

        records.add(createSoilEvidence(
                "SOIL.WILTING_POINT",
                input.soil.getWiltingPoint(),
                input.soil.getWiltingPointQuality(),
                input.soil.getParameterSource(),
                "m3/m3"
        ));

        records.add(createIrrigationEvidence(
                "IRRIGATION.EFFICIENCY",
                input.irrigation.getApplicationEfficiency(),
                input.irrigation.getEfficiencyQuality(),
                input.irrigation.getParameterSource(),
                "fraction"
        ));

        List<String> critical = new ArrayList<>(
                Arrays.asList(
                        ET0,
                        PLOT_AREA,
                        PREVIOUS_DEPLETION,
                        EFFECTIVE_RAINFALL,
                        NET_IRRIGATION_APPLIED,
                        "SOIL.FIELD_CAPACITY",
                        "SOIL.WILTING_POINT",
                        "IRRIGATION.EFFICIENCY"
                )
        );

        String cropPrefix = "CROP."
                + input.crop.getCropCode()
                + ".";

        critical.addAll(Arrays.asList(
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

        records.add(createSoilEvidence(
                "SOIL.INFILTRATION_RATE",
                input.soil.getInfiltrationRateMmPerHour(),
                input.soil.getInfiltrationQuality(),
                input.soil.getParameterSource(),
                "mm/hour"
        ));

        records.add(createSoilEvidence(
                "SOIL.BULK_DENSITY",
                input.soil.getBulkDensityGPerCm3(),
                input.soil.getBulkDensityQuality(),
                input.soil.getParameterSource(),
                "g/cm3"
        ));

        records.add(createIrrigationEvidence(
                "IRRIGATION.FLOW_RATE",
                input.irrigation.getTotalFlowRateM3PerHour(),
                input.irrigation.getFlowRateQuality(),
                input.irrigation.getParameterSource(),
                "m3/hour"
        ));

        RecommendationQuality.Result quality =
                RecommendationQuality.assess(
                        critical,
                        supporting,
                        records
                );

        return ValidatedCropPlotRecommendation.evaluate(
                input,
                quality
        );
    }

    private static void validateInput(
            CropPlotIrrigationEngine.Input input
    ) {
        if (input == null) {
            throw new IllegalArgumentException(
                    "Crop irrigation input is required."
            );
        }

        if (input.crop == null
                || input.soil == null
                || input.irrigation == null) {
            throw new IllegalArgumentException(
                    "Crop, soil and irrigation profiles are required."
            );
        }

        if (!input.soil.getPlotId().equals(
                input.irrigation.getPlotId())) {
            throw new IllegalArgumentException(
                    "Soil and irrigation profiles belong to different plots."
            );
        }
    }

    private static void validateEvidenceScope(
            CropPlotIrrigationEngine.Input input,
            PlotEvidenceBundle evidence
    ) {
        if (evidence == null) {
            throw new IllegalArgumentException(
                    "Plot evidence bundle is required."
            );
        }

        if (!input.soil.getPlotId().equals(
                evidence.getPlotId())) {
            throw new IllegalArgumentException(
                    "Evidence bundle does not belong to the calculation plot."
            );
        }
    }

    private static DataProvenance createSoilEvidence(
            String code,
            Double value,
            SoilProfile.ParameterQuality quality,
            String source,
            String units
    ) {
        if (quality == null) {
            throw new IllegalArgumentException(
                    "Soil parameter quality is required: " + code
            );
        }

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
        if (quality == null) {
            throw new IllegalArgumentException(
                    "Irrigation parameter quality is required: " + code
            );
        }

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
                    "Parameter unavailable."
            );
        }

        DataProvenance.SourceType sourceType;
        DataProvenance.QualityStatus status;

        switch (qualityName) {
            case "FIELD_MEASURED":
                sourceType =
                        DataProvenance.SourceType.FIELD_MEASUREMENT;
                status =
                        DataProvenance.QualityStatus.QUALITY_CONTROLLED;
                break;

            case "LABORATORY_MEASURED":
                sourceType =
                        DataProvenance.SourceType.LABORATORY_MEASUREMENT;
                status =
                        DataProvenance.QualityStatus.QUALITY_CONTROLLED;
                break;

            case "PUBLISHED_REFERENCE":
                sourceType =
                        DataProvenance.SourceType
                                .PUBLISHED_SCIENTIFIC_REFERENCE;
                status =
                        DataProvenance.QualityStatus.QUALITY_CONTROLLED;
                break;

            case "ENGINEERING_ESTIMATE":
                sourceType =
                        DataProvenance.SourceType.MODEL_DERIVED;
                status =
                        DataProvenance.QualityStatus.ESTIMATED;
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
                "Evidence generated from the supplied plot profile."
        );
    }
}

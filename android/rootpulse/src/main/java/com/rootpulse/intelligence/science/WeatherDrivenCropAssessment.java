package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.CropProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import java.util.ArrayList;
import java.util.List;

/**
 * Connects a validated Open-Meteo daily ET0 estimate to the existing
 * crop ETc and root-zone water-balance engines.
 *
 * This is a scientific assessment bridge only. It never authorizes an
 * operational irrigation recommendation. Effective rainfall and net
 * irrigation must be supplied independently; provider raw precipitation
 * is exposed as evidence but is never substituted for effective rainfall.
 */
public final class WeatherDrivenCropAssessment {

    private WeatherDrivenCropAssessment() {
    }

    public static final class Result {
        private final OpenMeteoEt0Adapter.DailyWeatherEvidence weather;
        private final CropWaterRequirementEngine.Assessment cropAssessment;

        private Result(
                OpenMeteoEt0Adapter.DailyWeatherEvidence weather,
                CropWaterRequirementEngine.Assessment cropAssessment
        ) {
            this.weather = weather;
            this.cropAssessment = cropAssessment;
        }

        public String getDate() {
            return weather.getDate();
        }

        public double getEt0MmPerDay() {
            return weather.getEt0MmPerDay();
        }

        public Double getRawPrecipitationMm() {
            return weather.getRawPrecipitationMm();
        }

        public CropWaterRequirementEngine.Assessment getCropAssessment() {
            return cropAssessment;
        }

        /** Forecast-derived calculations are not operational advice. */
        public boolean isOperationalRecommendationAllowed() {
            return false;
        }
    }

    /**
     * @param weather validated daily provider evidence from OpenMeteoEt0Adapter
     * @param crop documented crop profile for the selected plot
     * @param soil plot-specific soil profile with known FC and WP
     * @param dayAfterPlanting crop age in days after planting
     * @param previousDepletionMm prior root-zone depletion in mm
     * @param effectiveRainfallMm independently determined effective rainfall in mm;
     *                             never pass raw Open-Meteo precipitation here
     * @param netIrrigationMm net water already entering the root zone in mm
     */
    public static Result assess(
            OpenMeteoEt0Adapter.DailyWeatherEvidence weather,
            CropProfile crop,
            SoilProfile soil,
            int dayAfterPlanting,
            double previousDepletionMm,
            double effectiveRainfallMm,
            double netIrrigationMm
    ) {
        if (weather == null) {
            throw new IllegalArgumentException(
                    "Validated daily weather evidence is required."
            );
        }
        if (weather.getEt0Provenance() == null
                || weather.getEt0Provenance().getQualityStatus()
                != com.rootpulse.intelligence.models.DataProvenance.QualityStatus.ESTIMATED
                || !"mm/day".equals(weather.getEt0Provenance().getUnits())) {
            throw new IllegalArgumentException(
                    "ET0 must retain estimated provenance and mm/day units."
            );
        }
        if (crop == null || soil == null) {
            throw new IllegalArgumentException(
                    "Crop and plot-specific soil profiles are required."
            );
        }

        CropWaterRequirementEngine.Assessment assessment =
                CropWaterRequirementEngine.assess(
                        crop,
                        soil,
                        weather.getEt0MmPerDay(),
                        dayAfterPlanting,
                        previousDepletionMm,
                        effectiveRainfallMm,
                        netIrrigationMm
                );

        return new Result(weather, assessment);
    }

    /**
     * Routes the weather ET0 evidence into the existing plot-level
     * recommendation quality gate. Because Open-Meteo ET0 is ESTIMATED,
     * the existing policy must block quantitative operational advice.
     *
     * The supplied evidence bundle must not already contain an ET0 record.
     */
    public static ValidatedCropPlotRecommendation.Result evaluatePlotRecommendation(
            OpenMeteoEt0Adapter.DailyWeatherEvidence weather,
            CropPlotIrrigationEngine.Input input,
            PlotRecommendationService.PlotEvidenceBundle evidence
    ) {
        if (weather == null || input == null || evidence == null) {
            throw new IllegalArgumentException(
                    "Weather, plot calculation input, and evidence bundle are required."
            );
        }
        if (Math.abs(input.et0MmPerDay - weather.getEt0MmPerDay()) > 1.0e-9) {
            throw new IllegalArgumentException(
                    "Plot ET0 input does not match the selected weather evidence."
            );
        }

        List<PlotEvidenceRecord> records =
                new ArrayList<>(evidence.getRecords());
        for (PlotEvidenceRecord record : records) {
            if (PlotRecommendationService.ET0.equals(record.getVariableCode())) {
                throw new IllegalArgumentException(
                        "Evidence bundle already contains an ET0 record."
                );
            }
        }
        records.add(new PlotEvidenceRecord(
                evidence.getPlotId(),
                weather.getEt0Provenance(),
                weather.getEt0MmPerDay()
        ));

        return PlotRecommendationService.evaluate(
                input,
                new PlotRecommendationService.PlotEvidenceBundle(
                        evidence.getPlotId(),
                        records
                )
        );
    }

}

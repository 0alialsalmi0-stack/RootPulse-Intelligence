package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.remote.OpenMeteoForecastClient;
import com.rootpulse.intelligence.models.CropProfile;
import com.rootpulse.intelligence.models.DataProvenance;
import com.rootpulse.intelligence.models.IrrigationProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import org.junit.Test;

import java.util.ArrayList;
import java.util.List;

import static org.junit.Assert.*;

public class WeatherDrivenCropAssessmentTest {

    private static final long RETRIEVED_AT = 1_796_860_800_000L;

    private static final String FORECAST_JSON =
            "{"
            + "\"latitude\":15.3,"
            + "\"longitude\":49.1,"
            + "\"elevation\":20,"
            + "\"timezone\":\"Asia/Aden\","
            + "\"daily_units\":{"
            + "\"temperature_2m_max\":\"°C\","
            + "\"temperature_2m_min\":\"°C\","
            + "\"precipitation_sum\":\"mm\","
            + "\"et0_fao_evapotranspiration\":\"mm\","
            + "\"relative_humidity_2m_mean\":\"%\","
            + "\"relative_humidity_2m_min\":\"%\","
            + "\"relative_humidity_2m_max\":\"%\","
            + "\"wind_speed_10m_max\":\"m/s\","
            + "\"shortwave_radiation_sum\":\"MJ/m²\"},"
            + "\"daily\":{"
            + "\"time\":[\"2026-12-10\"],"
            + "\"temperature_2m_max\":[32.0],"
            + "\"temperature_2m_min\":[21.0],"
            + "\"precipitation_sum\":[4.5],"
            + "\"et0_fao_evapotranspiration\":[5.2],"
            + "\"relative_humidity_2m_mean\":[45.0],"
            + "\"relative_humidity_2m_min\":[25.0],"
            + "\"relative_humidity_2m_max\":[70.0],"
            + "\"wind_speed_10m_max\":[4.0],"
            + "\"shortwave_radiation_sum\":[21.0]}}";

    private OpenMeteoEt0Adapter.DailyWeatherEvidence weather()
            throws Exception {
        OpenMeteoForecastClient.ForecastResponse response =
                OpenMeteoForecastClient.parseResponse(
                        FORECAST_JSON, 15.3, 49.1, RETRIEVED_AT
                );
        return OpenMeteoEt0Adapter.select(
                response, "2026-12-10", RETRIEVED_AT + 60_000L
        );
    }

    private CropProfile crop() {
        String prefix = "CROP.TOMATO.";
        String[] codes = {
                prefix + "KC_INITIAL",
                prefix + "KC_MID",
                prefix + "KC_END",
                prefix + "INITIAL_DAYS",
                prefix + "DEVELOPMENT_DAYS",
                prefix + "MID_SEASON_DAYS",
                prefix + "LATE_SEASON_DAYS",
                prefix + "ROOT_DEPTH",
                prefix + "DEPLETION_FRACTION"
        };
        List<DataProvenance> provenance = new ArrayList<>();
        for (String code : codes) {
            provenance.add(new DataProvenance(
                    code,
                    DataProvenance.SourceType.PUBLISHED_SCIENTIFIC_REFERENCE,
                    DataProvenance.QualityStatus.QUALITY_CONTROLLED,
                    "Test agronomic reference",
                    "https://example.org/agronomy-reference",
                    "2026-12-10",
                    null,
                    "seasonal",
                    "test fixture",
                    "documented",
                    "Synthetic unit-test fixture; not a local crop recommendation."
            ));
        }
        return new CropProfile(
                "TOMATO",
                "Tomato",
                CropProfile.CropCategory.VEGETABLE,
                "test-cultivar",
                0.6,
                1.15,
                0.8,
                10,
                20,
                30,
                10,
                0.5,
                0.5,
                provenance,
                "Unit-test fixture only."
        );
    }

    private SoilProfile soil() {
        return new SoilProfile(
                "plot-test",
                SoilProfile.SoilType.LOAM,
                0.30,
                0.15,
                null,
                null,
                SoilProfile.ParameterQuality.PUBLISHED_REFERENCE,
                SoilProfile.ParameterQuality.PUBLISHED_REFERENCE,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                "Unit-test fixture only",
                "Synthetic values; not field measurements."
        );
    }

    @Test
    public void connectsForecastEt0ToEtcAndRootZoneBalanceWithoutUsingRawRain()
            throws Exception {
        WeatherDrivenCropAssessment.Result result =
                WeatherDrivenCropAssessment.assess(
                        weather(),
                        crop(),
                        soil(),
                        5,
                        20.0,
                        0.0,
                        0.0
                );

        assertEquals("2026-12-10", result.getDate());
        assertEquals(5.2, result.getEt0MmPerDay(), 0.000001);
        assertEquals(4.5, result.getRawPrecipitationMm(), 0.000001);
        assertTrue(result.getCropAssessment().getEtcMmPerDay() > 0.0);
        assertEquals(
                20.0 + result.getCropAssessment().getEtcMmPerDay(),
                result.getCropAssessment().getCurrentDepletionMm(),
                0.000001
        );
        assertFalse(result.isOperationalRecommendationAllowed());
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMissingWeatherEvidence() {
        WeatherDrivenCropAssessment.assess(
                null, crop(), soil(), 5, 20.0, 0.0, 0.0
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMissingSoilWaterRetention() throws Exception {
        SoilProfile unknownSoil = new SoilProfile(
                "plot-test",
                SoilProfile.SoilType.UNKNOWN,
                null,
                null,
                null,
                null,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                "",
                "No soil test supplied."
        );
        WeatherDrivenCropAssessment.assess(
                weather(), crop(), unknownSoil, 5, 20.0, 0.0, 0.0
        );
    }

    @Test
    public void estimatedForecastEt0IsBlockedByPlotRecommendationQualityGate()
            throws Exception {
        IrrigationProfile irrigation = new IrrigationProfile(
                "plot-test",
                IrrigationProfile.Method.DRIP,
                0.80,
                null,
                IrrigationProfile.ParameterQuality.PUBLISHED_REFERENCE,
                IrrigationProfile.ParameterQuality.UNKNOWN,
                "Unit-test fixture only"
        );
        CropPlotIrrigationEngine.Input input =
                new CropPlotIrrigationEngine.Input(
                        crop(),
                        soil(),
                        irrigation,
                        5.2,
                        5,
                        20.0,
                        0.0,
                        0.0,
                        0.1
                );
        PlotRecommendationService.PlotEvidenceBundle evidence =
                new PlotRecommendationService.PlotEvidenceBundle(
                        "plot-test",
                        new ArrayList<>()
                );

        ValidatedCropPlotRecommendation.Result result =
                WeatherDrivenCropAssessment.evaluatePlotRecommendation(
                        weather(), input, evidence
                );

        assertEquals(
                ValidatedCropPlotRecommendation.DecisionStatus.BLOCKED_BY_DATA_QUALITY,
                result.getStatus()
        );
        assertFalse(result.isQuantitativeDecisionAllowed());
        assertTrue(result.getDataQuality()
                .getEstimatedCriticalVariables().contains("ET0"));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsPlotEt0ThatDoesNotMatchWeatherEvidence()
            throws Exception {
        IrrigationProfile irrigation = new IrrigationProfile(
                "plot-test",
                IrrigationProfile.Method.DRIP,
                null,
                null,
                IrrigationProfile.ParameterQuality.UNKNOWN,
                IrrigationProfile.ParameterQuality.UNKNOWN,
                ""
        );
        CropPlotIrrigationEngine.Input input =
                new CropPlotIrrigationEngine.Input(
                        crop(), soil(), irrigation,
                        6.0, 5, 20.0, 0.0, 0.0, 0.1
                );
        WeatherDrivenCropAssessment.evaluatePlotRecommendation(
                weather(),
                input,
                new PlotRecommendationService.PlotEvidenceBundle(
                        "plot-test", new ArrayList<>()
                )
        );
    }

}

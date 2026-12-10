package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.data.remote.OpenMeteoForecastClient;
import com.rootpulse.intelligence.models.DataProvenance;

import org.junit.Test;

import static org.junit.Assert.*;

public class OpenMeteoEt0AdapterTest {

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

    private OpenMeteoForecastClient.ForecastResponse response(
            String json,
            long retrievedAt
    ) throws Exception {
        return OpenMeteoForecastClient.parseResponse(
                json, 15.3, 49.1, retrievedAt
        );
    }

    @Test
    public void selectsDailyEt0AndPreservesEstimatedProvenance()
            throws Exception {
        OpenMeteoEt0Adapter.DailyWeatherEvidence evidence =
                OpenMeteoEt0Adapter.select(
                        response(FORECAST_JSON, RETRIEVED_AT),
                        "2026-12-10",
                        RETRIEVED_AT + 60_000L
                );

        assertEquals(5.2, evidence.getEt0MmPerDay(), 0.000001);
        assertEquals(4.5, evidence.getRawPrecipitationMm(), 0.000001);
        assertEquals(
                DataProvenance.QualityStatus.ESTIMATED,
                evidence.getEt0Provenance().getQualityStatus()
        );
        assertEquals(
                DataProvenance.SourceType.OPEN_WEATHER_DATA,
                evidence.getEt0Provenance().getSourceType()
        );
        assertEquals(
                "mm/day",
                evidence.getEt0Provenance().getUnits()
        );
        assertTrue(evidence.getPrecipitationProvenance()
                .getNotes().contains("not effective rainfall"));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsStaleForecast() throws Exception {
        OpenMeteoEt0Adapter.select(
                response(FORECAST_JSON, RETRIEVED_AT),
                "2026-12-10",
                RETRIEVED_AT
                        + OpenMeteoEt0Adapter.MAX_RETRIEVAL_AGE_MILLIS
                        + 1L
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMissingEt0ForRequestedDate() throws Exception {
        String missingEt0 = FORECAST_JSON.replace(
                "\"et0_fao_evapotranspiration\":[5.2]",
                "\"et0_fao_evapotranspiration\":[null]"
        );
        OpenMeteoEt0Adapter.select(
                response(missingEt0, RETRIEVED_AT),
                "2026-12-10",
                RETRIEVED_AT
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsUnsupportedEt0Unit() throws Exception {
        String wrongUnit = FORECAST_JSON.replace(
                "\"et0_fao_evapotranspiration\":\"mm\"",
                "\"et0_fao_evapotranspiration\":\"inch\""
        );
        OpenMeteoEt0Adapter.select(
                response(wrongUnit, RETRIEVED_AT),
                "2026-12-10",
                RETRIEVED_AT
        );
    }
}

package com.rootpulse.intelligence.data.remote;

import org.junit.Test;

import java.io.IOException;

import static org.junit.Assert.*;

public class OpenMeteoForecastClientTest {

    private static final String VALID_JSON =
            "{"
            + "\"latitude\":15.5,"
            + "\"longitude\":49.1,"
            + "\"elevation\":25.0,"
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
            + "\"shortwave_radiation_sum\":\"MJ/m²\""
            + "},"
            + "\"daily\":{"
            + "\"time\":[\"2026-12-04\",\"2026-12-05\"],"
            + "\"temperature_2m_max\":[32.0,33.0],"
            + "\"temperature_2m_min\":[20.0,21.0],"
            + "\"precipitation_sum\":[0.0,1.2],"
            + "\"et0_fao_evapotranspiration\":[5.1,5.4],"
            + "\"relative_humidity_2m_mean\":[45.0,47.0],"
            + "\"relative_humidity_2m_min\":[25.0,27.0],"
            + "\"relative_humidity_2m_max\":[70.0,72.0],"
            + "\"wind_speed_10m_max\":[4.0,5.0],"
            + "\"shortwave_radiation_sum\":[20.0,21.0]"
            + "}"
            + "}";

    @Test
    public void directFreeTierAccessIsDisabledByDefaultBuildConfiguration() {
        assertFalse(OpenMeteoForecastClient.isDirectAccessEnabled());
        try {
            new OpenMeteoForecastClient().fetchForecast(15.5, 49.1);
            fail("Default commercial-safe build must not call the public free endpoint.");
        } catch (IOException expected) {
            assertTrue(expected.getMessage().contains("non-commercial"));
        }
    }

    @Test
    public void parsesValidDailyForecast() throws Exception {

        OpenMeteoForecastClient.ForecastResponse response =
                OpenMeteoForecastClient.parseResponse(
                        VALID_JSON,
                        15.5,
                        49.1,
                        1000L
                );

        assertEquals(2, response.getDailyForecasts().size());

        assertEquals(
                "Asia/Aden",
                response.getTimezone()
        );

        assertEquals(
                15.5,
                response.getActualLatitude(),
                0.000001
        );

        OpenMeteoForecastClient.DailyForecast first =
                response.getDailyForecasts().get(0);

        assertEquals("2026-12-04", first.getDate());

        assertEquals(
                32.0,
                first.getTemperatureMaxC(),
                0.000001
        );

        assertEquals(
                20.0,
                first.getTemperatureMinC(),
                0.000001
        );

        assertEquals(
                5.1,
                first.getEt0Mm(),
                0.000001
        );

        assertTrue(first.hasCompleteBasicWeatherData());
        assertTrue(first.hasEt0());
        assertTrue(first.hasPrecipitation());

        assertEquals(
                1000L,
                response.getRetrievedAtMillis()
        );
    }

    @Test
    public void preservesNullValuesInsteadOfInventingData()
            throws Exception {

        String json = VALID_JSON.replace(
                "\"et0_fao_evapotranspiration\":[5.1,5.4]",
                "\"et0_fao_evapotranspiration\":[null,5.4]"
        );

        OpenMeteoForecastClient.ForecastResponse response =
                OpenMeteoForecastClient.parseResponse(
                        json,
                        15.5,
                        49.1,
                        1000L
                );

        OpenMeteoForecastClient.DailyForecast first =
                response.getDailyForecasts().get(0);

        assertNull(first.getEt0Mm());
        assertFalse(first.hasEt0());
        assertFalse(first.hasCompleteBasicWeatherData());
    }

    @Test
    public void rejectsInvalidLatitude() throws Exception {

        try {
            OpenMeteoForecastClient.parseResponse(
                    VALID_JSON,
                    95.0,
                    49.1,
                    1000L
            );

            fail("Invalid latitude should be rejected.");

        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("Latitude"));
        }
    }

    @Test
    public void rejectsInvalidLongitude() throws Exception {

        try {
            OpenMeteoForecastClient.parseResponse(
                    VALID_JSON,
                    15.5,
                    190.0,
                    1000L
            );

            fail("Invalid longitude should be rejected.");

        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("Longitude"));
        }
    }

    @Test
    public void rejectsMismatchedDailyArrays() throws Exception {

        String json = VALID_JSON.replace(
                "\"precipitation_sum\":[0.0,1.2]",
                "\"precipitation_sum\":[0.0]"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsNegativePrecipitation() throws Exception {

        String json = VALID_JSON.replace(
                "\"precipitation_sum\":[0.0,1.2]",
                "\"precipitation_sum\":[-1.0,1.2]"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsNegativeEt0() throws Exception {

        String json = VALID_JSON.replace(
                "\"et0_fao_evapotranspiration\":[5.1,5.4]",
                "\"et0_fao_evapotranspiration\":[-2.0,5.4]"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsInvalidHumidity() throws Exception {

        String json = VALID_JSON.replace(
                "\"relative_humidity_2m_mean\":[45.0,47.0]",
                "\"relative_humidity_2m_mean\":[145.0,47.0]"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsTemperatureRangeInversion() throws Exception {

        String json = VALID_JSON.replace(
                "\"temperature_2m_max\":[32.0,33.0]",
                "\"temperature_2m_max\":[18.0,33.0]"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsMalformedJson() {

        try {
            OpenMeteoForecastClient.parseResponse(
                    "{invalid",
                    15.5,
                    49.1,
                    1000L
            );

            fail("Malformed JSON should be rejected.");

        } catch (IOException expected) {
            assertNotNull(expected.getMessage());
        }
    }

    private static void expectIOException(String json)
            throws Exception {

        try {
            OpenMeteoForecastClient.parseResponse(
                    json,
                    15.5,
                    49.1,
                    1000L
            );

            fail("Invalid response should be rejected.");

        } catch (IOException expected) {
            assertNotNull(expected.getMessage());
        }
    }
}

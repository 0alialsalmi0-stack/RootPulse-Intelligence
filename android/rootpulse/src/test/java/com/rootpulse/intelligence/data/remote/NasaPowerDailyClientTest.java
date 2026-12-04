
package com.rootpulse.intelligence.data.remote;

import org.junit.Test;

import java.io.IOException;

import static org.junit.Assert.*;

public class NasaPowerDailyClientTest {

    private static final String VALID_JSON =
            "{"
            + "\"header\":{"
            + "\"fill_value\":-999.0,"
            + "\"time_standard\":\"UTC\","
            + "\"latitude\":15.5,"
            + "\"longitude\":49.1,"
            + "\"api\":{\"version\":\"test-version\"},"
            + "\"sources\":[\"MERRA2\",\"CERES\"]"
            + "},"
            + "\"parameters\":{"
            + "\"T2M\":{\"units\":\"C\",\"longname\":\"Temperature\"},"
            + "\"T2M_MAX\":{\"units\":\"C\",\"longname\":\"Maximum temperature\"},"
            + "\"T2M_MIN\":{\"units\":\"C\",\"longname\":\"Minimum temperature\"},"
            + "\"PRECTOTCORR\":{\"units\":\"mm/day\",\"longname\":\"Precipitation\"},"
            + "\"ALLSKY_SFC_SW_DWN\":{\"units\":\"MJ/m2/day\",\"longname\":\"Solar radiation\"}"
            + "},"
            + "\"properties\":{\"parameter\":{"
            + "\"T2M\":{\"20261201\":29.2,\"20261202\":30.1},"
            + "\"T2M_MAX\":{\"20261201\":34.0,\"20261202\":35.0},"
            + "\"T2M_MIN\":{\"20261201\":23.0,\"20261202\":24.0},"
            + "\"PRECTOTCORR\":{\"20261201\":0.0,\"20261202\":1.4},"
            + "\"ALLSKY_SFC_SW_DWN\":{\"20261201\":21.2,\"20261202\":20.8}"
            + "}}"
            + "}"
            ;

    @Test
    public void parsesValidDailyResponse() throws Exception {
        NasaPowerDailyClient.DailyResponse response =
                NasaPowerDailyClient.parseResponse(
                        VALID_JSON, 15.5, 49.1,
                        "20261201", "20261202",
                        "https://example.test/request", 123456L
                );

        assertEquals(2, response.getRecords().size());
        assertEquals("UTC", response.getTimeStandard());
        assertEquals("test-version", response.getApiVersion());
        assertEquals(123456L, response.getRetrievedAtMillis());

        NasaPowerDailyClient.DailyRecord first =
                response.getRecords().get(0);

        assertEquals("2026-12-01", first.getDate());
        assertEquals(29.2, first.getValue("T2M"), 0.000001);
        assertEquals(34.0, first.getValue("T2M_MAX"), 0.000001);
        assertEquals(23.0, first.getValue("T2M_MIN"), 0.000001);
        assertEquals(0.0, first.getValue("PRECTOTCORR"), 0.000001);

        assertEquals(
                "C",
                response.getParameters().get("T2M").getUnits()
        );
    }

    @Test
    public void convertsFillValueToNull() throws Exception {
        String json = VALID_JSON.replace(
                "\"20261202\":1.4",
                "\"20261202\":-999.0"
        );

        NasaPowerDailyClient.DailyResponse response =
                parse(json);

        assertNull(
                response.getRecords().get(1)
                        .getValue("PRECTOTCORR")
        );
    }

    @Test
    public void preservesJsonNullAsMissing() throws Exception {
        String json = VALID_JSON.replace(
                "\"20261202\":1.4",
                "\"20261202\":null"
        );

        NasaPowerDailyClient.DailyResponse response =
                parse(json);

        assertNull(
                response.getRecords().get(1)
                        .getValue("PRECTOTCORR")
        );
    }

    @Test
    public void rejectsNegativePrecipitation() throws Exception {
        String json = VALID_JSON.replace(
                "\"20261201\":0.0,\"20261202\":1.4",
                "\"20261201\":-2.0,\"20261202\":1.4"
        );
        expectIOException(json);
    }

    @Test
    public void rejectsNegativeSolarRadiation() throws Exception {
        String json = VALID_JSON.replace(
                "\"20261201\":21.2",
                "\"20261201\":-5.0"
        );
        expectIOException(json);
    }

    @Test
    public void rejectsImplausibleTemperature() throws Exception {
        String json = VALID_JSON.replace(
                "\"20261201\":29.2",
                "\"20261201\":150.0"
        );
        expectIOException(json);
    }

    @Test
    public void rejectsMissingParameterSeries() throws Exception {
        String json = VALID_JSON.replace(
                "\"ALLSKY_SFC_SW_DWN\":{\"20261201\":21.2,\"20261202\":20.8}",
                "\"ALLSKY_SFC_SW_DWN\":null"
        );
        expectIOException(json);
    }

    @Test
    public void rejectsDateOutsideRequestedRange() throws Exception {
        String json = VALID_JSON.replace(
                "20261202",
                "20261203"
        );
        expectIOException(json);
    }

    @Test
    public void rejectsMalformedJson() {
        try {
            parse("{broken");
            fail("Malformed JSON must be rejected.");
        } catch (IOException expected) {
            assertNotNull(expected.getMessage());
        }
    }

    @Test
    public void buildsCorrectRequestUrl() throws Exception {
        String url = NasaPowerDailyClient.buildRequestUrl(
                15.5, 49.1, "20261201", "20261231"
        );

        assertTrue(url.contains("community=AG"));
        assertTrue(url.contains("latitude=15.500000"));
        assertTrue(url.contains("longitude=49.100000"));
        assertTrue(url.contains("start=20261201"));
        assertTrue(url.contains("end=20261231"));
        assertTrue(url.contains("format=JSON"));
        assertTrue(url.contains("time-standard=UTC"));
        assertTrue(url.contains("PRECTOTCORR"));
    }

    @Test
    public void rejectsReversedDateRange() throws Exception {
        try {
            NasaPowerDailyClient.buildRequestUrl(
                    15.5, 49.1, "20261231", "20261201"
            );
            fail("Reversed date range must be rejected.");
        } catch (IllegalArgumentException expected) {
            assertNotNull(expected.getMessage());
        }
    }

    private static NasaPowerDailyClient.DailyResponse parse(
            String json
    ) throws IOException {
        return NasaPowerDailyClient.parseResponse(
                json,
                15.5,
                49.1,
                "20261201",
                "20261202",
                "https://example.test/request",
                123456L
        );
    }

    private static void expectIOException(
            String json
    ) throws Exception {
        try {
            parse(json);
            fail("Invalid NASA POWER response must be rejected.");
        } catch (IOException expected) {
            assertNotNull(expected.getMessage());
        }
    }
}

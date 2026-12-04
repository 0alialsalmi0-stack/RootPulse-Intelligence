
package com.rootpulse.intelligence.data.remote;

import org.junit.Test;

import java.io.IOException;

import static org.junit.Assert.*;

public class NasaPowerDailyClientTest {

    private static final String VALID_JSON =
            "{"
            + "\"type\":\"Feature\","
            + "\"geometry\":{"
            + "\"type\":\"Point\","
            + "\"coordinates\":[49.124,14.543,115.03]"
            + "},"
            + "\"header\":{"
            + "\"fill_value\":-999.0,"
            + "\"time_standard\":\"UTC\","
            + "\"api\":{\"version\":\"v2.10.5\"},"
            + "\"sources\":[\"MERRA2\",\"SYN1DEG\",\"POWER\"]"
            + "},"
            + "\"parameters\":{"
            + "\"T2M\":{\"units\":\"C\",\"longname\":\"Temperature at 2 Meters\"},"
            + "\"T2M_MAX\":{\"units\":\"C\",\"longname\":\"Temperature Maximum\"},"
            + "\"T2M_MIN\":{\"units\":\"C\",\"longname\":\"Temperature Minimum\"},"
            + "\"PRECTOTCORR\":{\"units\":\"mm/day\",\"longname\":\"Precipitation Corrected\"},"
            + "\"ALLSKY_SFC_SW_DWN\":{\"units\":\"MJ/m^2/day\",\"longname\":\"Solar Radiation\"}"
            + "},"
            + "\"properties\":{\"parameter\":{"
            + "\"T2M\":{\"20251101\":28.42,\"20251102\":28.0,\"20251103\":27.84},"
            + "\"T2M_MAX\":{\"20251101\":31.16,\"20251102\":30.14,\"20251103\":30.23},"
            + "\"T2M_MIN\":{\"20251101\":26.71,\"20251102\":26.5,\"20251103\":26.25},"
            + "\"PRECTOTCORR\":{\"20251101\":0.0,\"20251102\":0.0,\"20251103\":0.0},"
            + "\"ALLSKY_SFC_SW_DWN\":{\"20251101\":21.22,\"20251102\":20.87,\"20251103\":21.49}"
            + "}}"
            + "}";

    @Test
    public void parsesRealisticNasaPowerResponse() throws Exception {

        NasaPowerDailyClient.DailyResponse response =
                NasaPowerDailyClient.parseResponse(
                        VALID_JSON,
                        14.5425,
                        49.1242,
                        "20251101",
                        "20251103",
                        "https://example.test/request",
                        123456L
                );

        assertEquals(3, response.getRecords().size());
        assertEquals("UTC", response.getTimeStandard());
        assertEquals("v2.10.5", response.getApiVersion());
        assertEquals(123456L, response.getRetrievedAtMillis());

        NasaPowerDailyClient.DailyRecord first =
                response.getRecords().get(0);

        assertEquals("2025-11-01", first.getDate());

        assertEquals(
                28.42,
                first.getValue("T2M"),
                0.000001
        );

        assertEquals(
                31.16,
                first.getValue("T2M_MAX"),
                0.000001
        );

        assertEquals(
                26.71,
                first.getValue("T2M_MIN"),
                0.000001
        );

        assertEquals(
                0.0,
                first.getValue("PRECTOTCORR"),
                0.000001
        );

        assertEquals(
                21.22,
                first.getValue("ALLSKY_SFC_SW_DWN"),
                0.000001
        );

        assertEquals(
                "C",
                response.getParameters()
                        .get("T2M")
                        .getUnits()
        );

        assertEquals(
                "mm/day",
                response.getParameters()
                        .get("PRECTOTCORR")
                        .getUnits()
        );
    }

    @Test
    public void readsActualCoordinatesAndElevationFromGeometry()
            throws Exception {

        NasaPowerDailyClient.DailyResponse response = parse(
                VALID_JSON
        );

        assertEquals(
                14.543,
                response.getActualLatitude(),
                0.000001
        );

        assertEquals(
                49.124,
                response.getActualLongitude(),
                0.000001
        );

        assertEquals(
                115.03,
                response.getActualElevationMeters(),
                0.000001
        );

        assertEquals(
                14.5425,
                response.getRequestedLatitude(),
                0.000001
        );

        assertEquals(
                49.1242,
                response.getRequestedLongitude(),
                0.000001
        );
    }

    @Test
    public void usesHeaderCoordinatesWhenGeometryIsMissing()
            throws Exception {

        String json = VALID_JSON.replace(
                "\"geometry\":{"
                        + "\"type\":\"Point\","
                        + "\"coordinates\":[49.124,14.543,115.03]"
                        + "},",
                ""
        ).replace(
                "\"fill_value\":-999.0,",
                "\"fill_value\":-999.0,"
                        + "\"latitude\":15.5,"
                        + "\"longitude\":49.1,"
        );

        NasaPowerDailyClient.DailyResponse response = parse(json);

        assertEquals(
                15.5,
                response.getActualLatitude(),
                0.000001
        );

        assertEquals(
                49.1,
                response.getActualLongitude(),
                0.000001
        );

        assertNull(response.getActualElevationMeters());
    }

    @Test
    public void convertsFillValueToNull() throws Exception {

        String json = VALID_JSON.replace(
                "\"20251102\":0.0",
                "\"20251102\":-999.0"
        );

        NasaPowerDailyClient.DailyResponse response = parse(json);

        assertNull(
                response.getRecords().get(1)
                        .getValue("PRECTOTCORR")
        );
    }

    @Test
    public void preservesJsonNullAsMissing() throws Exception {

        String json = VALID_JSON.replace(
                "\"20251102\":0.0",
                "\"20251102\":null"
        );

        NasaPowerDailyClient.DailyResponse response = parse(json);

        assertNull(
                response.getRecords().get(1)
                        .getValue("PRECTOTCORR")
        );
    }

    @Test
    public void rejectsNegativePrecipitation() throws Exception {

        String json = VALID_JSON.replace(
                "\"20251101\":0.0,\"20251102\":0.0",
                "\"20251101\":-2.0,\"20251102\":0.0"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsNegativeSolarRadiation() throws Exception {

        String json = VALID_JSON.replace(
                "\"20251101\":21.22",
                "\"20251101\":-5.0"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsImplausibleTemperature() throws Exception {

        String json = VALID_JSON.replace(
                "\"20251101\":28.42",
                "\"20251101\":150.0"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsMissingParameterSeries() throws Exception {

        String json = VALID_JSON.replace(
                "\"ALLSKY_SFC_SW_DWN\":{"
                        + "\"20251101\":21.22,"
                        + "\"20251102\":20.87,"
                        + "\"20251103\":21.49}",
                "\"ALLSKY_SFC_SW_DWN\":null"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsDateOutsideRequestedRange() throws Exception {

        String json = VALID_JSON.replace(
                "20251103",
                "20251104"
        );

        expectIOException(json);
    }

    @Test
    public void rejectsInvalidGeometryCoordinates() throws Exception {

        String json = VALID_JSON.replace(
                "[49.124,14.543,115.03]",
                "[200.0,14.543,115.03]"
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
                14.5425,
                49.1242,
                "20251101",
                "20251130"
        );

        assertTrue(url.contains("community=AG"));
        assertTrue(url.contains("latitude=14.542500"));
        assertTrue(url.contains("longitude=49.124200"));
        assertTrue(url.contains("start=20251101"));
        assertTrue(url.contains("end=20251130"));
        assertTrue(url.contains("format=JSON"));
        assertTrue(url.contains("time-standard=UTC"));
        assertTrue(url.contains("PRECTOTCORR"));
    }

    @Test
    public void rejectsReversedDateRange() throws Exception {

        try {
            NasaPowerDailyClient.buildRequestUrl(
                    15.5,
                    49.1,
                    "20251130",
                    "20251101"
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
                14.5425,
                49.1242,
                "20251101",
                "20251103",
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

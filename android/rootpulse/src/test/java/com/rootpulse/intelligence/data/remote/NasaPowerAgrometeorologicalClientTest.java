
package com.rootpulse.intelligence.data.remote;

import com.rootpulse.intelligence.science.NasaPowerEt0Adapter;

import org.junit.Test;

import static org.junit.Assert.*;

public class NasaPowerAgrometeorologicalClientTest {

    private static final String SAMPLE_JSON =
            "{"
            + "\"type\":\"Feature\","
            + "\"geometry\":{"
            + "\"type\":\"Point\","
            + "\"coordinates\":[49.124,14.543,115.03]"
            + "},"
            + "\"properties\":{\"parameter\":{"
            + "\"T2M_MAX\":{"
            + "\"20251101\":31.16,"
            + "\"20251102\":30.14,"
            + "\"20251103\":30.23},"
            + "\"T2M_MIN\":{"
            + "\"20251101\":26.71,"
            + "\"20251102\":26.5,"
            + "\"20251103\":26.25},"
            + "\"RH2M\":{"
            + "\"20251101\":48.93,"
            + "\"20251102\":54.94,"
            + "\"20251103\":55.29},"
            + "\"WS2M\":{"
            + "\"20251101\":2.54,"
            + "\"20251102\":2.36,"
            + "\"20251103\":2.49},"
            + "\"PRECTOT\":{"
            + "\"20251101\":-999.0,"
            + "\"20251102\":-999.0,"
            + "\"20251103\":-999.0},"
            + "\"ALLSKY_SFC_SW_DWN\":{"
            + "\"20251101\":21.22,"
            + "\"20251102\":20.87,"
            + "\"20251103\":21.49}"
            + "}},"
            + "\"header\":{"
            + "\"fill_value\":-999.0,"
            + "\"time_standard\":\"UTC\","
            + "\"api\":{\"version\":\"v2.10.5\"}"
            + "},"
            + "\"parameters\":{"
            + "\"T2M_MAX\":{\"units\":\"C\",\"longname\":\"Maximum temperature\"},"
            + "\"T2M_MIN\":{\"units\":\"C\",\"longname\":\"Minimum temperature\"},"
            + "\"RH2M\":{\"units\":\"%\",\"longname\":\"Relative humidity\"},"
            + "\"WS2M\":{\"units\":\"m/s\",\"longname\":\"Wind speed\"},"
            + "\"PRECTOT\":{\"units\":\"mm/day\",\"longname\":\"Total precipitation\"},"
            + "\"ALLSKY_SFC_SW_DWN\":{\"units\":\"MJ/m^2/day\",\"longname\":\"Solar radiation\"}"
            + "}"
            + "}";

    @Test
    public void parsesActualNasaResponseAndPreservesMissingRainfall()
            throws Exception {

        NasaPowerAgrometeorologicalClient.DailyResponse response =
                NasaPowerAgrometeorologicalClient.parseResponse(
                        SAMPLE_JSON,
                        14.5425,
                        49.1242,
                        "20251101",
                        "20251103",
                        "https://example.test",
                        123456L
                );

        assertEquals(3, response.getRecords().size());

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
                response.getElevationMeters(),
                0.001
        );

        NasaPowerAgrometeorologicalClient.DailyRecord first =
                response.getRecords().get(0);

        assertEquals(
                31.16,
                first.getValue("T2M_MAX"),
                0.001
        );

        assertEquals(
                48.93,
                first.getValue("RH2M"),
                0.001
        );

        assertEquals(
                2.54,
                first.getValue("WS2M"),
                0.001
        );

        assertNull(first.getValue("PRECTOT"));
    }

    @Test
    public void calculatesEt0WhenCriticalWeatherDataExists()
            throws Exception {

        NasaPowerAgrometeorologicalClient.DailyResponse response =
                NasaPowerAgrometeorologicalClient.parseResponse(
                        SAMPLE_JSON,
                        14.5425,
                        49.1242,
                        "20251101",
                        "20251103",
                        "https://example.test",
                        123456L
                );

        NasaPowerEt0Adapter.Assessment assessment =
                NasaPowerEt0Adapter.calculate(response);

        assertEquals(3, assessment.getDailyResults().size());
        assertEquals(3, assessment.getCalculatedDaysCount());
        assertEquals(0, assessment.getMissingEt0DaysCount());

        for (NasaPowerEt0Adapter.DailyEt0 day
                : assessment.getDailyResults()) {

            assertTrue(day.isCalculated());
            assertNotNull(day.getEt0MmPerDay());
            assertTrue(day.getEt0MmPerDay() >= 0.0);

            // Missing rainfall must remain missing.
            assertNull(day.getRainfallMm());
        }
    }

    @Test
    public void rejectsInvalidHumidityUnits() throws Exception {

        String invalid = SAMPLE_JSON.replace(
                "\"units\":\"%\"",
                "\"units\":\"C\""
        );

        try {
            NasaPowerAgrometeorologicalClient.parseResponse(
                    invalid,
                    14.5425,
                    49.1242,
                    "20251101",
                    "20251103",
                    "https://example.test",
                    123456L
            );

            fail("Expected invalid humidity units to be rejected.");

        } catch (java.io.IOException expected) {
            assertTrue(expected.getMessage().contains("units"));
        }
    }

    @Test
    public void rejectsNegativeNonFillRainfall() throws Exception {

        String invalid = SAMPLE_JSON.replace(
                "\"20251101\":-999.0",
                "\"20251101\":-5.0"
        );

        try {
            NasaPowerAgrometeorologicalClient.parseResponse(
                    invalid,
                    14.5425,
                    49.1242,
                    "20251101",
                    "20251103",
                    "https://example.test",
                    123456L
            );

            fail("Expected negative rainfall to be rejected.");

        } catch (java.io.IOException expected) {
            assertTrue(expected.getMessage().contains("Negative"));
        }
    }
}

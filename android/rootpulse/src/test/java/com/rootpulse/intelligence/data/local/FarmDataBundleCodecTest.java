package com.rootpulse.intelligence.data.local;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

import static org.junit.Assert.*;

public class FarmDataBundleCodecTest {
    private static final String POLYGON =
            "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]}";

    @Test
    public void exportsAndImportsValidatedFarmAndPlotBundle() {
        FarmProfile farm = FarmProfile.create(
                "Backup farm", 15.2, 49.1, 2.0, "DATE_PALM",
                "Barhi", "2026-01-01", "Sandy loam", null, null,
                "", "DRIP", "WELL", 2.0, 0.85, FarmProfile.LOCATION_MANUAL
        );
        PlotProfile plot = PlotProfile.create(
                farm.getFarmId(), "Plot 1", POLYGON, 0.8, "TOMATO",
                "Local", "2026-10-01", "MID_SEASON", "SANDY_LOAM",
                0.24, 0.11, "Soil report SR-1; user supplied",
                "DRIP", 1.0, 0.82
        );

        String json = FarmDataBundleCodec.exportBundle(
                Collections.singletonList(farm),
                Collections.singletonList(plot)
        );
        FarmDataBundleCodec.Bundle restored =
                FarmDataBundleCodec.importBundle(json);

        assertEquals(1, restored.getFarms().size());
        assertEquals(1, restored.getPlots().size());
        assertEquals(farm.getFarmId(), restored.getFarms().get(0).getFarmId());
        assertEquals("WELL", restored.getFarms().get(0).getWaterSource());
        assertEquals(plot.getPlotId(), restored.getPlots().get(0).getPlotId());
        assertEquals("USER_ENTERED_UNVERIFIED",
                restored.getPlots().get(0).getSoilParameterQuality());
    }

    @Test
    public void roundTripsUnknownFarmAreaWithoutConvertingItToZero() {
        FarmProfile farm = FarmProfile.create(
                "Unknown-area backup", null, null, null, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        String json = FarmDataBundleCodec.exportBundle(
                Collections.singletonList(farm), Collections.emptyList());
        FarmProfile restored = FarmDataBundleCodec.importBundle(json)
                .getFarms().get(0);
        assertNull(restored.getAreaHectares());
    }

    @Test
    public void importsLegacyBackupWithoutWaterSourceAsUnknown() {
        String json = "{\"schema_version\":1,\"farms\":[{"
                + "\"farmId\":\"legacy\",\"name\":\"Legacy farm\","
                + "\"latitude\":null,\"longitude\":null,\"areaHectares\":1,"
                + "\"cropCode\":\"TOMATO\",\"cultivar\":\"\","
                + "\"plantingDateIso\":\"\",\"soilType\":\"\","
                + "\"fieldCapacity\":null,\"wiltingPoint\":null,"
                + "\"soilParameterSource\":\"\",\"soilParameterQuality\":\"UNKNOWN\","
                + "\"irrigationMethod\":\"\",\"flowRateM3PerHour\":null,"
                + "\"applicationEfficiency\":null,\"locationSource\":\"UNKNOWN\","
                + "\"createdAtEpochMillis\":1790000000000}],\"plots\":[]}";
        FarmDataBundleCodec.Bundle restored = FarmDataBundleCodec.importBundle(json);
        assertEquals("", restored.getFarms().get(0).getWaterSource());
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsPlotWithoutExportedParentFarm() {
        PlotProfile plot = PlotProfile.create(
                "unknown-farm", "Plot", POLYGON, 1.0, "TOMATO",
                "", "", "", "", null, null, "", "", null, null
        );
        FarmDataBundleCodec.exportBundle(
                Collections.emptyList(), Collections.singletonList(plot)
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsUnsupportedBackupSchema() {
        FarmDataBundleCodec.importBundle(
                "{\"schema_version\":99,\"farms\":[],\"plots\":[]}"
        );
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsInvalidImportedSoilEvidence() {
        String json = "{\"schema_version\":1,\"farms\":[{"
                + "\"farmId\":\"f1\",\"name\":\"Farm\","
                + "\"latitude\":null,\"longitude\":null,"
                + "\"areaHectares\":1,\"cropCode\":\"TOMATO\","
                + "\"cultivar\":\"\",\"plantingDateIso\":\"\","
                + "\"soilType\":\"\",\"fieldCapacity\":0.3,"
                + "\"wiltingPoint\":0.1,\"soilParameterSource\":\"\","
                + "\"soilParameterQuality\":\"QUALITY_CONTROLLED\","
                + "\"irrigationMethod\":\"\",\"flowRateM3PerHour\":null,"
                + "\"applicationEfficiency\":null,\"locationSource\":\"UNKNOWN\","
                + "\"createdAtEpochMillis\":1790000000000}],\"plots\":[]}";
        FarmDataBundleCodec.importBundle(json);
    }
}

package com.rootpulse.intelligence.data.local;

import android.content.Context;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.models.PlotWaterBalanceState;
import com.rootpulse.intelligence.science.RootZoneWaterBalanceEnvelope;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;

import java.util.Arrays;
import java.util.Collections;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
public class PlotWaterBalanceStateServiceTest {
    private static final String POLYGON =
            "{\"type\":\"Polygon\",\"coordinates\":[[[49.0,15.0],"
                    + "[49.1,15.0],[49.1,15.1],[49.0,15.1],[49.0,15.0]]]}";

    private Context context;
    private FarmRepository farms;
    private PlotRepository plots;
    private PlotWaterBalanceStateService service;

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        farms = new FarmRepository(context);
        plots = new PlotRepository(context);
        service = new PlotWaterBalanceStateService(context);
    }

    @After
    public void tearDown() {
        if (service != null) service.close();
        if (plots != null) plots.close();
        if (farms != null) farms.close();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    private String createPlot() {
        FarmProfile farm = FarmProfile.create(
                "Water-state service farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        farms.insert(farm);
        PlotProfile plot = PlotProfile.create(
                farm.getFarmId(), "Plot 1", POLYGON, 0.5, "TOMATO",
                "", "2026-10-01", "VEGETATIVE", "",
                null, null, "", "DRIP", null, null
        );
        plots.insert(plot);
        return plot.getPlotId();
    }

    private RootZoneWaterBalanceEnvelope.Range range(
            double min,
            double max,
            String label
    ) {
        return new RootZoneWaterBalanceEnvelope.Range(min, max, label);
    }

    @Test
    public void initializesPhysicalEnvelopeAndAdvancesOneConsecutiveDay() {
        String plotId = createPlot();
        PlotWaterBalanceState initial = service.initializePhysicalEnvelope(
                plotId,
                "2026-12-01",
                range(100.0, 120.0, "taw"),
                range(0.4, 0.5, "p"),
                Arrays.asList("soilgrids:plot-1", "crop-reference:tomato"),
                "Initial depletion is unknown; retain the full physical 0..TAW envelope."
        );

        assertEquals(0.0, initial.getDepletionMinMm(), 0.000001);
        assertEquals(120.0, initial.getDepletionMaxMm(), 0.000001);
        assertEquals(40.0, initial.getRawMinMm(), 0.000001);
        assertEquals(60.0, initial.getRawMaxMm(), 0.000001);
        assertTrue(initial.isUsableForNextDay());
        assertEquals(
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                initial.getInitializationMode()
        );

        PlotWaterBalanceState next = service.advanceOneDay(
                plotId,
                "2026-12-02",
                range(0.4, 0.5, "p"),
                range(5.0, 6.0, "etc"),
                range(0.0, 1.0, "effectiveRain"),
                range(0.0, 0.0, "netIrrigation"),
                Arrays.asList(
                        "weather:era5:2026-12-02",
                        "crop-reference:tomato",
                        "soilgrids:plot-1"
                )
        );

        assertEquals(4.0, next.getDepletionMinMm(), 0.000001);
        assertEquals(120.0, next.getDepletionMaxMm(), 0.000001);
        assertEquals(PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                next.getStatus());
        assertEquals(1, next.getScenarioCount());
        assertEquals(1, next.getValidScenarioCount());
        assertEquals(RootZoneWaterBalanceEnvelope.MODEL_VERSION,
                next.getModelVersion());
        assertEquals(2, service.getHistory(plotId, 10).size());
    }

    @Test
    public void refusesToSkipDaysAndRequiresExplicitGapReinitialization() {
        String plotId = createPlot();
        service.initializePhysicalEnvelope(
                plotId, "2026-12-01",
                range(100.0, 120.0, "taw"),
                range(0.4, 0.5, "p"),
                Collections.singletonList("soilgrids:plot-1"),
                "Initial physical envelope."
        );

        try {
            service.advanceOneDay(
                    plotId, "2026-12-03",
                    range(0.4, 0.5, "p"),
                    range(5.0, 6.0, "etc"),
                    range(0.0, 1.0, "rain"),
                    range(0.0, 0.0, "irrigation"),
                    Collections.singletonList("weather:2026-12-03")
            );
            fail("A daily gap must not be silently skipped.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("consecutive"));
        }

        service.appendIncompleteDay(
                plotId,
                "2026-12-02",
                Collections.singletonList("weather:2026-12-02"),
                "Daily crop ET could not be calculated because Kc evidence was unavailable."
        );
        assertEquals(PlotWaterBalanceState.Status.INCOMPLETE,
                service.getLatest(plotId).getStatus());
        assertFalse(service.getLatest(plotId).isUsableForNextDay());

        try {
            service.advanceOneDay(
                    plotId, "2026-12-03",
                    range(0.4, 0.5, "p"),
                    range(5.0, 6.0, "etc"),
                    range(0.0, 1.0, "rain"),
                    range(0.0, 0.0, "irrigation"),
                    Collections.singletonList("weather:2026-12-03")
            );
            fail("An incomplete state must block later propagation.");
        } catch (IllegalStateException expected) {
            assertTrue(expected.getMessage().contains("No usable previous plot state"));
        }

        PlotWaterBalanceState reset = service.reinitializeAfterGap(
                plotId,
                "2026-12-10",
                range(100.0, 120.0, "taw"),
                range(0.4, 0.5, "p"),
                Arrays.asList("soilgrids:plot-1", "crop-reference:tomato"),
                "Reinitialized after a daily evidence gap; prior state was not replayed."
        );
        assertEquals("2026-12-10", reset.getStateDateIso());
        assertTrue(reset.isUsableForNextDay());
        assertEquals(
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                reset.getInitializationMode()
        );
    }

    @Test
    public void requiresSourceProvenanceAndExplicitPhysicalInitializationReason() {
        String plotId = createPlot();
        try {
            service.initializePhysicalEnvelope(
                    plotId,
                    "2026-12-01",
                    range(100.0, 120.0, "taw"),
                    range(0.4, 0.5, "p"),
                    Collections.<String>emptyList(),
                    "No source evidence."
            );
            fail("Initial state requires source provenance.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("provenance source"));
        }

        try {
            service.initializePhysicalEnvelope(
                    plotId,
                    "2026-12-01",
                    range(100.0, 120.0, "taw"),
                    range(0.4, 0.5, "p"),
                    Collections.singletonList("soilgrids:plot-1"),
                    " "
            );
            fail("Initial state requires an explicit reason.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("reason"));
        }
    }

    @Test
    public void refusesToAdvanceWhenModelVersionDoesNotMatchCurrentEngine() {
        String plotId = createPlot();
        PlotWaterBalanceState legacy = PlotWaterBalanceState.createInitial(
                plotId,
                "2026-12-01",
                0.0,
                120.0,
                100.0,
                120.0,
                40.0,
                60.0,
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                "legacy-model-version",
                "{\"method\":\"PHYSICAL_ENVELOPE_0_TO_TAW\","
                        + "\"source_ids\":[\"soilgrids:plot-1\"]}",
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                "Legacy model state."
        );
        try (PlotWaterBalanceStateRepository repository =
                     new PlotWaterBalanceStateRepository(context)) {
            repository.insertInitialState(legacy);
        }

        try {
            service.advanceOneDay(
                    plotId, "2026-12-02",
                    range(0.4, 0.5, "p"),
                    range(5.0, 6.0, "etc"),
                    range(0.0, 1.0, "rain"),
                    range(0.0, 0.0, "irrigation"),
                    Collections.singletonList("weather:2026-12-02")
            );
            fail("State from another model version must not be propagated.");
        } catch (IllegalStateException expected) {
            assertTrue(expected.getMessage().contains("model version changed"));
        }
    }
}

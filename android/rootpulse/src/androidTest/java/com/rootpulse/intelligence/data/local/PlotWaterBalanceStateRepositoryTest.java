package com.rootpulse.intelligence.data.local;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;
import com.rootpulse.intelligence.models.PlotWaterBalanceState;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import java.util.List;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class PlotWaterBalanceStateRepositoryTest {
    private static final String POLYGON =
            "{\"type\":\"Polygon\",\"coordinates\":[[[49.0,15.0],"
                    + "[49.1,15.0],[49.1,15.1],[49.0,15.1],[49.0,15.0]]]}";

    private Context context;
    private FarmRepository farms;
    private PlotRepository plots;
    private PlotWaterBalanceStateRepository states;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        farms = new FarmRepository(context);
        plots = new PlotRepository(context);
        states = new PlotWaterBalanceStateRepository(context);
    }

    @After
    public void tearDown() {
        if (states != null) states.close();
        if (plots != null) plots.close();
        if (farms != null) farms.close();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    private String createPlot() {
        FarmProfile farm = FarmProfile.create(
                "State test farm", null, null, 1.0, "TOMATO",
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

    private PlotWaterBalanceState initialState(String plotId, String day, String reason) {
        return PlotWaterBalanceState.createInitial(
                plotId,
                day,
                0.0,
                120.0,
                100.0,
                120.0,
                null,
                null,
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE,
                "bounded-water-balance-v1",
                "{\"method\":\"PHYSICAL_ENVELOPE_0_TO_TAW\","
                        + "\"source_ids\":[\"soil-context:plot-1\",\"crop-reference:tomato\"]}",
                PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                reason
        );
    }

    private PlotWaterBalanceState propagatedState(
            String plotId,
            String day,
            PlotWaterBalanceState.Status status
    ) {
        boolean blocked = status == PlotWaterBalanceState.Status.CONFLICTED
                || status == PlotWaterBalanceState.Status.INCOMPLETE;
        return PlotWaterBalanceState.createPropagated(
                plotId,
                day,
                blocked ? null : 10.0,
                blocked ? null : 110.0,
                blocked ? null : 100.0,
                blocked ? null : 120.0,
                blocked ? null : 30.0,
                blocked ? null : 60.0,
                status,
                blocked ? 0 : 59049,
                blocked ? 0 : 59049,
                "bounded-water-balance-v1",
                "{\"method\":\"LOW_MID_HIGH_SENSITIVITY_GRID\","
                        + "\"source_ids\":[\"weather:era5:2026-12-01\","
                        + "\"crop-reference:tomato\",\"soil-context:plot-1\"]}"
        );
    }

    @Test
    public void persistsInitialPhysicalEnvelopeAndOnlyAppendsNextDay() {
        String plotId = createPlot();
        String reason = "No local soil-water measurement; initialize with physical 0..TAW envelope.";
        PlotWaterBalanceState initial = initialState(plotId, "2026-11-30", reason);

        states.insertInitialState(initial);

        PlotWaterBalanceState loadedInitial = states.getLatest(plotId);
        assertNotNull(loadedInitial);
        assertEquals(PlotWaterBalanceState.InitializationMode.PHYSICAL_ENVELOPE,
                loadedInitial.getInitializationMode());
        assertTrue(loadedInitial.isUsableForNextDay());
        assertEquals(0.0, loadedInitial.getDepletionMinMm(), 0.000001);
        assertEquals(120.0, loadedInitial.getDepletionMaxMm(), 0.000001);
        assertEquals(PlotWaterBalanceState.STATE_SEMANTICS,
                loadedInitial.getStateSemantics());

        states.appendNextDayState(propagatedState(
                plotId,
                "2026-12-01",
                PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE
        ));

        PlotWaterBalanceState latest = states.getLatestUsableForNextDay(plotId);
        assertNotNull(latest);
        assertEquals("2026-12-01", latest.getStateDateIso());
        assertEquals(59049, latest.getScenarioCount());
        assertEquals(2, states.getHistory(plotId, 10).size());
        assertEquals("2026-11-30",
                states.getHistory(plotId, 10).get(1).getStateDateIso());
    }

    @Test
    public void rejectsDateGapsAndBlocksProgressionAfterConflictedState() {
        String plotId = createPlot();
        states.insertInitialState(initialState(
                plotId,
                "2026-11-30",
                "Initial physical envelope because no direct soil-water measurement exists."
        ));

        try {
            states.appendNextDayState(propagatedState(
                    plotId,
                    "2026-12-02",
                    PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE
            ));
            fail("A missing daily state must not be silently skipped.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("consecutive"));
        }

        states.appendNextDayState(propagatedState(
                plotId,
                "2026-12-01",
                PlotWaterBalanceState.Status.CONFLICTED
        ));
        assertNull(states.getLatestUsableForNextDay(plotId));

        try {
            states.appendNextDayState(propagatedState(
                    plotId,
                    "2026-12-02",
                    PlotWaterBalanceState.Status.UNCERTAIN_OR_INCOMPLETE_RANGE
            ));
            fail("A conflicted state must block daily progression.");
        } catch (IllegalStateException expected) {
            assertTrue(expected.getMessage().contains("blocked"));
        }

        String reason = "Reinitialized after a conflicted evidence interval.";
        states.reinitializeAfterGap(
                initialState(plotId, "2026-12-10", reason),
                reason
        );
        assertEquals("2026-12-10", states.getLatest(plotId).getStateDateIso());
        assertTrue(states.getLatestUsableForNextDay(plotId).isUsableForNextDay());
    }

    @Test
    public void rejectsDuplicateInitialStateAndUnknownPlot() {
        String plotId = createPlot();
        states.insertInitialState(initialState(
                plotId,
                "2026-11-30",
                "Initial physical envelope from soil and crop reference ranges."
        ));

        try {
            states.insertInitialState(initialState(
                    plotId,
                    "2026-12-01",
                    "Duplicate initialization attempt."
            ));
            fail("A second initial state must not replace the existing timeline.");
        } catch (IllegalStateException expected) {
            assertTrue(expected.getMessage().contains("already exists"));
        }

        try {
            states.insertInitialState(initialState(
                    "missing-plot",
                    "2026-11-30",
                    "Attempted initialization for an unknown plot."
            ));
            fail("Unknown plot IDs must be rejected.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("does not exist"));
        }
    }

    @Test
    public void plotDeletionCascadesItsWaterStatesAndPlotSpecificOperations() {
        String plotId = createPlot();
        PlotProfile plot = plots.getById(plotId);
        farms.insertOperation(FarmOperation.createForPlot(
                plot.getFarmId(),
                plotId,
                FarmOperation.Type.IRRIGATION,
                1765000000000L,
                5.0,
                FarmOperation.QuantityBasis.MEASURED,
                "Flow meter",
                "Measured plot irrigation"
        ));
        states.insertInitialState(initialState(
                plotId,
                "2026-11-30",
                "Initial physical envelope from soil and crop reference ranges."
        ));

        assertEquals(1, farms.getRecentOperationsForPlot(plotId, 10).size());
        assertEquals(1, states.getHistory(plotId, 10).size());

        plots.delete(plotId);

        assertTrue(farms.getRecentOperationsForPlot(plotId, 10).isEmpty());
        assertTrue(states.getHistory(plotId, 10).isEmpty());
    }

    @Test
    public void rejectsPlotOperationAssignedToAnotherFarm() {
        String plotId = createPlot();
        FarmProfile otherFarm = FarmProfile.create(
                "Other farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN
        );
        farms.insert(otherFarm);

        try {
            farms.insertOperation(FarmOperation.createForPlot(
                    otherFarm.getFarmId(),
                    plotId,
                    FarmOperation.Type.IRRIGATION,
                    1765000000000L,
                    5.0,
                    FarmOperation.QuantityBasis.MEASURED,
                    "Flow meter",
                    "Cross-farm operation must be rejected"
            ));
            fail("A plot must not accept an operation from another farm.");
        } catch (IllegalArgumentException expected) {
            assertTrue(expected.getMessage().contains("does not belong"));
        }
    }

    @Test
    public void migrationFromVersionFiveAddsPlotOperationAndStateTables() {
        SQLiteDatabase legacy = SQLiteDatabase.openOrCreateDatabase(
                context.getDatabasePath(FarmDatabaseHelper.DATABASE_NAME), null
        );
        legacy.execSQL("CREATE TABLE farm_profiles (farm_id TEXT PRIMARY KEY NOT NULL)");
        legacy.execSQL("CREATE TABLE farm_plots (plot_id TEXT PRIMARY KEY NOT NULL)");
        legacy.execSQL(
                "CREATE TABLE farm_operations (operation_id TEXT PRIMARY KEY NOT NULL, "
                        + "farm_id TEXT NOT NULL, occurred_at_epoch_ms INTEGER NOT NULL, "
                        + "created_at_epoch_ms INTEGER NOT NULL)"
        );
        legacy.setVersion(5);
        legacy.close();

        FarmDatabaseHelper upgraded = new FarmDatabaseHelper(context);
        SQLiteDatabase db = upgraded.getWritableDatabase();

        boolean hasPlotId = false;
        try (Cursor columns = db.rawQuery(
                "PRAGMA table_info(" + FarmDatabaseHelper.TABLE_OPERATIONS + ")",
                null
        )) {
            int name = columns.getColumnIndexOrThrow("name");
            while (columns.moveToNext()) {
                hasPlotId |= FarmDatabaseHelper.COL_OPERATION_PLOT_ID.equals(
                        columns.getString(name)
                );
            }
        }
        assertTrue(hasPlotId);

        try (Cursor table = db.rawQuery(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                new String[]{FarmDatabaseHelper.TABLE_PLOT_WATER_BALANCE_STATES}
        )) {
            assertTrue(table.moveToFirst());
        }

        boolean hasPlotForeignKey = false;
        try (Cursor foreignKeys = db.rawQuery(
                "PRAGMA foreign_key_list(" + FarmDatabaseHelper.TABLE_OPERATIONS + ")",
                null
        )) {
            int tableIndex = foreignKeys.getColumnIndexOrThrow("table");
            while (foreignKeys.moveToNext()) {
                hasPlotForeignKey |= FarmDatabaseHelper.TABLE_PLOTS.equals(
                        foreignKeys.getString(tableIndex)
                );
            }
        }
        assertTrue(hasPlotForeignKey);
        upgraded.close();
    }
}

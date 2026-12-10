package com.rootpulse.intelligence.data.local;

import android.content.Context;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
public class PlotRepositoryTest {
    private Context context;
    private FarmRepository farms;
    private PlotRepository plots;
    private FarmProfile parent;

    private static final String POLYGON =
            "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]}";

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        farms = new FarmRepository(context);
        plots = new PlotRepository(context);
        parent = FarmProfile.create(
                "Parent farm", 15.2, 49.1, 2.0, "DATE_PALM",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_MANUAL
        );
        farms.insert(parent);
    }

    @After
    public void tearDown() {
        plots.close();
        farms.close();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void storesListsUpdatesAndDeletesPlotOffline() {
        PlotProfile plot = PlotProfile.create(
                parent.getFarmId(), "North plot", POLYGON, 0.75,
                "TOMATO", "Local cultivar", "2026-10-01", "MID_SEASON",
                "SANDY_LOAM", 0.24, 0.11, "User soil report; not verified",
                "DRIP", 1.5, 0.85
        );
        plots.insert(plot);
        PlotProfile loaded = plots.getById(plot.getPlotId());
        assertNotNull(loaded);
        assertEquals(parent.getFarmId(), loaded.getFarmId());
        assertEquals("TOMATO", loaded.getCropCode());
        assertEquals(0.75, loaded.getAreaHectares(), 0.000001);
        assertEquals("USER_ENTERED_UNVERIFIED", loaded.getSoilParameterQuality());
        assertEquals(1, plots.getByFarmId(parent.getFarmId()).size());

        PlotProfile changed = new PlotProfile(
                loaded.getPlotId(), loaded.getFarmId(), "North plot edited",
                loaded.getGeometryGeoJson(), loaded.getAreaHectares(),
                loaded.getCropCode(), loaded.getCultivar(),
                loaded.getPlantingDateIso(), "LATE_SEASON",
                loaded.getSoilType(), loaded.getFieldCapacity(),
                loaded.getWiltingPoint(), loaded.getSoilParameterSource(),
                loaded.getSoilParameterQuality(), loaded.getIrrigationMethod(),
                loaded.getFlowRateM3PerHour(), loaded.getApplicationEfficiency(),
                loaded.getCreatedAtEpochMillis(),
                loaded.getUpdatedAtEpochMillis() + 1
        );
        assertEquals(1, plots.update(changed));
        assertEquals("North plot edited", plots.getById(plot.getPlotId()).getName());
        assertEquals("LATE_SEASON", plots.getById(plot.getPlotId()).getCropStageCode());
        assertEquals(1, plots.delete(plot.getPlotId()));
        assertNull(plots.getById(plot.getPlotId()));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsPlotWithUnknownParentFarm() {
        PlotProfile plot = PlotProfile.create(
                "missing-farm", "Plot", POLYGON, 1.0, "TOMATO",
                "", "", "", "", null, null, "", "", null, null
        );
        plots.insert(plot);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsUnclosedPolygonRing() {
        PlotProfile.create(
                parent.getFarmId(), "Bad geometry",
                "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],[49.11,15.2],[49.11,15.21],[49.1,15.21]]]}",
                1.0, "TOMATO", "", "", "", "", null, null, "", "", null, null
        );
    }

    @Test
    public void farmDeleteCascadesToItsPlots() {
        PlotProfile plot = PlotProfile.create(
                parent.getFarmId(), "North plot", POLYGON, 0.75,
                "TOMATO", "", "", "", "", null, null, "", "", null, null
        );
        plots.insert(plot);
        assertEquals(1, farms.delete(parent.getFarmId()));
        assertNull(plots.getById(plot.getPlotId()));
    }
}

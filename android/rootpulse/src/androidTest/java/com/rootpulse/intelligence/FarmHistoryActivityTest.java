package com.rootpulse.intelligence;

import android.content.Context;
import android.content.Intent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;
import android.widget.Spinner;

import androidx.test.core.app.ActivityScenario;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.local.PlotRepository;
import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public final class FarmHistoryActivityTest {
    private Context context;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @After
    public void tearDown() {
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
    }

    @Test
    public void displaysFarmAndPlotOperationHistoryFromLocalDatabase() throws Exception {
        FarmRepository farms = new FarmRepository(context);
        PlotRepository plots = new PlotRepository(context);
        FarmProfile farm = FarmProfile.create(
                "مزرعة الاختبار", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        farms.insert(farm);
        PlotProfile plot = PlotProfile.create(
                farm.getFarmId(), "القطعة الشمالية",
                "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],"
                        + "[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]}",
                0.75, "TOMATO", "", "", "", "", null, null, "",
                "", null, null);
        plots.insert(plot);
        farms.insertOperation(FarmOperation.createForPlot(
                farm.getFarmId(), plot.getPlotId(),
                FarmOperation.Type.IRRIGATION, System.currentTimeMillis(),
                12.0, FarmOperation.QuantityBasis.MEASURED,
                "عداد تدفق", "سجل اختبار للري"));
        farms.close();
        plots.close();

        Intent intent = new Intent(context, FarmHistoryActivity.class);
        intent.putExtra(FarmHistoryActivity.EXTRA_FARM_ID, farm.getFarmId());
        try (ActivityScenario<FarmHistoryActivity> scenario =
                     ActivityScenario.launch(intent)) {
            AtomicBoolean loaded = new AtomicBoolean(false);
            long deadline = System.currentTimeMillis() + 7000L;
            while (!loaded.get() && System.currentTimeMillis() < deadline) {
                scenario.onActivity(activity -> {
                    View root = activity.getWindow().getDecorView();
                    loaded.set(findText(root, "النطاق: القطعة الشمالية") != null
                            && findText(root, "سجل اختبار للري") != null);
                });
                if (!loaded.get()) Thread.sleep(50L);
            }
            assertTrue("Plot-specific operation history did not load from SQLite",
                    loaded.get());
            scenario.onActivity(activity -> {
                View root = activity.getWindow().getDecorView();
                assertNotNull(findText(root, "السجل محفوظ محليًا ويظل قابلًا للقراءة دون اتصال. تُزامن السجلات إلى خادم RootPulse المستقل عند إعداد حساب التجربة وتوفر الاتصال."));
                assertNotNull(findText(root, "الكمية: 12.00 مم (قياس)"));
            });
        }
    }

    @Test
    public void plotFilterShowsOnlyEventsBelongingToSelectedPlot() throws Exception {
        FarmRepository farms = new FarmRepository(context);
        PlotRepository plots = new PlotRepository(context);
        FarmProfile farm = FarmProfile.create(
                "مزرعة التصفية", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        farms.insert(farm);
        PlotProfile north = PlotProfile.create(
                farm.getFarmId(), "شمالية",
                "{\"type\":\"Polygon\",\"coordinates\":[[[49.1,15.2],"
                        + "[49.11,15.2],[49.11,15.21],[49.1,15.21],[49.1,15.2]]]}",
                0.4, "TOMATO", "", "", "", "", null, null, "", "", null, null);
        PlotProfile south = PlotProfile.create(
                farm.getFarmId(), "جنوبية",
                "{\"type\":\"Polygon\",\"coordinates\":[[[49.2,15.2],"
                        + "[49.21,15.2],[49.21,15.21],[49.2,15.21],[49.2,15.2]]]}",
                0.6, "TOMATO", "", "", "", "", null, null, "", "", null, null);
        plots.insert(north);
        plots.insert(south);
        farms.insertOperation(FarmOperation.createForPlot(
                farm.getFarmId(), north.getPlotId(),
                FarmOperation.Type.FIELD_OBSERVATION, System.currentTimeMillis(),
                null, FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", "ملاحظة القطعة الشمالية"));
        farms.insertOperation(FarmOperation.createForPlot(
                farm.getFarmId(), south.getPlotId(),
                FarmOperation.Type.FIELD_OBSERVATION, System.currentTimeMillis() + 1,
                null, FarmOperation.QuantityBasis.NOT_QUANTIFIED,
                "", "ملاحظة القطعة الجنوبية"));
        farms.close();
        plots.close();

        Intent intent = new Intent(context, FarmHistoryActivity.class);
        intent.putExtra(FarmHistoryActivity.EXTRA_FARM_ID, farm.getFarmId());
        try (ActivityScenario<FarmHistoryActivity> scenario =
                     ActivityScenario.launch(intent)) {
            AtomicBoolean bothLoaded = new AtomicBoolean(false);
            long deadline = System.currentTimeMillis() + 7000L;
            while (!bothLoaded.get() && System.currentTimeMillis() < deadline) {
                scenario.onActivity(activity -> {
                    View root = activity.getWindow().getDecorView();
                    bothLoaded.set(findText(root, "ملاحظة القطعة الشمالية") != null
                            && findText(root, "ملاحظة القطعة الجنوبية") != null);
                });
                if (!bothLoaded.get()) Thread.sleep(50L);
            }
            assertTrue("All-plot history did not load both records", bothLoaded.get());

            scenario.onActivity(activity -> {
                Spinner spinner = findSpinner(activity.getWindow().getDecorView());
                assertNotNull(spinner);
                int northPosition = -1;
                for (int i = 2; i < spinner.getCount(); i++) {
                    if ("شمالية".contentEquals(spinner.getItemAtPosition(i).toString())) {
                        northPosition = i;
                        break;
                    }
                }
                assertTrue("North plot must be present in the filter", northPosition >= 2);
                spinner.setSelection(northPosition);
            });
            AtomicBoolean filtered = new AtomicBoolean(false);
            deadline = System.currentTimeMillis() + 3000L;
            while (!filtered.get() && System.currentTimeMillis() < deadline) {
                scenario.onActivity(activity -> {
                    View root = activity.getWindow().getDecorView();
                    filtered.set(findText(root, "ملاحظة القطعة الشمالية") != null
                            && findText(root, "ملاحظة القطعة الجنوبية") == null);
                });
                if (!filtered.get()) Thread.sleep(50L);
            }
            assertTrue("Selecting a plot must filter out other plot events", filtered.get());
        }
    }

    private static Spinner findSpinner(View root) {
        if (root instanceof Spinner) return (Spinner) root;
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Spinner found = findSpinner(group.getChildAt(i));
                if (found != null) return found;
            }
        }
        return null;
    }

    private static TextView findText(View root, String value) {
        if (root instanceof TextView && value.contentEquals(((TextView) root).getText())) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView found = findText(group.getChildAt(i), value);
                if (found != null) return found;
            }
        }
        return null;
    }
}

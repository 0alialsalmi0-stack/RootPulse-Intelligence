package com.rootpulse.intelligence;

import android.content.Context;
import android.content.Intent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Spinner;

import androidx.test.core.app.ActivityScenario;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;

import com.rootpulse.intelligence.data.local.FarmDatabaseHelper;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.models.FarmProfile;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public final class PilotConnectionActivityTest {
    private Context context;

    @Before
    public void setUp() {
        context = ApplicationProvider.getApplicationContext();
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        context.getSharedPreferences("rootpulse_pilot_session", Context.MODE_PRIVATE)
                .edit().clear().commit();
    }

    @After
    public void tearDown() {
        context.deleteDatabase(FarmDatabaseHelper.DATABASE_NAME);
        context.getSharedPreferences("rootpulse_pilot_session", Context.MODE_PRIVATE)
                .edit().clear().commit();
    }

    @Test
    public void opensAssessmentScreenWithTheSelectedFarmPreselected() throws Exception {
        FarmProfile farm = FarmProfile.create(
                "My selected farm", null, null, 1.0, "TOMATO",
                "", "", "", null, null, "", "", null, null,
                FarmProfile.LOCATION_UNKNOWN);
        try (FarmRepository repository = new FarmRepository(context)) {
            repository.insert(farm);
        }

        Intent intent = new Intent(context, PilotConnectionActivity.class);
        intent.putExtra(PilotConnectionActivity.EXTRA_FARM_ID, farm.getFarmId());
        try (ActivityScenario<PilotConnectionActivity> scenario =
                     ActivityScenario.launch(intent)) {
            AtomicBoolean selected = new AtomicBoolean(false);
            long deadline = System.currentTimeMillis() + 7000L;
            while (!selected.get() && System.currentTimeMillis() < deadline) {
                scenario.onActivity(activity -> {
                    List<Spinner> spinners = new ArrayList<>();
                    collectSpinners(activity.getWindow().getDecorView(), spinners);
                    if (!spinners.isEmpty() && spinners.get(0).getSelectedItem() != null) {
                        selected.set(spinners.get(0).getSelectedItem().toString()
                                .contains("My selected farm"));
                    }
                });
                if (!selected.get()) Thread.sleep(40L);
            }
            assertTrue("Assessment screen did not preselect the farm opened from its card.",
                    selected.get());
        }
    }

    private static void collectSpinners(View root, List<Spinner> out) {
        if (root instanceof Spinner) out.add((Spinner) root);
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                collectSpinners(group.getChildAt(i), out);
            }
        }
    }
}

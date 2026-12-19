package com.rootpulse.genoua.sandbox;

import androidx.test.core.app.ActivityScenario;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class SandboxActivityTest {
    @Test public void hostShellLaunchesAndRunsLocalScenario() {
        try (ActivityScenario<SandboxActivity> scenario =
                     ActivityScenario.launch(SandboxActivity.class)) {
            scenario.onActivity(activity -> {
                assertNotNull(activity.findViewById(android.R.id.content));
                assertTrue(SandboxScenario.evidenceSummary().contains("DEMO_ONLY"));
            });
        }
    }
}

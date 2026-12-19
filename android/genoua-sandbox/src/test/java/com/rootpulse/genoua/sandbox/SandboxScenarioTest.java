package com.rootpulse.genoua.sandbox;

import org.junit.Test;
import static org.junit.Assert.*;

public class SandboxScenarioTest {
    @Test public void demoFixturesAreExplicitlyNonOperational() {
        assertTrue(SandboxScenario.farmSummary().contains("اصطناعية"));
        assertTrue(SandboxScenario.plotSummary().contains("غير حقيقية"));
        assertTrue(SandboxScenario.evidenceSummary().contains("NOT_ASSESSED"));
        assertTrue(SandboxScenario.safetySummary().contains("BLOCKED_BY_EVIDENCE"));
        assertFalse(SandboxScenario.safetySummary().contains("لتر"));
    }
}

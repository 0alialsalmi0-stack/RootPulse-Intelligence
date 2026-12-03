package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.DataProvenance;
import org.junit.Test;

import static org.junit.Assert.*;

public class PlotEvidenceRecordTest {

    private DataProvenance validEvidence() {
        return new DataProvenance(
                "ET0",
                DataProvenance.SourceType.FIELD_MEASUREMENT,
                DataProvenance.QualityStatus.PRELIMINARY,
                "Field station",
                "FIELD-001",
                null, null, "Daily", "Initial",
                "mm/day", "Test evidence"
        );
    }

    private DataProvenance missingEvidence() {
        return new DataProvenance(
                "ET0",
                DataProvenance.SourceType.UNKNOWN,
                DataProvenance.QualityStatus.MISSING,
                null, null, null, null, null, null,
                "mm/day", "Missing evidence"
        );
    }

    @Test
    public void storesPlotAndValue() {
        PlotEvidenceRecord record = new PlotEvidenceRecord(
                "PLOT-001", validEvidence(), 5.25
        );
        assertEquals("PLOT-001", record.getPlotId());
        assertEquals("ET0", record.getVariableCode());
        assertEquals(Double.valueOf(5.25), record.getNumericValue());
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsBlankPlotId() {
        new PlotEvidenceRecord(" ", validEvidence(), 5.25);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNullProvenance() {
        new PlotEvidenceRecord("PLOT-001", null, 5.25);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsMissingNumericValue() {
        new PlotEvidenceRecord("PLOT-001", validEvidence(), null);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsValueForMissingEvidence() {
        new PlotEvidenceRecord("PLOT-001", missingEvidence(), 5.25);
    }

    @Test
    public void acceptsMissingEvidenceWithoutValue() {
        PlotEvidenceRecord record = new PlotEvidenceRecord(
                "PLOT-001", missingEvidence(), null
        );
        assertNull(record.getNumericValue());
        assertTrue(record.getProvenance().isMissing());
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsInfiniteValue() {
        new PlotEvidenceRecord(
                "PLOT-001", validEvidence(),
                Double.POSITIVE_INFINITY
        );
    }
}

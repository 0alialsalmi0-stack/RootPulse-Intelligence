package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.DataProvenance;

/**
 * Evidence record bound to one agricultural plot.
 * Stores the exact numeric value and its provenance.
 */
public final class PlotEvidenceRecord {

    private final String plotId;
    private final DataProvenance provenance;
    private final Double numericValue;

    public PlotEvidenceRecord(
            String plotId,
            DataProvenance provenance,
            Double numericValue
    ) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Evidence plot ID is required."
            );
        }

        if (provenance == null) {
            throw new IllegalArgumentException(
                    "Evidence provenance is required."
            );
        }

        if (numericValue != null
                && (Double.isNaN(numericValue)
                || Double.isInfinite(numericValue))) {
            throw new IllegalArgumentException(
                    "Evidence value must be finite."
            );
        }

        if (provenance.isMissing() && numericValue != null) {
            throw new IllegalArgumentException(
                    "Missing evidence cannot have a numeric value."
            );
        }

        if (!provenance.isMissing() && numericValue == null) {
            throw new IllegalArgumentException(
                    "Available evidence requires a numeric value."
            );
        }

        this.plotId = plotId.trim();
        this.provenance = provenance;
        this.numericValue = numericValue;
    }

    public String getPlotId() {
        return plotId;
    }

    public DataProvenance getProvenance() {
        return provenance;
    }

    public Double getNumericValue() {
        return numericValue;
    }

    public String getVariableCode() {
        return provenance.getVariableCode();
    }
}

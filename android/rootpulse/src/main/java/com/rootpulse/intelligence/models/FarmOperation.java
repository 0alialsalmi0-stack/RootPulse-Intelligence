package com.rootpulse.intelligence.models;

import java.util.UUID;

/**
 * Immutable, offline-first record of a farm operation or field observation.
 * Forecast rainfall is deliberately not a supported operation type.
 */
public final class FarmOperation {

    public enum Type {
        IRRIGATION,
        OBSERVED_RAINFALL,
        FIELD_OBSERVATION
    }

    public enum QuantityBasis {
        MEASURED,
        ESTIMATED,
        NOT_QUANTIFIED
    }

    private final String operationId;
    private final String farmId;
    private final String plotId;
    private final Type type;
    private final long occurredAtEpochMillis;
    private final Double waterDepthMm;
    private final QuantityBasis quantityBasis;
    private final String sourceDescription;
    private final String notes;
    private final long createdAtEpochMillis;

    private FarmOperation(
            String operationId,
            String farmId,
            String plotId,
            Type type,
            long occurredAtEpochMillis,
            Double waterDepthMm,
            QuantityBasis quantityBasis,
            String sourceDescription,
            String notes,
            long createdAtEpochMillis
    ) {
        requireText(operationId, "Operation ID");
        requireText(farmId, "Farm ID");
        if (plotId != null && plotId.trim().isEmpty()) {
            throw new IllegalArgumentException("Plot ID must be non-empty when supplied.");
        }
        if (type == null || quantityBasis == null) {
            throw new IllegalArgumentException("Operation type and quantity basis are required.");
        }
        if (occurredAtEpochMillis <= 0L || createdAtEpochMillis <= 0L) {
            throw new IllegalArgumentException("Operation timestamps must be positive.");
        }
        if (waterDepthMm != null && (!finite(waterDepthMm)
                || waterDepthMm <= 0.0 || waterDepthMm > 10000.0)) {
            throw new IllegalArgumentException(
                    "Water depth must be finite, greater than 0, and at most 10000 mm."
            );
        }

        String source = clean(sourceDescription);
        String cleanNotes = clean(notes);

        if (type == Type.FIELD_OBSERVATION) {
            if (waterDepthMm != null
                    || quantityBasis != QuantityBasis.NOT_QUANTIFIED) {
                throw new IllegalArgumentException(
                        "Field observations cannot contain a water quantity."
                );
            }
            if (cleanNotes.isEmpty()) {
                throw new IllegalArgumentException(
                        "A field observation requires notes."
                );
            }
        } else if (type == Type.OBSERVED_RAINFALL) {
            if (waterDepthMm == null
                    || quantityBasis == QuantityBasis.NOT_QUANTIFIED) {
                throw new IllegalArgumentException(
                        "Observed rainfall requires a measured or estimated depth."
                );
            }
            requireText(source, "Rainfall measurement source");
        } else if (waterDepthMm == null) {
            if (quantityBasis != QuantityBasis.NOT_QUANTIFIED) {
                throw new IllegalArgumentException(
                        "An unquantified irrigation event must use NOT_QUANTIFIED."
                );
            }
        } else {
            if (quantityBasis == QuantityBasis.NOT_QUANTIFIED) {
                throw new IllegalArgumentException(
                        "A quantified irrigation event requires MEASURED or ESTIMATED basis."
                );
            }
            requireText(source, "Irrigation quantity source");
        }

        if (cleanNotes.length() > 2000 || source.length() > 500) {
            throw new IllegalArgumentException("Operation text exceeds supported length.");
        }

        this.operationId = operationId.trim();
        this.farmId = farmId.trim();
        this.plotId = plotId == null ? null : plotId.trim();
        this.type = type;
        this.occurredAtEpochMillis = occurredAtEpochMillis;
        this.waterDepthMm = waterDepthMm;
        this.quantityBasis = quantityBasis;
        this.sourceDescription = source;
        this.notes = cleanNotes;
        this.createdAtEpochMillis = createdAtEpochMillis;
    }

    public static FarmOperation create(
            String farmId,
            Type type,
            long occurredAtEpochMillis,
            Double waterDepthMm,
            QuantityBasis quantityBasis,
            String sourceDescription,
            String notes
    ) {
        return new FarmOperation(
                UUID.randomUUID().toString(),
                farmId,
                null,
                type,
                occurredAtEpochMillis,
                waterDepthMm,
                quantityBasis,
                sourceDescription,
                notes,
                System.currentTimeMillis()
        );
    }

    public static FarmOperation createForPlot(
            String farmId,
            String plotId,
            Type type,
            long occurredAtEpochMillis,
            Double waterDepthMm,
            QuantityBasis quantityBasis,
            String sourceDescription,
            String notes
    ) {
        return new FarmOperation(
                UUID.randomUUID().toString(),
                farmId,
                plotId,
                type,
                occurredAtEpochMillis,
                waterDepthMm,
                quantityBasis,
                sourceDescription,
                notes,
                System.currentTimeMillis()
        );
    }

    public static FarmOperation restore(
            String operationId,
            String farmId,
            Type type,
            long occurredAtEpochMillis,
            Double waterDepthMm,
            QuantityBasis quantityBasis,
            String sourceDescription,
            String notes,
            long createdAtEpochMillis
    ) {
        return new FarmOperation(
                operationId, farmId, null, type, occurredAtEpochMillis,
                waterDepthMm, quantityBasis, sourceDescription, notes,
                createdAtEpochMillis
        );
    }

    public String getOperationId() { return operationId; }
    public static FarmOperation restoreForPlot(
            String operationId,
            String farmId,
            String plotId,
            Type type,
            long occurredAtEpochMillis,
            Double waterDepthMm,
            QuantityBasis quantityBasis,
            String sourceDescription,
            String notes,
            long createdAtEpochMillis
    ) {
        return new FarmOperation(
                operationId, farmId, plotId, type, occurredAtEpochMillis,
                waterDepthMm, quantityBasis, sourceDescription, notes,
                createdAtEpochMillis
        );
    }

    public String getFarmId() { return farmId; }
    public String getPlotId() { return plotId; }
    public Type getType() { return type; }
    public long getOccurredAtEpochMillis() { return occurredAtEpochMillis; }
    public Double getWaterDepthMm() { return waterDepthMm; }
    public QuantityBasis getQuantityBasis() { return quantityBasis; }
    public String getSourceDescription() { return sourceDescription; }
    public String getNotes() { return notes; }
    public long getCreatedAtEpochMillis() { return createdAtEpochMillis; }

    private static void requireText(String value, String label) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException(label + " is required.");
        }
    }

    private static String clean(String value) {
        return value == null ? "" : value.trim();
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }
}

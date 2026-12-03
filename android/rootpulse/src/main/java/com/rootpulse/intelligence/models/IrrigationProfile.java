
package com.rootpulse.intelligence.models;

/**
 * Irrigation configuration for one agricultural field or plot.
 *
 * Efficiency must come from a documented source or local measurement.
 * No irrigation efficiency is assumed by default.
 */
public final class IrrigationProfile {

    public enum Method {
        DRIP,
        SURFACE_FLOOD,
        FURROW,
        SPRINKLER,
        MICRO_SPRINKLER,
        SUBSURFACE_DRIP,
        OTHER
    }

    public enum ParameterQuality {
        FIELD_MEASURED,
        PUBLISHED_REFERENCE,
        ENGINEERING_ESTIMATE,
        UNKNOWN
    }

    private final String plotId;
    private final Method method;
    private final Double applicationEfficiency;
    private final Double totalFlowRateM3PerHour;
    private final ParameterQuality efficiencyQuality;
    private final ParameterQuality flowRateQuality;
    private final String parameterSource;

    public IrrigationProfile(
            String plotId,
            Method method,
            Double applicationEfficiency,
            Double totalFlowRateM3PerHour,
            ParameterQuality efficiencyQuality,
            ParameterQuality flowRateQuality,
            String parameterSource
    ) {
        if (plotId == null || plotId.trim().isEmpty()) {
            throw new IllegalArgumentException(
                    "Plot ID is required."
            );
        }

        if (method == null) {
            throw new IllegalArgumentException(
                    "Irrigation method is required."
            );
        }

        if (efficiencyQuality == null || flowRateQuality == null) {
            throw new IllegalArgumentException(
                    "Parameter quality is required."
            );
        }

        validateEfficiency(
                applicationEfficiency,
                efficiencyQuality
        );

        validateFlowRate(
                totalFlowRateM3PerHour,
                flowRateQuality
        );

        this.plotId = plotId.trim();
        this.method = method;
        this.applicationEfficiency = applicationEfficiency;
        this.totalFlowRateM3PerHour = totalFlowRateM3PerHour;
        this.efficiencyQuality = efficiencyQuality;
        this.flowRateQuality = flowRateQuality;
        this.parameterSource = parameterSource == null
                ? ""
                : parameterSource.trim();
    }

    public String getPlotId() {
        return plotId;
    }

    public Method getMethod() {
        return method;
    }

    public Double getApplicationEfficiency() {
        return applicationEfficiency;
    }

    public Double getTotalFlowRateM3PerHour() {
        return totalFlowRateM3PerHour;
    }

    public ParameterQuality getEfficiencyQuality() {
        return efficiencyQuality;
    }

    public ParameterQuality getFlowRateQuality() {
        return flowRateQuality;
    }

    public String getParameterSource() {
        return parameterSource;
    }

    public boolean hasValidEfficiency() {
        return applicationEfficiency != null
                && efficiencyQuality != ParameterQuality.UNKNOWN;
    }

    public boolean hasKnownFlowRate() {
        return totalFlowRateM3PerHour != null
                && totalFlowRateM3PerHour > 0.0
                && flowRateQuality != ParameterQuality.UNKNOWN;
    }

    private static void validateEfficiency(
            Double efficiency,
            ParameterQuality quality
    ) {
        if (efficiency == null) {
            if (quality != ParameterQuality.UNKNOWN) {
                throw new IllegalArgumentException(
                        "Missing efficiency must have UNKNOWN quality."
                );
            }
            return;
        }

        if (!finite(efficiency)
                || efficiency <= 0.0
                || efficiency > 1.0
                || quality == ParameterQuality.UNKNOWN) {
            throw new IllegalArgumentException(
                    "Invalid application efficiency or quality."
            );
        }
    }

    private static void validateFlowRate(
            Double flowRate,
            ParameterQuality quality
    ) {
        if (flowRate == null) {
            if (quality != ParameterQuality.UNKNOWN) {
                throw new IllegalArgumentException(
                        "Missing flow rate must have UNKNOWN quality."
                );
            }
            return;
        }

        if (!finite(flowRate)
                || flowRate < 0.0
                || quality == ParameterQuality.UNKNOWN) {
            throw new IllegalArgumentException(
                    "Invalid flow rate or quality."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}

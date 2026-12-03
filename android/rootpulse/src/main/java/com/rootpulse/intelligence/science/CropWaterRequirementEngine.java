
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.CropCatalog;
import com.rootpulse.intelligence.models.CropProfile;
import com.rootpulse.intelligence.models.SoilProfile;

/**
 * Integrated crop water requirement engine.
 *
 * Connects:
 * - CropProfile and CropCatalog
 * - FAO-56 crop evapotranspiration
 * - Soil hydraulic properties
 * - Root-zone water balance
 *
 * All water depths are expressed in millimeters.
 *
 * This engine does not estimate missing soil parameters,
 * invent crop coefficients, or claim local calibration.
 */
public final class CropWaterRequirementEngine {

    private CropWaterRequirementEngine() {
    }

    public static final class Assessment {

        private final String cropCode;
        private final String cropName;
        private final String cultivar;
        private final int cropAgeDays;

        private final CropEvapotranspiration.Result
                evapotranspiration;

        private final RootZoneWaterBalance.Result
                waterBalance;

        private Assessment(
                CropProfile crop,
                int cropAgeDays,
                CropEvapotranspiration.Result evapotranspiration,
                RootZoneWaterBalance.Result waterBalance
        ) {
            this.cropCode = crop.getCropCode();
            this.cropName = crop.getCropName();
            this.cultivar = crop.getCultivar();
            this.cropAgeDays = cropAgeDays;
            this.evapotranspiration = evapotranspiration;
            this.waterBalance = waterBalance;
        }

        public String getCropCode() {
            return cropCode;
        }

        public String getCropName() {
            return cropName;
        }

        public String getCultivar() {
            return cultivar;
        }

        public int getCropAgeDays() {
            return cropAgeDays;
        }

        public CropEvapotranspiration.Result
        getEvapotranspiration() {
            return evapotranspiration;
        }

        public RootZoneWaterBalance.Result getWaterBalance() {
            return waterBalance;
        }

        public double getKc() {
            return evapotranspiration.kc;
        }

        public double getEtcMmPerDay() {
            return evapotranspiration.etcMmPerDay;
        }

        public double getTotalAvailableWaterMm() {
            return waterBalance.totalAvailableWaterMm;
        }

        public double getReadilyAvailableWaterMm() {
            return waterBalance.readilyAvailableWaterMm;
        }

        public double getCurrentDepletionMm() {
            return waterBalance.newDepletionMm;
        }

        public boolean isIrrigationRequired() {
            return waterBalance.irrigationRequired;
        }

        public double getNetIrrigationToRefillMm() {
            return waterBalance.netIrrigationToRefillMm;
        }

        public double getExcessWaterMm() {
            return waterBalance.excessWaterMm;
        }
    }

    /**
     * Assesses water requirements using an explicitly supplied
     * crop profile and soil profile.
     *
     * effectiveRainfallMm must already represent rainfall
     * entering the modeled root zone.
     *
     * netIrrigationMm must be net water entering the root zone,
     * not gross water delivered by the irrigation system.
     */
    public static Assessment assess(
            CropProfile crop,
            SoilProfile soil,
            double et0MmPerDay,
            int dayAfterPlanting,
            double previousDepletionMm,
            double effectiveRainfallMm,
            double netIrrigationMm
    ) {
        validateProfiles(crop, soil);

        if (!finite(et0MmPerDay) || et0MmPerDay < 0.0) {
            throw new IllegalArgumentException(
                    "ET0 must be finite and non-negative."
            );
        }

        CropEvapotranspiration.CropCurve curve =
                CropProfileCurveAdapter.toCurve(crop);

        CropEvapotranspiration.Result etcResult =
                CropEvapotranspiration.calculate(
                        et0MmPerDay,
                        curve,
                        dayAfterPlanting
                );

        RootZoneWaterBalance.Input waterInput =
                new RootZoneWaterBalance.Input(
                        soil.getFieldCapacity(),
                        soil.getWiltingPoint(),
                        crop.getRootDepthMeters(),
                        crop.getDepletionFraction(),
                        previousDepletionMm,
                        etcResult.etcMmPerDay,
                        effectiveRainfallMm,
                        netIrrigationMm
                );

        RootZoneWaterBalance.Result waterResult =
                RootZoneWaterBalance.calculate(waterInput);

        return new Assessment(
                crop,
                dayAfterPlanting,
                etcResult,
                waterResult
        );
    }

    /**
     * Looks up the crop profile in the catalog and performs
     * the same integrated assessment.
     */
    public static Assessment assess(
            CropCatalog catalog,
            String cropCode,
            String cultivar,
            SoilProfile soil,
            double et0MmPerDay,
            int dayAfterPlanting,
            double previousDepletionMm,
            double effectiveRainfallMm,
            double netIrrigationMm
    ) {
        if (catalog == null) {
            throw new IllegalArgumentException(
                    "Crop catalog is required."
            );
        }

        CropProfile crop = catalog.get(cropCode, cultivar);

        if (crop == null) {
            throw new IllegalArgumentException(
                    "No registered crop profile found for code "
                            + cropCode
                            + " and cultivar "
                            + cultivar
            );
        }

        return assess(
                crop,
                soil,
                et0MmPerDay,
                dayAfterPlanting,
                previousDepletionMm,
                effectiveRainfallMm,
                netIrrigationMm
        );
    }

    private static void validateProfiles(
            CropProfile crop,
            SoilProfile soil
    ) {
        if (crop == null) {
            throw new IllegalArgumentException(
                    "Crop profile is required."
            );
        }

        if (soil == null) {
            throw new IllegalArgumentException(
                    "Soil profile is required."
            );
        }

        if (!soil.hasKnownWaterRetention()
                || soil.getFieldCapacity() == null
                || soil.getWiltingPoint() == null) {
            throw new IllegalArgumentException(
                    "Field capacity and wilting point must be available "
                            + "before calculating root-zone water balance."
            );
        }
    }

    private static boolean finite(double value) {
        return !Double.isNaN(value)
                && !Double.isInfinite(value);
    }
}

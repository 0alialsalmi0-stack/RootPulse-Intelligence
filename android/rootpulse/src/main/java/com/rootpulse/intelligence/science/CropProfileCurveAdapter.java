
package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.CropProfile;

/**
 * Converts the registered crop profile into the FAO-56
 * crop coefficient curve consumed by CropEvapotranspiration.
 *
 * No coefficients or growth durations are invented here.
 */
public final class CropProfileCurveAdapter {

    private CropProfileCurveAdapter() {
    }

    public static CropEvapotranspiration.CropCurve toCurve(
            CropProfile profile
    ) {
        if (profile == null) {
            throw new IllegalArgumentException(
                    "Crop profile is required."
            );
        }

        return new CropEvapotranspiration.CropCurve(
                profile.getKcInitial(),
                profile.getKcMid(),
                profile.getKcEnd(),
                profile.getInitialDays(),
                profile.getDevelopmentDays(),
                profile.getMidSeasonDays(),
                profile.getLateSeasonDays()
        );
    }
}

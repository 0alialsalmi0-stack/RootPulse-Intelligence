package com.rootpulse.intelligence.data.local;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import java.util.Locale;

/**
 * Maps user-entered farm soil data into the scientific SoilProfile model.
 * User-entered FC/WP remain USER_ENTERED_UNVERIFIED until independently
 * verified; this mapper never upgrades their evidence quality.
 */
public final class FarmSoilProfileMapper {

    private FarmSoilProfileMapper() {
    }

    public static SoilProfile toSoilProfile(FarmProfile farm) {
        if (farm == null) {
            throw new IllegalArgumentException("Farm profile is required.");
        }

        boolean hasWaterRetention =
                farm.getFieldCapacity() != null
                        && farm.getWiltingPoint() != null;

        SoilProfile.ParameterQuality waterQuality = hasWaterRetention
                ? SoilProfile.ParameterQuality.USER_ENTERED_UNVERIFIED
                : SoilProfile.ParameterQuality.UNKNOWN;

        String source = hasWaterRetention
                ? farm.getSoilParameterSource()
                : "";

        String notes = "Farm profile soil text: "
                + (farm.getSoilType().isEmpty()
                ? "not supplied"
                : farm.getSoilType());

        return new SoilProfile(
                farm.getFarmId(),
                mapSoilType(farm.getSoilType()),
                farm.getFieldCapacity(),
                farm.getWiltingPoint(),
                null,
                null,
                waterQuality,
                waterQuality,
                SoilProfile.ParameterQuality.UNKNOWN,
                SoilProfile.ParameterQuality.UNKNOWN,
                source,
                notes
        );
    }

    private static SoilProfile.SoilType mapSoilType(String value) {
        if (value == null || value.trim().isEmpty()) {
            return SoilProfile.SoilType.UNKNOWN;
        }

        String normalized = value.trim()
                .toUpperCase(Locale.ROOT)
                .replace('-', ' ')
                .replace('_', ' ')
                .replaceAll("\\s+", " ");

        switch (normalized) {
            case "SAND":
            case "SANDY":
            case "رمل":
            case "رملية":
                return SoilProfile.SoilType.SAND;

            case "LOAMY SAND":
            case "رمل طميي":
                return SoilProfile.SoilType.LOAMY_SAND;

            case "SANDY LOAM":
            case "طمي رملي":
            case "تربة طميية رملية":
                return SoilProfile.SoilType.SANDY_LOAM;

            case "LOAM":
            case "طمي":
            case "تربة طميية":
                return SoilProfile.SoilType.LOAM;

            case "SILT LOAM":
            case "طمي غريني":
                return SoilProfile.SoilType.SILT_LOAM;

            case "SILT":
            case "غريني":
                return SoilProfile.SoilType.SILT;

            case "SILTY CLAY LOAM":
                return SoilProfile.SoilType.SILTY_CLAY_LOAM;

            case "CLAY LOAM":
            case "طمي طيني":
                return SoilProfile.SoilType.CLAY_LOAM;

            case "SANDY CLAY":
                return SoilProfile.SoilType.SANDY_CLAY;

            case "SILTY CLAY":
                return SoilProfile.SoilType.SILTY_CLAY;

            case "CLAY":
            case "طين":
            case "طينية":
                return SoilProfile.SoilType.CLAY;

            default:
                return SoilProfile.SoilType.OTHER;
        }
    }
}

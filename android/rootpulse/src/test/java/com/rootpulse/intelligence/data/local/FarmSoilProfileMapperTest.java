package com.rootpulse.intelligence.data.local;

import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.SoilProfile;

import org.junit.Test;

import static org.junit.Assert.*;

public class FarmSoilProfileMapperTest {

    @Test
    public void mapsSandyLoamAndPreservesUnverifiedQuality() {
        FarmProfile farm = FarmProfile.create(
                "Farm",
                null,
                null,
                1.0,
                "MAIZE",
                "",
                "",
                "Sandy loam",
                0.30,
                0.15,
                "User-entered; laboratory source not independently verified",
                "",
                null,
                null,
                FarmProfile.LOCATION_UNKNOWN
        );

        SoilProfile soil = FarmSoilProfileMapper.toSoilProfile(farm);

        assertEquals(SoilProfile.SoilType.SANDY_LOAM, soil.getSoilType());
        assertEquals(0.30, soil.getFieldCapacity(), 0.000001);
        assertEquals(0.15, soil.getWiltingPoint(), 0.000001);
        assertEquals(
                SoilProfile.ParameterQuality.USER_ENTERED_UNVERIFIED,
                soil.getFieldCapacityQuality()
        );
        assertEquals(
                SoilProfile.ParameterQuality.USER_ENTERED_UNVERIFIED,
                soil.getWiltingPointQuality()
        );
        assertFalse(
                soil.getFieldCapacityQuality()
                        == SoilProfile.ParameterQuality.FIELD_MEASURED
        );
        assertTrue(soil.hasKnownWaterRetention());
    }

    @Test
    public void keepsMissingSoilWaterValuesUnknown() {
        FarmProfile farm = FarmProfile.create(
                "Farm",
                null,
                null,
                1.0,
                "MAIZE",
                "",
                "",
                "",
                null,
                null,
                "",
                "",
                null,
                null,
                FarmProfile.LOCATION_UNKNOWN
        );

        SoilProfile soil = FarmSoilProfileMapper.toSoilProfile(farm);

        assertEquals(SoilProfile.SoilType.UNKNOWN, soil.getSoilType());
        assertNull(soil.getFieldCapacity());
        assertNull(soil.getWiltingPoint());
        assertEquals(
                SoilProfile.ParameterQuality.UNKNOWN,
                soil.getFieldCapacityQuality()
        );
        assertFalse(soil.hasKnownWaterRetention());
    }

    @Test
    public void mapsArabicSoilNames() {
        FarmProfile farm = FarmProfile.create(
                "Farm",
                null,
                null,
                1.0,
                "MAIZE",
                "",
                "",
                "طمي رملي",
                null,
                null,
                "",
                "",
                null,
                null,
                FarmProfile.LOCATION_UNKNOWN
        );

        assertEquals(
                SoilProfile.SoilType.SANDY_LOAM,
                FarmSoilProfileMapper.toSoilProfile(farm).getSoilType()
        );
    }
}

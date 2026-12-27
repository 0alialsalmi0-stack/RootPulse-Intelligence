package com.rootpulse.intelligence.geo;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

import static org.junit.Assert.*;

public final class OfflineMapPackPolicyTest {
    @Test
    public void refusesToInventMapAreaWhenNeitherBoundaryNorFarmCenterExists() {
        assertNull(OfflineMapPackPolicy.aroundFarmOrPlot(
                Collections.<GeoPoint>emptyList(), null));
    }

    @Test
    public void usesFarmCenterOnlyForSmallContextAreaWhenBoundaryIsUnavailable() {
        OfflineMapPackPolicy.Bounds bounds =
                OfflineMapPackPolicy.aroundFarmOrPlot(
                        Collections.<GeoPoint>emptyList(),
                        new GeoPoint(15.5, 48.0));

        assertNotNull(bounds);
        assertTrue(bounds.north > 15.5 && bounds.south < 15.5);
        assertTrue(bounds.east > 48.0 && bounds.west < 48.0);
        assertTrue(OfflineMapPackPolicy.estimateTileCount(
                bounds, OfflineMapPackPolicy.MIN_ZOOM,
                OfflineMapPackPolicy.MAX_ZOOM) < OfflineMapPackPolicy.MAX_ESTIMATED_TILES);
    }

    @Test
    public void prefersPlotBoundsAndAddsOnlyAConfirmableLocalBuffer() {
        OfflineMapPackPolicy.Bounds bounds =
                OfflineMapPackPolicy.aroundFarmOrPlot(Arrays.asList(
                        new GeoPoint(15.5000, 48.0000),
                        new GeoPoint(15.5000, 48.0010),
                        new GeoPoint(15.5010, 48.0010),
                        new GeoPoint(15.5010, 48.0000)),
                        new GeoPoint(16.0, 49.0));

        assertEquals(15.4980, bounds.south, 1e-9);
        assertEquals(15.5030, bounds.north, 1e-9);
        assertTrue(bounds.west < 48.0);
        assertTrue(bounds.east > 48.0010);
        assertTrue(bounds.north < 15.6);
    }

    @Test
    public void rejectsLargeOfflinePackBeforeNetworkUse() {
        OfflineMapPackPolicy.Bounds bounds =
                new OfflineMapPackPolicy.Bounds(10.0, 40.0, 20.0, 50.0);
        assertTrue(OfflineMapPackPolicy.estimateTileCount(
                bounds, OfflineMapPackPolicy.MIN_ZOOM,
                OfflineMapPackPolicy.MAX_ZOOM)
                > OfflineMapPackPolicy.MAX_ESTIMATED_TILES);
    }

    @Test
    public void rejectsInvalidZoomRangesAndBounds() {
        OfflineMapPackPolicy.Bounds small =
                new OfflineMapPackPolicy.Bounds(15.0, 48.0, 15.01, 48.01);
        assertThrows(IllegalArgumentException.class,
                () -> OfflineMapPackPolicy.estimateTileCount(small, 17, 12));
        assertThrows(IllegalArgumentException.class,
                () -> new OfflineMapPackPolicy.Bounds(15.0, 48.0, 15.0, 48.01));
    }

    @Test
    public void rejectsInvalidBoundaryCoordinatesInsteadOfGuessing() {
        assertThrows(IllegalArgumentException.class,
                () -> OfflineMapPackPolicy.aroundFarmOrPlot(Arrays.asList(
                        new GeoPoint(15.0, 48.0),
                        new GeoPoint(15.0, 48.01),
                        new GeoPoint(Double.NaN, 48.0)), null));
    }
}

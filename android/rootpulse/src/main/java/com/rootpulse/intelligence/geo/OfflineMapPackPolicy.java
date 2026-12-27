package com.rootpulse.intelligence.geo;

import java.util.List;

/**
 * Conservative, user-triggered offline map bounds and tile-count guard.
 *
 * Each pack is deliberately limited to a small farm/plot vicinity. The caller
 * must still enforce the provider's byte-size and attribution requirements.
 */
public final class OfflineMapPackPolicy {
    public static final int MIN_ZOOM = 12;
    public static final int MAX_ZOOM = 17;
    public static final long MAX_ESTIMATED_TILES = 2400L;

    private static final double PLOT_PADDING_DEGREES = 0.0020;
    private static final double FARM_CENTER_PADDING_DEGREES = 0.0045;
    private static final double MAX_MERCATOR_LATITUDE = 85.05112878;

    private OfflineMapPackPolicy() { }

    public static Bounds aroundFarmOrPlot(List<GeoPoint> vertices, GeoPoint farmCenter) {
        double west = Double.POSITIVE_INFINITY;
        double south = Double.POSITIVE_INFINITY;
        double east = Double.NEGATIVE_INFINITY;
        double north = Double.NEGATIVE_INFINITY;
        boolean hasBoundary = vertices != null && vertices.size() >= 3;

        if (hasBoundary) {
            for (GeoPoint point : vertices) {
                if (point == null || !validCoordinate(point.getLatitude(), point.getLongitude())) {
                    throw new IllegalArgumentException("Boundary contains an invalid coordinate.");
                }
                west = Math.min(west, point.getLongitude());
                east = Math.max(east, point.getLongitude());
                south = Math.min(south, point.getLatitude());
                north = Math.max(north, point.getLatitude());
            }
        } else if (farmCenter != null
                && validCoordinate(farmCenter.getLatitude(), farmCenter.getLongitude())) {
            west = east = farmCenter.getLongitude();
            south = north = farmCenter.getLatitude();
        } else {
            return null;
        }

        double centerLatitude = (south + north) / 2.0;
        double padding = hasBoundary
                ? PLOT_PADDING_DEGREES : FARM_CENTER_PADDING_DEGREES;
        double longitudePadding = padding / Math.max(0.2,
                Math.cos(Math.toRadians(centerLatitude)));

        Bounds result = new Bounds(
                Math.max(-MAX_MERCATOR_LATITUDE, south - padding),
                Math.max(-180.0, west - longitudePadding),
                Math.min(MAX_MERCATOR_LATITUDE, north + padding),
                Math.min(180.0, east + longitudePadding));
        if (result.south >= result.north || result.west >= result.east) {
            throw new IllegalArgumentException("Offline map bounds are empty or invalid.");
        }
        return result;
    }

    public static long estimateTileCount(Bounds bounds, int minZoom, int maxZoom) {
        if (bounds == null) throw new IllegalArgumentException("Bounds are required.");
        if (minZoom < 0 || maxZoom < minZoom || maxZoom > 22) {
            throw new IllegalArgumentException("Offline map zoom range is invalid.");
        }
        long total = 0L;
        for (int zoom = minZoom; zoom <= maxZoom; zoom++) {
            long n = 1L << zoom;
            long westTile = longitudeToTileX(bounds.west, n);
            long eastTile = longitudeToTileX(bounds.east, n);
            long northTile = latitudeToTileY(bounds.north, n);
            long southTile = latitudeToTileY(bounds.south, n);
            long width = Math.max(1L, eastTile - westTile + 1L);
            long height = Math.max(1L, southTile - northTile + 1L);
            long count = width * height;
            if (count > MAX_ESTIMATED_TILES || total > MAX_ESTIMATED_TILES - count) {
                return MAX_ESTIMATED_TILES + 1L;
            }
            total += count;
        }
        return total;
    }

    private static long longitudeToTileX(double longitude, long tileCount) {
        double value = (longitude + 180.0) / 360.0 * tileCount;
        return Math.max(0L, Math.min(tileCount - 1L, (long) Math.floor(value)));
    }

    private static long latitudeToTileY(double latitude, long tileCount) {
        double clamped = Math.max(-MAX_MERCATOR_LATITUDE,
                Math.min(MAX_MERCATOR_LATITUDE, latitude));
        double radians = Math.toRadians(clamped);
        double mercator = Math.log(Math.tan(radians) + 1.0 / Math.cos(radians));
        double value = (1.0 - mercator / Math.PI) / 2.0 * tileCount;
        return Math.max(0L, Math.min(tileCount - 1L, (long) Math.floor(value)));
    }

    private static boolean validCoordinate(double latitude, double longitude) {
        return Double.isFinite(latitude) && Double.isFinite(longitude)
                && latitude >= -90.0 && latitude <= 90.0
                && longitude >= -180.0 && longitude <= 180.0;
    }

    public static final class Bounds {
        public final double south;
        public final double west;
        public final double north;
        public final double east;

        public Bounds(double south, double west, double north, double east) {
            if (!Double.isFinite(south) || !Double.isFinite(west)
                    || !Double.isFinite(north) || !Double.isFinite(east)
                    || south < -90.0 || north > 90.0
                    || west < -180.0 || east > 180.0
                    || south >= north || west >= east) {
                throw new IllegalArgumentException("WGS84 bounds must be finite and non-empty.");
            }
            this.south = south;
            this.west = west;
            this.north = north;
            this.east = east;
        }
    }
}

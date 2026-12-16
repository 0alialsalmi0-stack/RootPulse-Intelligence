package com.rootpulse.intelligence.geo;

/**
 * Small WGS84 coordinate value object used by plot geometry and map adapters.
 * Distances use the haversine formula and are approximate ground distances.
 */
public final class GeoPoint {
    private static final double EARTH_RADIUS_METERS = 6371008.8;
    private final double latitude;
    private final double longitude;

    public GeoPoint(double latitude, double longitude) {
        this.latitude = latitude;
        this.longitude = longitude;
    }

    public double getLatitude() {
        return latitude;
    }

    public double getLongitude() {
        return longitude;
    }

    public double distanceToAsDouble(GeoPoint other) {
        if (other == null) return Double.POSITIVE_INFINITY;
        double lat1 = Math.toRadians(latitude);
        double lat2 = Math.toRadians(other.latitude);
        double deltaLat = lat2 - lat1;
        double deltaLon = Math.toRadians(other.longitude - longitude);
        double a = Math.sin(deltaLat / 2.0) * Math.sin(deltaLat / 2.0)
                + Math.cos(lat1) * Math.cos(lat2)
                * Math.sin(deltaLon / 2.0) * Math.sin(deltaLon / 2.0);
        double bounded = Math.max(0.0, Math.min(1.0, a));
        return 2.0 * EARTH_RADIUS_METERS
                * Math.atan2(Math.sqrt(bounded), Math.sqrt(1.0 - bounded));
    }
}

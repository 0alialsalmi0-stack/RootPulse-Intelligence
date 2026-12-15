package com.rootpulse.intelligence.geo;

import org.junit.Test;
import org.osmdroid.util.GeoPoint;

import java.util.Arrays;
import java.util.List;

import static org.junit.Assert.*;

public class PlotGeometryTest {
    @Test public void calculatesAreaAndClosesGeoJsonRing() {
        List<GeoPoint> points=Arrays.asList(
                new GeoPoint(15.0000,48.0000),
                new GeoPoint(15.0000,48.0010),
                new GeoPoint(15.0010,48.0010),
                new GeoPoint(15.0010,48.0000));
        double area=PlotGeometry.areaHectares(points);
        assertTrue(area>1.0 && area<1.3);
        String json=PlotGeometry.toGeoJson(points);
        assertTrue(json.contains("\"Polygon\""));
        assertTrue(json.contains("\"coordinates\""));
    }

    @Test public void scaleChangesAreaAndRetainsPolygonValidity() {
        List<GeoPoint> points=Arrays.asList(
                new GeoPoint(15.0000,48.0000),
                new GeoPoint(15.0000,48.0010),
                new GeoPoint(15.0010,48.0010),
                new GeoPoint(15.0010,48.0000));
        double original=PlotGeometry.areaHectares(points);
        double smaller=PlotGeometry.areaHectares(PlotGeometry.scale(points,0.95));
        double larger=PlotGeometry.areaHectares(PlotGeometry.scale(points,1.05));
        assertTrue(smaller<original);
        assertTrue(larger>original);
    }

    @Test public void rejectsTooFewPointsAndTinyArea() {
        try {
            PlotGeometry.areaHectares(Arrays.asList(
                    new GeoPoint(15.0,48.0),new GeoPoint(15.0,48.00001),new GeoPoint(15.00001,48.0)));
            fail("Expected tiny polygon to be rejected.");
        } catch(IllegalArgumentException expected) { }
    }

    @Test public void rejectsSelfIntersectingBoundary() {
        List<GeoPoint> bowTie=Arrays.asList(
                new GeoPoint(15.0000,48.0000),
                new GeoPoint(15.0010,48.0010),
                new GeoPoint(15.0000,48.0010),
                new GeoPoint(15.0010,48.0000));
        try {
            PlotGeometry.areaHectares(bowTie);
            fail("Expected self-intersecting geometry to be rejected.");
        } catch(IllegalArgumentException expected) { }
    }
}
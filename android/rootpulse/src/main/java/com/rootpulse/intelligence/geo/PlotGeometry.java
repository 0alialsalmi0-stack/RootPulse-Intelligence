package com.rootpulse.intelligence.geo;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/** Geometry helpers for farmer-confirmed WGS84 plot boundaries. */
public final class PlotGeometry {
    private static final double EARTH_RADIUS_M = 6371008.8;
    private PlotGeometry() {}

    public static List<GeoPoint> normalize(List<GeoPoint> input) {
        if (input == null) throw new IllegalArgumentException("حدود القطعة غير موجودة.");
        List<GeoPoint> points = new ArrayList<>();
        for (GeoPoint point : input) {
            if (point == null || !finite(point.getLatitude()) || !finite(point.getLongitude())
                    || point.getLatitude() < -90 || point.getLatitude() > 90
                    || point.getLongitude() < -180 || point.getLongitude() > 180) {
                throw new IllegalArgumentException("توجد نقطة حدود غير صالحة.");
            }
            if (points.isEmpty() || points.get(points.size()-1).distanceToAsDouble(point) >= 1.0) {
                points.add(new GeoPoint(point.getLatitude(), point.getLongitude()));
            }
        }
        if (points.size() > 1 && points.get(0).distanceToAsDouble(points.get(points.size()-1)) < 1.0) {
            points.remove(points.size()-1);
        }
        if (points.size() < 3) throw new IllegalArgumentException("حدد ثلاث نقاط حدود على الأقل.");
        if (points.size() > 5000) throw new IllegalArgumentException("عدد نقاط الحدود كبير جداً.");
        return points;
    }

    public static double areaHectares(List<GeoPoint> raw) {
        List<GeoPoint> p = normalize(raw);
        double sum = 0;
        for (int i=0;i<p.size();i++) {
            GeoPoint a=p.get(i), b=p.get((i+1)%p.size());
            double lon1=Math.toRadians(a.getLongitude()), lon2=Math.toRadians(b.getLongitude());
            double lat1=Math.toRadians(a.getLatitude()), lat2=Math.toRadians(b.getLatitude());
            sum += (lon2-lon1)*(2+Math.sin(lat1)+Math.sin(lat2));
        }
        double area=Math.abs(sum)*EARTH_RADIUS_M*EARTH_RADIUS_M/2.0;
        if (!finite(area) || area < 25.0 || area > 1.0e9) {
            throw new IllegalArgumentException("مساحة القطعة غير منطقية أو أصغر من 25 متراً مربعاً.");
        }
        validateNoSelfIntersection(p);
        return area/10000.0;
    }

    private static void validateNoSelfIntersection(List<GeoPoint> p) {
        double lat0=0; for(GeoPoint q:p) lat0+=q.getLatitude(); lat0/=p.size();
        double cos=Math.cos(Math.toRadians(lat0));
        double[][] xy=new double[p.size()][2];
        for(int i=0;i<p.size();i++){
            xy[i][0]=Math.toRadians(p.get(i).getLongitude())*EARTH_RADIUS_M*cos;
            xy[i][1]=Math.toRadians(p.get(i).getLatitude())*EARTH_RADIUS_M;
        }
        int n=p.size();
        for(int i=0;i<n;i++){
            int i2=(i+1)%n;
            for(int j=i+1;j<n;j++){
                int j2=(j+1)%n;
                if(i==j || i2==j || j2==i) continue;
                if(intersects(xy[i],xy[i2],xy[j],xy[j2]))
                    throw new IllegalArgumentException("الحدود تتقاطع مع نفسها. راجع ترتيب النقاط.");
            }
        }
    }

    private static boolean intersects(double[] a,double[] b,double[] c,double[] d){
        double o1=orient(a,b,c),o2=orient(a,b,d),o3=orient(c,d,a),o4=orient(c,d,b);
        return ((o1>0&&o2<0)||(o1<0&&o2>0)) && ((o3>0&&o4<0)||(o3<0&&o4>0));
    }
    private static double orient(double[] a,double[] b,double[] c){
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
    }

    public static String toGeoJson(List<GeoPoint> raw) {
        List<GeoPoint> p=normalize(raw);
        areaHectares(p);
        JsonArray ring=new JsonArray();
        for(GeoPoint point:p){
            JsonArray xy=new JsonArray();
            xy.add(point.getLongitude()); xy.add(point.getLatitude()); ring.add(xy);
        }
        JsonArray first=new JsonArray();
        first.add(p.get(0).getLongitude()); first.add(p.get(0).getLatitude()); ring.add(first);
        JsonArray rings=new JsonArray(); rings.add(ring);
        JsonObject root=new JsonObject(); root.addProperty("type","Polygon"); root.add("coordinates",rings);
        return root.toString();
    }

    /**
     * Serializes a polygon together with source/time/GPS-accuracy metadata for
     * each normalized exterior-ring vertex. The provenance is a GeoJSON
     * foreign member, so standard geometry consumers may ignore it while
     * RootPulse preserves it end-to-end.
     */
    public static String toGeoJsonWithProvenance(
            List<GeoPoint> raw,
            JsonArray alignedVertexProvenance) {
        List<GeoPoint> points = normalize(raw);
        areaHectares(points);
        if (alignedVertexProvenance == null
                || alignedVertexProvenance.size() != points.size()) {
            throw new IllegalArgumentException(
                    "Every saved boundary vertex must have one provenance record.");
        }
        JsonObject provenance = new JsonObject();
        provenance.addProperty("schema_version", 1);
        provenance.add("vertices", alignedVertexProvenance.deepCopy());

        JsonObject geometry = JsonParser.parseString(toGeoJson(points)).getAsJsonObject();
        geometry.add("rootpulse_provenance", provenance);
        return geometry.toString();
    }

    /**
     * Builds a square starting sketch around a farmer-confirmed point.
     * The sketch uses the farm's entered area only; it is not a remotely
     * detected parcel outline and must be reviewed before saving.
     */
    public static List<GeoPoint> approximateRectangle(GeoPoint center, double areaHectares) {
        if (center == null || !finite(center.getLatitude()) || !finite(center.getLongitude())
                || center.getLatitude() < -90.0 || center.getLatitude() > 90.0
                || center.getLongitude() < -180.0 || center.getLongitude() > 180.0) {
            throw new IllegalArgumentException("موقع مركز المزرعة غير صالح.");
        }
        if (!finite(areaHectares) || areaHectares < 0.0025 || areaHectares > 100000.0) {
            throw new IllegalArgumentException("المساحة المسجلة لا تسمح بإنشاء اقتراح حدود أولي.");
        }

        double halfSideMeters = Math.sqrt(areaHectares * 10000.0) / 2.0;
        double latitudeRadians = Math.toRadians(center.getLatitude());
        double latitudeOffset = Math.toDegrees(halfSideMeters / EARTH_RADIUS_M);
        double longitudeScale = Math.cos(latitudeRadians);
        if (Math.abs(longitudeScale) < 0.01) {
            throw new IllegalArgumentException("لا يمكن إنشاء هذا الاقتراح قرب القطبين.");
        }
        double longitudeOffset = Math.toDegrees(
                halfSideMeters / (EARTH_RADIUS_M * longitudeScale));

        List<GeoPoint> result = new ArrayList<>();
        result.add(new GeoPoint(center.getLatitude() - latitudeOffset,
                center.getLongitude() - longitudeOffset));
        result.add(new GeoPoint(center.getLatitude() - latitudeOffset,
                center.getLongitude() + longitudeOffset));
        result.add(new GeoPoint(center.getLatitude() + latitudeOffset,
                center.getLongitude() + longitudeOffset));
        result.add(new GeoPoint(center.getLatitude() + latitudeOffset,
                center.getLongitude() - longitudeOffset));
        areaHectares(result);
        return result;
    }

    /**
     * Returns an area-weighted polygon centroid in WGS84.
     * This is a representative farm-weather coordinate, not a survey control point.
     */
    public static GeoPoint centroid(List<GeoPoint> raw) {
        List<GeoPoint> points = normalize(raw);
        areaHectares(points);

        double latitudeOrigin = 0.0;
        double longitudeOrigin = 0.0;
        for (GeoPoint point : points) {
            latitudeOrigin += point.getLatitude();
            longitudeOrigin += point.getLongitude();
        }
        latitudeOrigin /= points.size();
        longitudeOrigin /= points.size();

        double cosLatitude = Math.cos(Math.toRadians(latitudeOrigin));
        if (Math.abs(cosLatitude) < 0.01) {
            throw new IllegalArgumentException("لا يمكن حساب مركز هذه القطعة قرب القطبين.");
        }

        double[] x = new double[points.size()];
        double[] y = new double[points.size()];
        for (int i = 0; i < points.size(); i++) {
            GeoPoint point = points.get(i);
            x[i] = Math.toRadians(point.getLongitude() - longitudeOrigin)
                    * EARTH_RADIUS_M * cosLatitude;
            y[i] = Math.toRadians(point.getLatitude() - latitudeOrigin)
                    * EARTH_RADIUS_M;
        }

        double crossSum = 0.0;
        double centroidXSum = 0.0;
        double centroidYSum = 0.0;
        for (int i = 0; i < points.size(); i++) {
            int next = (i + 1) % points.size();
            double cross = x[i] * y[next] - x[next] * y[i];
            crossSum += cross;
            centroidXSum += (x[i] + x[next]) * cross;
            centroidYSum += (y[i] + y[next]) * cross;
        }

        if (Math.abs(crossSum) < 1.0e-6) {
            return new GeoPoint(latitudeOrigin, longitudeOrigin);
        }

        double centroidX = centroidXSum / (3.0 * crossSum);
        double centroidY = centroidYSum / (3.0 * crossSum);
        double latitude = latitudeOrigin
                + Math.toDegrees(centroidY / EARTH_RADIUS_M);
        double longitude = longitudeOrigin
                + Math.toDegrees(centroidX / (EARTH_RADIUS_M * cosLatitude));
        return new GeoPoint(latitude, longitude);
    }

    /** Scale a polygon around its centroid in local metric coordinates. */
    public static List<GeoPoint> scale(List<GeoPoint> raw, double factor) {
        if (!finite(factor) || factor < 0.5 || factor > 1.5)
            throw new IllegalArgumentException("معامل تعديل الحدود غير صالح.");
        List<GeoPoint> p = normalize(raw);
        double lat0 = 0.0;
        double lon0 = 0.0;
        for (GeoPoint point : p) {
            lat0 += point.getLatitude();
            lon0 += point.getLongitude();
        }
        lat0 /= p.size();
        lon0 /= p.size();
        double cosLat = Math.cos(Math.toRadians(lat0));
        if (Math.abs(cosLat) < 0.01) {
            throw new IllegalArgumentException("لا يمكن تعديل حدود هذه القطعة قرب القطبين.");
        }

        List<GeoPoint> result = new ArrayList<>();
        for (GeoPoint point : p) {
            double xMeters = Math.toRadians(point.getLongitude() - lon0)
                    * EARTH_RADIUS_M * cosLat;
            double yMeters = Math.toRadians(point.getLatitude() - lat0)
                    * EARTH_RADIUS_M;
            double scaledLongitude = lon0 + Math.toDegrees(
                    (xMeters * factor) / (EARTH_RADIUS_M * cosLat));
            double scaledLatitude = lat0 + Math.toDegrees(
                    (yMeters * factor) / EARTH_RADIUS_M);
            result.add(new GeoPoint(scaledLatitude, scaledLongitude));
        }
        areaHectares(result);
        return result;
    }

    public static List<GeoPoint> copy(List<GeoPoint> points) {
        if(points==null) return Collections.emptyList();
        List<GeoPoint> result=new ArrayList<>();
        for(GeoPoint p:points) result.add(new GeoPoint(p.getLatitude(),p.getLongitude()));
        return result;
    }
    private static boolean finite(double x){return !Double.isNaN(x)&&!Double.isInfinite(x);}
}
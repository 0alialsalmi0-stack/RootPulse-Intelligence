package com.rootpulse.intelligence.geo;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.osmdroid.util.GeoPoint;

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

    public static List<GeoPoint> scale(List<GeoPoint> raw, double factor) {
        if (!finite(factor) || factor < 0.5 || factor > 1.5)
            throw new IllegalArgumentException("معامل تعديل الحدود غير صالح.");
        List<GeoPoint> p=normalize(raw);
        double lat0=0, lon0=0;
        for(GeoPoint q:p){lat0+=q.getLatitude();lon0+=q.getLongitude();}
        lat0/=p.size(); lon0/=p.size();
        double cos=Math.max(0.01,Math.cos(Math.toRadians(lat0)));
        List<GeoPoint> result=new ArrayList<>();
        for(GeoPoint q:p){
            result.add(new GeoPoint(lat0+(q.getLatitude()-lat0)*factor,
                    lon0+(q.getLongitude()-lon0)*factor));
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
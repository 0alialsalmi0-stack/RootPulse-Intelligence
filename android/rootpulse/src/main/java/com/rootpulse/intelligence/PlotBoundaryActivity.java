package com.rootpulse.intelligence;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.pm.PackageManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Bundle;
import android.os.Build;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.google.gson.JsonParser;
import com.rootpulse.intelligence.data.local.FarmRepository;
import com.rootpulse.intelligence.data.local.PlotRepository;
import com.rootpulse.intelligence.geo.PlotGeometry;
import com.rootpulse.intelligence.models.FarmProfile;
import com.rootpulse.intelligence.models.PlotProfile;

import org.osmdroid.config.Configuration;
import org.osmdroid.tileprovider.tilesource.TileSourceFactory;
import org.osmdroid.util.GeoPoint;
import org.osmdroid.views.MapView;
import org.osmdroid.views.overlay.MapEventsOverlay;
import org.osmdroid.views.overlay.Marker;
import org.osmdroid.views.overlay.Overlay;
import org.osmdroid.views.overlay.Polygon;
import org.osmdroid.events.MapEventsReceiver;

import java.util.ArrayList;
import java.util.List;

/**
 * Farmer-controlled WGS84 plot-boundary capture.
 * Supports manual map vertices, GPS perimeter walking, vertex dragging,
 * undo, clear, and conservative scale adjustments. Geometry is saved offline.
 */
public final class PlotBoundaryActivity extends Activity {
    public static final String EXTRA_FARM_ID = "com.rootpulse.intelligence.EXTRA_PLOT_FARM_ID";
    private static final int REQUEST_FINE_LOCATION = 862;
    private static final double MIN_TRACK_ACCURACY_M = 20.0;
    private static final double MIN_TRACK_SPACING_M = 2.5;

    private FarmRepository farms;
    private PlotRepository plots;
    private FarmProfile farm;
    private MapView map;
    private EditText nameInput;
    private TextView status;
    private TextView areaText;
    private Button walkButton;
    private final List<GeoPoint> vertices = new ArrayList<>();
    private final List<Marker> markers = new ArrayList<>();
    private Polygon boundary;
    private MapEventsOverlay mapEventsOverlay;
    private boolean walking;
    private PlotProfile editing;
    private LocationManager locationManager;
    private LocationListener locationListener;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        String farmId=getIntent().getStringExtra(EXTRA_FARM_ID);
        if(farmId==null||farmId.trim().isEmpty()){finish();return;}
        farms=new FarmRepository(this); plots=new PlotRepository(this);
        farm=farms.getById(farmId);
        if(farm==null){Toast.makeText(this,"المزرعة غير موجودة.",Toast.LENGTH_LONG).show();finish();return;}
        Configuration.getInstance().setUserAgentValue(getPackageName()+"/"+BuildConfig.VERSION_NAME);
        Configuration.getInstance().load(this, getPreferences(Context.MODE_PRIVATE));
        setContentView(buildUi());
        if(state!=null) restoreVertices(state);
        else if(farm.getLatitude()!=null&&farm.getLongitude()!=null)
            map.getController().setCenter(new GeoPoint(farm.getLatitude(),farm.getLongitude()));
        else map.getController().setCenter(new GeoPoint(15.3694,47.9878));
        map.getController().setZoom(17.0);
        refreshBoundary();
    }

    private View buildUi(){
        LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(12),dp(8),dp(12),dp(8));root.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        TextView title=new TextView(this);title.setText("تحديد حدود القطعة الزراعية — "+farm.getName());
        title.setTextSize(18);title.setGravity(Gravity.CENTER_VERTICAL);root.addView(title);
        TextView help=new TextView(this);help.setText("انقر على الخريطة لإضافة نقاط الحدود، أو ابدأ المشي حول القطعة لتسجيل المسار تلقائياً. اسحب أي نقطة لتعديلها ثم راجع المساحة قبل الحفظ.");
        help.setTextSize(13);root.addView(help);
        nameInput=new EditText(this);nameInput.setSingleLine(true);nameInput.setHint("اسم القطعة (مثلاً: الحقل الشمالي)");
        root.addView(nameInput);
        map=new MapView(this);map.setTileSource(TileSourceFactory.MAPNIK);map.setMultiTouchControls(true);
        map.setTilesScaledToDpi(true);
        map.setBuiltInZoomControls(true);
        map.setLayoutParams(new LinearLayout.LayoutParams(-1,0,1f));root.addView(map);
        mapEventsOverlay = new MapEventsOverlay(new MapEventsReceiver(){
            @Override public boolean singleTapConfirmedHelper(GeoPoint point){
                if(walking)return false;
                for(GeoPoint vertex:vertices){
                    if(vertex.distanceToAsDouble(point)<8.0)return false;
                }
                vertices.add(new GeoPoint(point.getLatitude(),point.getLongitude()));
                refreshBoundary();return true;
            }
            @Override public boolean longPressHelper(GeoPoint point){return false;}
        });
        map.getOverlays().add(mapEventsOverlay);
        TextView attribution=new TextView(this);
        attribution.setText("© OpenStreetMap contributors");
        attribution.setTextSize(10);
        attribution.setGravity(Gravity.END);
        root.addView(attribution);
        areaText=new TextView(this);areaText.setText("المساحة: لم تُحدد بعد");areaText.setTextSize(14);root.addView(areaText);
        status=new TextView(this);status.setText("اختر طريقة تحديد الحدود.");status.setTextSize(12);root.addView(status);
        LinearLayout row1=row(); 
        Button manual=button("تحديد يدوي");manual.setOnClickListener(v->{stopWalking();status.setText("انقر على الخريطة لإضافة نقاط الحدود.");});
        walkButton=button("ابدأ المشي حول الحدود");walkButton.setOnClickListener(v->{if(walking)stopWalking();else requestWalkPermission();});
        row1.addView(manual,new LinearLayout.LayoutParams(0,-2,1));row1.addView(walkButton,new LinearLayout.LayoutParams(0,-2,1));root.addView(row1);
        LinearLayout row2=row();
        Button undo=button("تراجع عن آخر نقطة");undo.setOnClickListener(v->{if(!vertices.isEmpty())vertices.remove(vertices.size()-1);refreshBoundary();});
        Button clear=button("مسح الحدود");clear.setOnClickListener(v->{stopWalking();vertices.clear();refreshBoundary();});
        row2.addView(undo,new LinearLayout.LayoutParams(0,-2,1));row2.addView(clear,new LinearLayout.LayoutParams(0,-2,1));root.addView(row2);
        LinearLayout row3=row();
        Button shrink=button("تصغير 5٪");shrink.setOnClickListener(v->scaleBoundary(0.95));
        Button enlarge=button("تكبير 5٪");enlarge.setOnClickListener(v->scaleBoundary(1.05));
        Button existing=button("قطع المزرعة");existing.setOnClickListener(v->chooseExistingPlot());
        row3.addView(shrink,new LinearLayout.LayoutParams(0,-2,1));row3.addView(enlarge,new LinearLayout.LayoutParams(0,-2,1));row3.addView(existing,new LinearLayout.LayoutParams(0,-2,1));root.addView(row3);
        Button save=button("تأكيد الحدود وحفظ القطعة");save.setOnClickListener(v->savePlot());root.addView(save);
        return root;
    }

    private LinearLayout row(){LinearLayout r=new LinearLayout(this);r.setOrientation(LinearLayout.HORIZONTAL);r.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);return r;}
    private Button button(String text){Button b=new Button(this);b.setText(text);return b;}
    private int dp(int x){return Math.round(x*getResources().getDisplayMetrics().density);}

    private void refreshBoundary(){
        map.getOverlays().remove(boundary);for(Marker m:markers)map.getOverlays().remove(m);markers.clear();
        if(vertices.size()>=2){
            boundary=new Polygon(map);boundary.setPoints(PlotGeometry.copy(vertices));
            boundary.setStrokeColor(0xff146b43);boundary.setStrokeWidth(dp(3));boundary.setFillColor(0x33146b43);
            map.getOverlays().add(boundary);
        }else boundary=null;
        for(int i=0;i<vertices.size();i++){
            final int index=i;Marker marker=new Marker(map);marker.setPosition(vertices.get(i));
            marker.setAnchor(Marker.ANCHOR_CENTER,Marker.ANCHOR_CENTER);
            marker.setTitle("نقطة حدود "+(i+1));marker.setDraggable(true);
            marker.setOnMarkerDragListener(new Marker.OnMarkerDragListener(){
                @Override public void onMarkerDrag(Marker m){}
                @Override public void onMarkerDragEnd(Marker m){vertices.set(index,new GeoPoint(m.getPosition().getLatitude(),m.getPosition().getLongitude()));refreshBoundary();}
                @Override public void onMarkerDragStart(Marker m){}
            });
            markers.add(marker);map.getOverlays().add(marker);
        }
        // Keep map taps above the polygon so vertices can be added anywhere,
        // while taps close to an existing vertex are passed through to markers.
        map.getOverlays().remove(mapEventsOverlay);
        map.getOverlays().add(mapEventsOverlay);
        try{
            double area=PlotGeometry.areaHectares(vertices);
            areaText.setText(String.format(java.util.Locale.ROOT,"المساحة المحسوبة تقريبياً: %.4f هكتار",area));
            status.setText(vertices.size()+" نقطة حدود. راجع شكل المضلع ودقته قبل الحفظ.");
        }catch(Exception e){
            areaText.setText("المساحة: بانتظار 3 نقاط صحيحة على الأقل");
            status.setText(vertices.size()+" نقطة محددة.");
        }
        map.invalidate();
    }

    private void scaleBoundary(double factor){
        try{List<GeoPoint> scaled=PlotGeometry.scale(vertices,factor);vertices.clear();vertices.addAll(scaled);refreshBoundary();}
        catch(Exception e){Toast.makeText(this,e.getMessage(),Toast.LENGTH_LONG).show();}
    }

    private void requestWalkPermission(){
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED){
            requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION},REQUEST_FINE_LOCATION);return;
        }
        startWalking();
    }

    private void startWalking(){
        locationManager=(LocationManager)getSystemService(LOCATION_SERVICE);
        if(locationManager==null||!locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER)){
            status.setText("شغّل GPS من إعدادات الهاتف ثم اضغط بدء المشي مرة أخرى.");return;
        }
        try{
            walking=true;walkButton.setText("إيقاف تسجيل المسار");
            status.setText("بدأ تسجيل الحدود. امشِ ببطء بمحاذاة حد القطعة وفي مكان مفتوح.");
            locationListener=new LocationListener(){
                @Override public void onLocationChanged(Location location){
                    if(!walking||location==null)return;
                    boolean hasAccuracy = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                            ? location.hasAccuracy() : location.getAccuracy() > 0f;
                    if(!hasAccuracy || location.getAccuracy()>MIN_TRACK_ACCURACY_M){
                        status.setText("دقة GPS حالياً "+Math.round(location.getAccuracy())+" م؛ ننتظر إشارة أدق من 20 م.");return;
                    }
                    GeoPoint point=new GeoPoint(location.getLatitude(),location.getLongitude());
                    if(vertices.isEmpty()||vertices.get(vertices.size()-1).distanceToAsDouble(point)>=MIN_TRACK_SPACING_M){
                        vertices.add(point);refreshBoundary();
                        map.getController().animateTo(point);
                    }
                }
                @Override public void onProviderDisabled(String provider){stopWalking();status.setText("تم إيقاف GPS. أوقفنا تسجيل المسار.");}
                @Override public void onProviderEnabled(String provider){}
                @Override public void onStatusChanged(String provider,int state,Bundle extras){}
            };
            locationManager.requestLocationUpdates(LocationManager.GPS_PROVIDER,1500L,1.0f,locationListener,Looper.getMainLooper());
        }catch(SecurityException e){stopWalking();status.setText("لم يسمح الهاتف باستخدام GPS. تحقق من الإذن.");}
    }

    private void stopWalking(){
        walking=false;if(walkButton!=null)walkButton.setText("ابدأ المشي حول الحدود");
        if(locationManager!=null&&locationListener!=null){try{locationManager.removeUpdates(locationListener);}catch(SecurityException ignored){}}
        locationListener=null;
    }

    @Override public void onRequestPermissionsResult(int requestCode,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(requestCode,permissions,grants);
        if(requestCode==REQUEST_FINE_LOCATION){
            if(grants.length>0&&grants[0]==PackageManager.PERMISSION_GRANTED)startWalking();
            else status.setText("لم تمنح إذن الموقع الدقيق. يمكنك استخدام التحديد اليدوي على الخريطة.");
        }
    }

    private void chooseExistingPlot(){
        List<PlotProfile> list=plots.getByFarmId(farm.getFarmId());
        if(list.isEmpty()){Toast.makeText(this,"لا توجد قطع محفوظة لهذه المزرعة.",Toast.LENGTH_SHORT).show();return;}
        String[] labels=new String[list.size()];for(int i=0;i<list.size();i++)labels[i]=list.get(i).getName()+" — "+list.get(i).getAreaHectares()+" هكتار";
        new AlertDialog.Builder(this).setTitle("اختر قطعة لتعديل حدودها").setItems(labels,(d,which)->loadPlot(list.get(which))).setNegativeButton("إغلاق",null).show();
    }

    private void loadPlot(PlotProfile plot){
        try{
            editing=plot;nameInput.setText(plot.getName());vertices.clear();
            com.google.gson.JsonObject json=JsonParser.parseString(plot.getGeometryGeoJson()).getAsJsonObject();
            com.google.gson.JsonArray ring=json.getAsJsonArray("coordinates").get(0).getAsJsonArray();
            for(int i=0;i<ring.size()-1;i++){com.google.gson.JsonArray xy=ring.get(i).getAsJsonArray();vertices.add(new GeoPoint(xy.get(1).getAsDouble(),xy.get(0).getAsDouble()));}
            if(!vertices.isEmpty())map.getController().animateTo(vertices.get(0));refreshBoundary();
        }catch(Exception e){Toast.makeText(this,"تعذر تحميل حدود القطعة.",Toast.LENGTH_LONG).show();}
    }

    private void savePlot(){
        stopWalking();
        try{
            String name=nameInput.getText().toString().trim();
            if(name.isEmpty())throw new IllegalArgumentException("أدخل اسماً للقطعة.");
            List<GeoPoint> checked=PlotGeometry.normalize(vertices);
            double area=PlotGeometry.areaHectares(checked);
            String geometry=PlotGeometry.toGeoJson(checked);
            PlotProfile result;
            if(editing==null){
                result=PlotProfile.create(farm.getFarmId(),name,geometry,area,farm.getCropCode(),
                        farm.getCultivar(),farm.getPlantingDateIso(),"",farm.getSoilType(),
                        farm.getFieldCapacity(),farm.getWiltingPoint(),farm.getSoilParameterSource(),
                        farm.getIrrigationMethod(),farm.getFlowRateM3PerHour(),farm.getApplicationEfficiency());
                plots.insert(result);
            }else{
                result=new PlotProfile(editing.getPlotId(),farm.getFarmId(),name,geometry,area,
                        editing.getCropCode(),editing.getCultivar(),editing.getPlantingDateIso(),
                        editing.getCropStageCode(),editing.getSoilType(),editing.getFieldCapacity(),
                        editing.getWiltingPoint(),editing.getSoilParameterSource(),editing.getSoilParameterQuality(),
                        editing.getIrrigationMethod(),editing.getFlowRateM3PerHour(),editing.getApplicationEfficiency(),
                        editing.getCreatedAtEpochMillis(),System.currentTimeMillis());
                if(plots.update(result)!=1)throw new IllegalStateException("لم يتم تحديث القطعة.");
            }
            Toast.makeText(this,"تم حفظ حدود القطعة محلياً. المساحة "+String.format(java.util.Locale.ROOT,"%.4f",area)+" هكتار",Toast.LENGTH_LONG).show();
            editing=null;vertices.clear();nameInput.setText("");refreshBoundary();
        }catch(Exception e){Toast.makeText(this,e.getMessage()==null?"تعذر حفظ حدود القطعة.":e.getMessage(),Toast.LENGTH_LONG).show();}
    }

    private void restoreVertices(Bundle state){
        double[] lat=state.getDoubleArray("boundary_lat"),lon=state.getDoubleArray("boundary_lon");
        if(lat==null||lon==null||lat.length!=lon.length)return;
        for(int i=0;i<lat.length;i++)vertices.add(new GeoPoint(lat[i],lon[i]));
    }
    @Override protected void onSaveInstanceState(Bundle out){
        super.onSaveInstanceState(out);double[] lat=new double[vertices.size()],lon=new double[vertices.size()];
        for(int i=0;i<vertices.size();i++){lat[i]=vertices.get(i).getLatitude();lon[i]=vertices.get(i).getLongitude();}
        out.putDoubleArray("boundary_lat",lat);out.putDoubleArray("boundary_lon",lon);
    }
    @Override protected void onResume(){super.onResume();if(map!=null)map.onResume();}
    @Override protected void onPause(){stopWalking();if(map!=null)map.onPause();super.onPause();}
    @Override protected void onDestroy(){stopWalking();if(map!=null)map.onDetach();if(farms!=null)farms.close();if(plots!=null)plots.close();super.onDestroy();}
}
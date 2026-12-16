package com.rootpulse.intelligence;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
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
import org.osmdroid.views.overlay.Polygon;
import org.osmdroid.events.MapEventsReceiver;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Farmer-first plot boundary editor.
 *
 * A saved farm coordinate and its declared area can seed a clearly labelled
 * approximate rectangle. It is only a starting sketch, never a detected or
 * surveyed parcel boundary. The farmer confirms and edits it or records a GPS
 * perimeter walk. Geometry is persisted locally as WGS84 GeoJSON.
 */
public final class PlotBoundaryActivity extends Activity {
    public static final String EXTRA_FARM_ID =
            "com.rootpulse.intelligence.EXTRA_PLOT_FARM_ID";

    private static final int REQUEST_LOCATION = 862;
    private static final double MAX_TRACK_ACCURACY_M = 20.0;
    private static final double MIN_TRACK_SPACING_M = 2.5;
    private static final double MAX_CENTER_ACCURACY_M = 100.0;
    private static final long LOCATION_TIMEOUT_MS = 30000L;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final List<GeoPoint> vertices = new ArrayList<>();
    private final List<Marker> vertexMarkers = new ArrayList<>();

    private FarmRepository farms;
    private PlotRepository plots;
    private FarmProfile farm;
    private MapView map;
    private EditText nameInput;
    private TextView statusText;
    private TextView areaText;
    private Button walkButton;

    private Polygon boundary;
    private MapEventsOverlay mapEventsOverlay;
    private Marker currentLocationMarker;
    private LocationManager locationManager;
    private LocationListener locationListener;
    private Runnable locationTimeout;

    private boolean walking;
    private boolean acquiringLocation;
    private boolean pendingWalkStart;
    private boolean suggestedBoundary;
    private boolean userEditedBoundary;
    private PlotProfile editing;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);

        String farmId = getIntent().getStringExtra(EXTRA_FARM_ID);
        if (farmId == null || farmId.trim().isEmpty()) {
            Toast.makeText(this, "لم تصل بيانات المزرعة. افتح تحديد الحدود من بطاقة المزرعة.", Toast.LENGTH_LONG).show();
            setResult(RESULT_CANCELED);
            finish();
            return;
        }

        farms = new FarmRepository(this);
        plots = new PlotRepository(this);
        farm = farms.getById(farmId.trim());
        if (farm == null) {
            Toast.makeText(this, "تعذر العثور على المزرعة المحددة. ارجع إلى قائمة المزارع واختر المزرعة أولاً.", Toast.LENGTH_LONG).show();
            setResult(RESULT_CANCELED);
            finish();
            return;
        }

        Configuration.getInstance().load(this, getPreferences(Context.MODE_PRIVATE));
        Configuration.getInstance().setUserAgentValue(getPackageName() + "/" + BuildConfig.VERSION_NAME);

        setContentView(buildUi());
        installMapTapOverlay();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            getWindow().setDecorFitsSystemWindows(false);
        }
        View root = findViewById(android.R.id.content);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            int top;
            int bottom;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
                top = bars.top;
                bottom = bars.bottom;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            view.setPadding(dp(10), top + dp(6), dp(10), bottom + dp(6));
            return insets;
        });
        root.requestApplyInsets();

        if (state != null) {
            restoreState(state);
        } else {
            GeoPoint savedCenter = farm.getLatitude() != null && farm.getLongitude() != null
                    ? new GeoPoint(farm.getLatitude(), farm.getLongitude())
                    : new GeoPoint(15.3694, 47.9878);
            map.getController().setCenter(savedCenter);
            map.getController().setZoom(17.5);
            if (farm.getLatitude() != null && farm.getLongitude() != null) {
                createSuggestedBoundary(savedCenter, false);
            }
        }
        refreshBoundary();
        requestLocationOnEntry();
    }

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        root.setBackgroundColor(Color.rgb(247, 249, 247));
        root.setClipToPadding(false);

        TextView title = new TextView(this);
        title.setText("حدود القطعة الزراعية");
        title.setTextColor(Color.rgb(28, 65, 48));
        title.setTextSize(19);
        title.setTypeface(null, android.graphics.Typeface.BOLD);
        title.setGravity(Gravity.CENTER_VERTICAL);
        title.setPadding(dp(4), 0, dp(4), dp(5));
        root.addView(title, new LinearLayout.LayoutParams(-1, dp(42)));

        FrameLayout mapFrame = new FrameLayout(this);
        map = new MapView(this);
        map.setTileSource(TileSourceFactory.MAPNIK);
        map.setMultiTouchControls(true);
        map.setTilesScaledToDpi(true);
        map.setBuiltInZoomControls(true);
        map.setContentDescription("خريطة المزرعة. انقر لإضافة نقاط الحدود واسحب العلامات لتعديلها.");
        mapFrame.addView(map, new FrameLayout.LayoutParams(-1, -1));

        Button locate = button("موقعي", true);
        FrameLayout.LayoutParams locateParams = new FrameLayout.LayoutParams(
                -2, dp(44), Gravity.TOP | Gravity.END);
        locateParams.setMargins(dp(8), dp(8), dp(8), 0);
        mapFrame.addView(locate, locateParams);
        locate.setOnClickListener(v -> requestCurrentLocation());

        TextView attribution = new TextView(this);
        attribution.setText("© OpenStreetMap contributors");
        attribution.setTextSize(10);
        attribution.setTextColor(Color.DKGRAY);
        attribution.setBackgroundColor(0xccffffff);
        attribution.setPadding(dp(5), dp(2), dp(5), dp(2));
        FrameLayout.LayoutParams attributionParams = new FrameLayout.LayoutParams(
                -2, -2, Gravity.BOTTOM | Gravity.START);
        attributionParams.setMargins(dp(6), 0, 0, dp(6));
        mapFrame.addView(attribution, attributionParams);

        LinearLayout.LayoutParams mapParams = new LinearLayout.LayoutParams(-1, 0, 1f);
        root.addView(mapFrame, mapParams);

        ScrollView controlsScroll = new ScrollView(this);
        controlsScroll.setFillViewport(false);
        controlsScroll.setVerticalScrollBarEnabled(false);
        LinearLayout controls = new LinearLayout(this);
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(0, dp(5), 0, dp(2));
        controlsScroll.addView(controls);
        root.addView(controlsScroll, new LinearLayout.LayoutParams(-1, dp(224)));

        nameInput = new EditText(this);
        nameInput.setSingleLine(true);
        nameInput.setTextSize(15);
        nameInput.setMinHeight(dp(46));
        nameInput.setPadding(dp(12), dp(6), dp(12), dp(6));
        nameInput.setHint("اسم القطعة — مثال: الحقل الشمالي");
        nameInput.setTextDirection(View.TEXT_DIRECTION_RTL);
        controls.addView(nameInput, new LinearLayout.LayoutParams(-1, dp(48)));

        areaText = smallText("المساحة: أضف الحدود أو راجع الاقتراح الأولي.");
        controls.addView(areaText);
        statusText = smallText("يجري تجهيز الخريطة...");
        statusText.setTextColor(Color.rgb(64, 86, 72));
        controls.addView(statusText);

        LinearLayout row1 = row();
        Button manual = button("رسم يدوي", false);
        manual.setOnClickListener(v -> {
            if (walking) stopWalking(); else stopLocationUpdates();
            walking = false;
            walkButton.setText("تسجيل بالمشي");
            statusText.setText("انقر على الخريطة لإضافة زوايا القطعة. اسحب أي علامة لتعديل موضعها.");
        });
        walkButton = button("تسجيل بالمشي", true);
        walkButton.setOnClickListener(v -> {
            if (walking) {
                stopWalking();
            } else {
                requestWalkPermission();
            }
        });
        Button locateAgain = button("تحديد موقعي", false);
        locateAgain.setOnClickListener(v -> requestCurrentLocation());
        addWeighted(row1, manual);
        addWeighted(row1, walkButton);
        addWeighted(row1, locateAgain);
        controls.addView(row1);

        LinearLayout row2 = row();
        Button undo = button("تراجع", false);
        undo.setOnClickListener(v -> {
            if (!vertices.isEmpty()) {
                vertices.remove(vertices.size() - 1);
                suggestedBoundary = false;
                userEditedBoundary = true;
                refreshBoundary();
            }
        });
        Button clear = button("مسح الحدود", false);
        clear.setOnClickListener(v -> {
            stopWalking();
            vertices.clear();
            suggestedBoundary = false;
            userEditedBoundary = true;
            refreshBoundary();
            statusText.setText("تم مسح الرسم. انقر على الخريطة أو ابدأ تسجيل المسار.");
        });
        Button proposal = button("اقتراح تلقائي", false);
        proposal.setOnClickListener(v -> createProposalFromBestCenter());
        addWeighted(row2, undo);
        addWeighted(row2, clear);
        addWeighted(row2, proposal);
        controls.addView(row2);

        LinearLayout row3 = row();
        Button shrink = button("تصغير 5٪", false);
        shrink.setOnClickListener(v -> scaleBoundary(0.95));
        Button enlarge = button("تكبير 5٪", false);
        enlarge.setOnClickListener(v -> scaleBoundary(1.05));
        Button existing = button("قطع محفوظة", false);
        existing.setOnClickListener(v -> chooseExistingPlot());
        addWeighted(row3, shrink);
        addWeighted(row3, enlarge);
        addWeighted(row3, existing);
        controls.addView(row3);

        Button save = button("حفظ حدود القطعة", true);
        save.setTextSize(16);
        save.setMinHeight(dp(50));
        save.setOnClickListener(v -> savePlot());
        root.addView(save, new LinearLayout.LayoutParams(-1, dp(52)));
        return root;
    }

    private LinearLayout row() {
        LinearLayout result = new LinearLayout(this);
        result.setOrientation(LinearLayout.HORIZONTAL);
        result.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        return result;
    }

    private void addWeighted(LinearLayout parent, View child) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, dp(44), 1f);
        params.setMargins(dp(2), dp(2), dp(2), dp(2));
        parent.addView(child, params);
    }

    private Button button(String label, boolean primary) {
        Button result = new Button(this);
        result.setText(label);
        result.setTextSize(13);
        result.setAllCaps(false);
        result.setMinHeight(dp(42));
        result.setPadding(dp(4), 0, dp(4), 0);
        result.setTextColor(primary ? Color.WHITE : Color.rgb(30, 83, 57));
        result.setBackgroundTintList(android.content.res.ColorStateList.valueOf(
                primary ? Color.rgb(29, 105, 68) : Color.rgb(226, 239, 230)));
        result.setContentDescription(label);
        return result;
    }

    private TextView smallText(String value) {
        TextView result = new TextView(this);
        result.setText(value);
        result.setTextSize(12);
        result.setTextColor(Color.rgb(67, 78, 70));
        result.setPadding(dp(4), dp(3), dp(4), dp(3));
        return result;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void installMapTapOverlay() {
        mapEventsOverlay = new MapEventsOverlay(new MapEventsReceiver() {
            @Override
            public boolean singleTapConfirmedHelper(GeoPoint point) {
                if (walking) return false;
                if (suggestedBoundary) {
                    vertices.clear();
                    suggestedBoundary = false;
                    statusText.setText("بدأ رسم حدود جديدة. أضف نقاط الزوايا بالترتيب.");
                }
                userEditedBoundary = true;
                vertices.add(new GeoPoint(point.getLatitude(), point.getLongitude()));
                refreshBoundary();
                return true;
            }

            @Override
            public boolean longPressHelper(GeoPoint point) {
                return false;
            }
        });
        // Keep map taps underneath polygon handles so a marker remains draggable.
        map.getOverlays().add(0, mapEventsOverlay);
    }

    private void refreshBoundary() {
        if (map == null) return;

        map.getOverlays().remove(boundary);
        for (Marker marker : vertexMarkers) map.getOverlays().remove(marker);
        vertexMarkers.clear();

        if (vertices.size() >= 3) {
            boundary = new Polygon(map);
            boundary.setPoints(PlotGeometry.copy(vertices));
            boundary.setStrokeColor(Color.rgb(20, 107, 67));
            boundary.setStrokeWidth(dp(3));
            boundary.setFillColor(0x3320a060);
            map.getOverlays().add(boundary);
        } else {
            boundary = null;
        }

        for (int i = 0; i < vertices.size(); i++) {
            final int index = i;
            Marker marker = new Marker(map);
            marker.setPosition(vertices.get(i));
            marker.setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER);
            marker.setTitle("زاوية " + (i + 1) + " — اسحب لتعديلها");
            marker.setDraggable(true);
            marker.setOnMarkerDragListener(new Marker.OnMarkerDragListener() {
                @Override public void onMarkerDrag(Marker dragged) { }
                @Override public void onMarkerDragEnd(Marker dragged) {
                    vertices.set(index, new GeoPoint(
                            dragged.getPosition().getLatitude(),
                            dragged.getPosition().getLongitude()));
                    suggestedBoundary = false;
                    userEditedBoundary = true;
                    refreshBoundary();
                }
                @Override public void onMarkerDragStart(Marker dragged) { }
            });
            vertexMarkers.add(marker);
            map.getOverlays().add(marker);
        }

        if (mapEventsOverlay != null) {
            map.getOverlays().remove(mapEventsOverlay);
            map.getOverlays().add(0, mapEventsOverlay);
        }

        if (vertices.size() < 3) {
            areaText.setText("النقاط: " + vertices.size() + " من 3 على الأقل — المساحة تظهر بعد اكتمال المضلع.");
        } else {
            try {
                double hectares = PlotGeometry.areaHectares(vertices);
                areaText.setText(String.format(Locale.ROOT,
                        "المساحة التقريبية: %.4f هكتار (%.0f م²)  •  %d نقطة",
                        hectares, hectares * 10000.0, vertices.size()));
            } catch (IllegalArgumentException invalid) {
                areaText.setText("المساحة غير صالحة: " + invalid.getMessage());
            }
        }

        if (suggestedBoundary) {
            statusText.setText("هذا اقتراح أولي تقريبي مبني على موقع المزرعة ومساحتها المسجلة؛ ليس حدوداً مستخرجة آلياً. عدّله قبل الحفظ.");
        } else if (!walking && vertices.size() >= 3 && userEditedBoundary) {
            statusText.setText("راجع شكل الحدود. يمكنك سحب العلامات أو إضافة نقاط أو حذف آخر نقطة.");
        }
        map.invalidate();
    }

    private void requestLocationOnEntry() {
        if (hasAnyLocationPermission()) {
            acquireCurrentLocation();
        } else {
            requestLocationPermission(false);
        }
    }

    private boolean hasAnyLocationPermission() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED
                || checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    private boolean hasPreciseLocationPermission() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED;
    }

    private void requestCurrentLocation() {
        if (walking) {
            statusText.setText("أوقف تسجيل المسار أولاً قبل إعادة تحديد موقعك.");
            return;
        }
        if (!hasAnyLocationPermission()) {
            requestLocationPermission(false);
            return;
        }
        acquireCurrentLocation();
    }

    private void requestWalkPermission() {
        if (!hasPreciseLocationPermission()) {
            pendingWalkStart = true;
            requestLocationPermission(true);
            return;
        }
        confirmAndStartWalking();
    }

    private void requestLocationPermission(boolean forWalk) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
            if (forWalk) confirmAndStartWalking(); else acquireCurrentLocation();
            return;
        }

        boolean rationale = shouldShowRequestPermissionRationale(
                Manifest.permission.ACCESS_FINE_LOCATION)
                || shouldShowRequestPermissionRationale(
                Manifest.permission.ACCESS_COARSE_LOCATION);
        if (rationale) {
            new AlertDialog.Builder(this)
                    .setTitle("السماح بتحديد موقع المزرعة")
                    .setMessage(forWalk
                            ? "نحتاج الموقع الدقيق أثناء فتح هذه الشاشة لتسجيل مسار حدود القطعة. لن نطلب تتبعاً في الخلفية."
                            : "نحتاج موقعك أثناء استخدام الشاشة لتوسيط الخريطة واقتراح حدود أولية قابلة للتعديل.")
                    .setNegativeButton("ليس الآن", (d, w) -> {
                        pendingWalkStart = false;
                        statusText.setText("يمكنك متابعة الرسم اليدوي دون استخدام GPS.");
                    })
                    .setPositiveButton("متابعة", (d, w) -> launchLocationPermissionRequest())
                    .show();
        } else {
            launchLocationPermissionRequest();
        }
    }

    private void launchLocationPermissionRequest() {
        requestPermissions(new String[]{
                Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION
        }, REQUEST_LOCATION);
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQUEST_LOCATION) return;

        boolean fine = false;
        boolean coarse = false;
        for (int i = 0; i < permissions.length && i < grantResults.length; i++) {
            if (Manifest.permission.ACCESS_FINE_LOCATION.equals(permissions[i])) {
                fine = grantResults[i] == PackageManager.PERMISSION_GRANTED;
            }
            if (Manifest.permission.ACCESS_COARSE_LOCATION.equals(permissions[i])) {
                coarse = grantResults[i] == PackageManager.PERMISSION_GRANTED;
            }
        }

        if (fine || coarse) {
            acquireCurrentLocation();
            if (pendingWalkStart) {
                pendingWalkStart = false;
                if (fine) confirmAndStartWalking();
                else statusText.setText("تم السماح بالموقع التقريبي فقط. لتسجيل محيط القطعة بالمشي اختر الموقع الدقيق من أذونات التطبيق.");
            }
        } else {
            pendingWalkStart = false;
            statusText.setText("لم يُمنح إذن الموقع. لا يزال بإمكانك رسم الحدود يدوياً على الخريطة.");
            if (!shouldShowRequestPermissionRationale(Manifest.permission.ACCESS_FINE_LOCATION)) {
                new AlertDialog.Builder(this)
                        .setMessage("يمكنك تفعيل إذن الموقع من إعدادات التطبيق لاحقاً. الرسم اليدوي لا يحتاج إلى GPS.")
                        .setPositiveButton("فتح إعدادات التطبيق", (d, w) -> {
                            Intent intent = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                            intent.setData(android.net.Uri.parse("package:" + getPackageName()));
                            startActivity(intent);
                        })
                        .setNegativeButton("متابعة يدوياً", null)
                        .show();
            }
        }
    }

    private void acquireCurrentLocation() {
        if (!hasAnyLocationPermission()) return;
        stopLocationUpdates();
        locationManager = (LocationManager) getSystemService(LOCATION_SERVICE);
        if (locationManager == null) {
            statusText.setText("خدمة الموقع غير متاحة على هذا الهاتف. يمكنك الرسم يدوياً.");
            return;
        }

        Location best = null;
        String[] providers = {LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER};
        for (String provider : providers) {
            try {
                if (!locationManager.isProviderEnabled(provider)) continue;
                Location candidate = locationManager.getLastKnownLocation(provider);
                if (isFreshUsableLocation(candidate) && (best == null
                        || candidate.getTime() > best.getTime()
                        || (candidate.getTime() == best.getTime()
                        && hasLocationAccuracy(candidate)
                        && (!hasLocationAccuracy(best)
                        || candidate.getAccuracy() < best.getAccuracy())))) {
                    best = candidate;
                }
            } catch (SecurityException ignored) {
                // Permission can be revoked while this screen is active.
            }
        }

        if (best != null && hasLocationAccuracy(best)
                && best.getAccuracy() <= MAX_CENTER_ACCURACY_M) {
            acceptCurrentLocation(best);
            return;
        }

        boolean providerEnabled = false;
        for (String provider : providers) {
            try {
                if (locationManager.isProviderEnabled(provider)) {
                    providerEnabled = true;
                    locationManager.requestLocationUpdates(
                            provider, 1000L, 0f, getLocationListener(), Looper.getMainLooper());
                }
            } catch (SecurityException | IllegalArgumentException ignored) {
                // Try the other enabled provider.
            }
        }
        if (!providerEnabled) {
            statusText.setText("خدمة تحديد الموقع في الهاتف مغلقة. فعّل الموقع أو تابع بالرسم اليدوي.");
            new AlertDialog.Builder(this)
                    .setMessage("لتوسيط الخريطة تلقائياً، فعّل خدمة الموقع في الهاتف. يمكنك الاستمرار يدوياً دونها.")
                    .setPositiveButton("فتح إعدادات الموقع", (d, w) ->
                            startActivity(new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)))
                    .setNegativeButton("رسم يدوي", null)
                    .show();
            return;
        }

        acquiringLocation = true;
        statusText.setText("نبحث عن موقعك لتوسيط الخريطة. يمكنك البدء بالرسم اليدوي أثناء الانتظار.");
        locationTimeout = () -> {
            if (acquiringLocation) {
                acquiringLocation = false;
                stopLocationUpdates();
                statusText.setText("لم تصل قراءة GPS مناسبة بعد. حرّك الهاتف إلى مكان مفتوح أو تابع بالرسم اليدوي.");
            }
        };
        mainHandler.postDelayed(locationTimeout, LOCATION_TIMEOUT_MS);
    }

    private LocationListener getLocationListener() {
        if (locationListener != null) return locationListener;
        locationListener = new LocationListener() {
            @Override
            public void onLocationChanged(Location location) {
                if (location == null) return;
                if (walking) {
                    recordTrackPoint(location);
                } else if (acquiringLocation && isFreshUsableLocation(location)) {
                    acceptCurrentLocation(location);
                } else if (acquiringLocation) {
                    statusText.setText("دقة الموقع الحالية " + Math.round(location.getAccuracy())
                            + " م؛ ننتظر قراءة أوضح لتوسيط الخريطة.");
                }
            }

            @Override
            public void onProviderDisabled(String provider) {
                if (walking) {
                    stopWalking();
                    statusText.setText("تم إيقاف GPS؛ أوقفنا تسجيل المسار.");
                }
            }

            @Override public void onProviderEnabled(String provider) { }
            @Override public void onStatusChanged(String provider, int state, Bundle extras) { }
        };
        return locationListener;
    }

    private boolean hasLocationAccuracy(Location location) {
        return location != null && (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? location.hasAccuracy() : location.getAccuracy() > 0f);
    }

    private boolean isFiniteCoordinate(double value) {
        return !Double.isNaN(value) && !Double.isInfinite(value);
    }

    private boolean isFreshUsableLocation(Location location) {
        if (!hasLocationAccuracy(location)
                || !isFiniteCoordinate(location.getLatitude())
                || !isFiniteCoordinate(location.getLongitude())
                || location.getLatitude() < -90.0 || location.getLatitude() > 90.0
                || location.getLongitude() < -180.0 || location.getLongitude() > 180.0
                || location.getAccuracy() < 0f || location.getAccuracy() > MAX_CENTER_ACCURACY_M) {
            return false;
        }
        long age = System.currentTimeMillis() - location.getTime();
        return location.getTime() > 0L && age >= 0L && age <= 120000L;
    }

    private void acceptCurrentLocation(Location location) {
        acquiringLocation = false;
        cancelLocationTimeout();
        stopLocationUpdates();
        GeoPoint point = new GeoPoint(location.getLatitude(), location.getLongitude());
        showCurrentLocation(point);
        map.getController().setCenter(point);
        map.getController().setZoom(18.0);

        if (!userEditedBoundary && (vertices.isEmpty() || suggestedBoundary)) {
            createSuggestedBoundary(point, true);
        } else {
            statusText.setText("تم تحديد موقعك وتوسيط الخريطة. حدود القطعة الحالية لم تتغير.");
        }
    }

    private void showCurrentLocation(GeoPoint point) {
        if (currentLocationMarker != null) map.getOverlays().remove(currentLocationMarker);
        currentLocationMarker = new Marker(map);
        currentLocationMarker.setPosition(point);
        currentLocationMarker.setTitle("موقع الهاتف الحالي");
        currentLocationMarker.setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_BOTTOM);
        map.getOverlays().add(currentLocationMarker);
        map.invalidate();
    }

    private void createProposalFromBestCenter() {
        GeoPoint center = currentLocationMarker != null
                ? currentLocationMarker.getPosition()
                : (farm.getLatitude() != null && farm.getLongitude() != null
                ? new GeoPoint(farm.getLatitude(), farm.getLongitude()) : null);
        if (center == null) {
            requestCurrentLocation();
            statusText.setText("نحتاج موقعاً تقريبياً داخل المزرعة لإنشاء اقتراح أولي.");
            return;
        }
        createSuggestedBoundary(center, true);
    }

    private void createSuggestedBoundary(GeoPoint center, boolean zoomToFit) {
        try {
            List<GeoPoint> proposal = PlotGeometry.approximateRectangle(
                    center, farm.getAreaHectares());
            vertices.clear();
            vertices.addAll(proposal);
            suggestedBoundary = true;
            userEditedBoundary = false;
            if (zoomToFit) zoomToBoundary();
            refreshBoundary();
        } catch (IllegalArgumentException invalid) {
            statusText.setText("تعذر إنشاء اقتراح أولي: " + invalid.getMessage()
                    + " يمكنك رسم الحدود يدوياً.");
        }
    }

    private void zoomToBoundary() {
        if (vertices.isEmpty()) return;
        double minLat = 90, maxLat = -90, minLon = 180, maxLon = -180;
        double lat = 0, lon = 0;
        for (GeoPoint point : vertices) {
            minLat = Math.min(minLat, point.getLatitude());
            maxLat = Math.max(maxLat, point.getLatitude());
            minLon = Math.min(minLon, point.getLongitude());
            maxLon = Math.max(maxLon, point.getLongitude());
            lat += point.getLatitude();
            lon += point.getLongitude();
        }
        GeoPoint center = new GeoPoint(lat / vertices.size(), lon / vertices.size());
        map.getController().setCenter(center);
        map.getController().zoomToSpan(
                Math.max((maxLat - minLat) * 1.7, 0.0005),
                Math.max((maxLon - minLon) * 1.7, 0.0005));
        map.invalidate();
    }

    private void confirmAndStartWalking() {
        if (!hasPreciseLocationPermission()) {
            statusText.setText("تسجيل المسار يحتاج إذن الموقع الدقيق أثناء استخدام التطبيق.");
            return;
        }
        if (vertices.size() >= 3) {
            new AlertDialog.Builder(this)
                    .setTitle("بدء تسجيل مسار جديد؟")
                    .setMessage("سيستبدل المسار الجديد الحدود المعروضة حالياً. احفظها أولاً إذا كنت تريد الاحتفاظ بها.")
                    .setNegativeButton("إلغاء", null)
                    .setPositiveButton("بدء المشي", (d, w) -> beginWalking())
                    .show();
        } else {
            beginWalking();
        }
    }

    private void beginWalking() {
        locationManager = (LocationManager) getSystemService(LOCATION_SERVICE);
        if (locationManager == null || !locationManager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
            statusText.setText("خدمة GPS مغلقة. فعّلها ثم أعد بدء تسجيل المسار.");
            new AlertDialog.Builder(this)
                    .setMessage("يحتاج تسجيل حدود القطعة بالمشي إلى تشغيل GPS.")
                    .setPositiveButton("فتح إعدادات الموقع", (d, w) ->
                            startActivity(new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)))
                    .setNegativeButton("إلغاء", null)
                    .show();
            return;
        }

        stopLocationUpdates();
        vertices.clear();
        suggestedBoundary = false;
        userEditedBoundary = true;
        walking = true;
        walkButton.setText("إيقاف التسجيل");
        statusText.setText("بدأ التسجيل. امشِ حول حد القطعة ببطء، وابقَ في مكان مفتوح للحصول على إشارة أفضل.");
        refreshBoundary();
        try {
            locationManager.requestLocationUpdates(
                    LocationManager.GPS_PROVIDER, 1000L, 0f,
                    getLocationListener(), Looper.getMainLooper());
        } catch (SecurityException | IllegalArgumentException error) {
            stopWalking();
            statusText.setText("تعذر تشغيل GPS. تحقق من إذن الموقع الدقيق وإعدادات الهاتف.");
        }
    }

    private void recordTrackPoint(Location location) {
        if (!walking) return;
        if (!hasLocationAccuracy(location) || location.getAccuracy() > MAX_TRACK_ACCURACY_M) {
            statusText.setText("دقة GPS " + Math.round(location.getAccuracy())
                    + " م؛ ننتظر دقة 20 م أو أفضل قبل اعتماد النقطة.");
            return;
        }
        GeoPoint point = new GeoPoint(location.getLatitude(), location.getLongitude());
        if (vertices.isEmpty()
                || vertices.get(vertices.size() - 1).distanceToAsDouble(point) >= MIN_TRACK_SPACING_M) {
            vertices.add(point);
            refreshBoundary();
            map.getController().animateTo(point);
            statusText.setText("تسجيل المسار جارٍ — " + vertices.size()
                    + " نقطة. أكمل دورة كاملة حول القطعة ثم اضغط إيقاف التسجيل.");
        }
    }

    private void stopWalking() {
        walking = false;
        if (walkButton != null) walkButton.setText("تسجيل بالمشي");
        stopLocationUpdates();
        if (vertices.size() < 3) {
            statusText.setText("أوقف التسجيل. يلزم ثلاث نقاط على الأقل لتكوين حدود صالحة.");
        } else {
            statusText.setText("اكتمل تسجيل المسار مبدئياً. راجع النقاط والمساحة وصحّح أي انحراف قبل الحفظ.");
        }
        refreshBoundary();
    }

    private void stopLocationUpdates() {
        acquiringLocation = false;
        cancelLocationTimeout();
        if (locationManager != null && locationListener != null) {
            try {
                locationManager.removeUpdates(locationListener);
            } catch (SecurityException ignored) {
                // Permission may have been revoked.
            }
        }
        locationListener = null;
    }

    private void cancelLocationTimeout() {
        if (locationTimeout != null) {
            mainHandler.removeCallbacks(locationTimeout);
            locationTimeout = null;
        }
    }

    private void scaleBoundary(double factor) {
        try {
            List<GeoPoint> scaled = PlotGeometry.scale(vertices, factor);
            vertices.clear();
            vertices.addAll(scaled);
            suggestedBoundary = false;
            userEditedBoundary = true;
            refreshBoundary();
        } catch (IllegalArgumentException invalid) {
            Toast.makeText(this, invalid.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private void chooseExistingPlot() {
        List<PlotProfile> list = plots.getByFarmId(farm.getFarmId());
        if (list.isEmpty()) {
            Toast.makeText(this, "لا توجد قطع محفوظة لهذه المزرعة.", Toast.LENGTH_SHORT).show();
            return;
        }
        String[] labels = new String[list.size()];
        for (int i = 0; i < list.size(); i++) {
            labels[i] = list.get(i).getName() + " — "
                    + String.format(Locale.ROOT, "%.3f", list.get(i).getAreaHectares()) + " هكتار";
        }
        new AlertDialog.Builder(this)
                .setTitle("اختر قطعة لتعديل حدودها")
                .setItems(labels, (d, which) -> loadPlot(list.get(which)))
                .setNegativeButton("إغلاق", null)
                .show();
    }

    private void loadPlot(PlotProfile plot) {
        try {
            editing = plot;
            nameInput.setText(plot.getName());
            vertices.clear();
            JsonObject json = JsonParser.parseString(plot.getGeometryGeoJson()).getAsJsonObject();
            JsonArray ring = json.getAsJsonArray("coordinates").get(0).getAsJsonArray();
            for (int i = 0; i < ring.size() - 1; i++) {
                JsonArray xy = ring.get(i).getAsJsonArray();
                vertices.add(new GeoPoint(xy.get(1).getAsDouble(), xy.get(0).getAsDouble()));
            }
            suggestedBoundary = false;
            userEditedBoundary = true;
            zoomToBoundary();
            refreshBoundary();
        } catch (Exception invalid) {
            Toast.makeText(this, "تعذر تحميل حدود القطعة المحفوظة.", Toast.LENGTH_LONG).show();
        }
    }

    private void savePlot() {
        if (walking) stopWalking();
        try {
            String name = nameInput.getText().toString().trim();
            if (name.isEmpty()) {
                name = editing == null
                        ? farm.getName() + " - قطعة " + (plots.getByFarmId(farm.getFarmId()).size() + 1)
                        : editing.getName();
            }

            List<GeoPoint> checked = PlotGeometry.normalize(vertices);
            double area = PlotGeometry.areaHectares(checked);
            String geometry = PlotGeometry.toGeoJson(checked);
            PlotProfile result;

            if (editing == null) {
                result = PlotProfile.create(
                        farm.getFarmId(), name, geometry, area, farm.getCropCode(),
                        farm.getCultivar(), farm.getPlantingDateIso(), "", farm.getSoilType(),
                        farm.getFieldCapacity(), farm.getWiltingPoint(), farm.getSoilParameterSource(),
                        farm.getIrrigationMethod(), farm.getFlowRateM3PerHour(),
                        farm.getApplicationEfficiency());
                plots.insert(result);
            } else {
                result = new PlotProfile(
                        editing.getPlotId(), farm.getFarmId(), name, geometry, area,
                        editing.getCropCode(), editing.getCultivar(), editing.getPlantingDateIso(),
                        editing.getCropStageCode(), editing.getSoilType(), editing.getFieldCapacity(),
                        editing.getWiltingPoint(), editing.getSoilParameterSource(),
                        editing.getSoilParameterQuality(), editing.getIrrigationMethod(),
                        editing.getFlowRateM3PerHour(), editing.getApplicationEfficiency(),
                        editing.getCreatedAtEpochMillis(), System.currentTimeMillis());
                if (plots.update(result) != 1) {
                    throw new IllegalStateException("لم يُحدّث السجل. أعد فتح القطعة وحاول مرة أخرى.");
                }
            }

            boolean createdWeatherAnchor = false;
            if (farm.getLatitude() == null || farm.getLongitude() == null) {
                GeoPoint center = PlotGeometry.centroid(checked);
                FarmProfile locatedFarm = farm.withLocation(
                        center.getLatitude(), center.getLongitude(),
                        FarmProfile.LOCATION_BOUNDARY_CENTROID);
                if (farms.update(locatedFarm) != 1) {
                    throw new IllegalStateException(
                            "تم حفظ حدود القطعة، لكن تعذر تحديث موقع المزرعة. أعد فتح المزرعة وحاول تحديث الموقع.");
                }
                farm = locatedFarm;
                createdWeatherAnchor = true;
            }

            Toast.makeText(this, createdWeatherAnchor
                    ? "تم حفظ الحدود وتحديد مركز المزرعة من المضلع لربط الطقس."
                    : "تم حفظ حدود " + name + " محلياً بنجاح.", Toast.LENGTH_LONG).show();
            setResult(RESULT_OK);
            finish();
        } catch (Exception error) {
            String message = error.getMessage() == null
                    ? "تعذر حفظ القطعة. تحقق من الحدود وحاول مرة أخرى."
                    : error.getMessage();
            statusText.setText(message);
            Toast.makeText(this, message, Toast.LENGTH_LONG).show();
        }
    }

    private void restoreState(Bundle state) {
        double[] latitudes = state.getDoubleArray("boundary_lat");
        double[] longitudes = state.getDoubleArray("boundary_lon");
        if (latitudes != null && longitudes != null && latitudes.length == longitudes.length) {
            for (int i = 0; i < latitudes.length; i++) {
                vertices.add(new GeoPoint(latitudes[i], longitudes[i]));
            }
        }
        suggestedBoundary = state.getBoolean("suggested_boundary", false);
        userEditedBoundary = state.getBoolean("user_edited_boundary", false);
        nameInput.setText(state.getString("plot_name", ""));
        String editingId = state.getString("editing_plot_id");
        if (editingId != null) {
            editing = plots.getById(editingId);
        }
        GeoPoint center = vertices.isEmpty()
                ? (farm.getLatitude() != null && farm.getLongitude() != null
                ? new GeoPoint(farm.getLatitude(), farm.getLongitude())
                : new GeoPoint(15.3694, 47.9878))
                : vertices.get(0);
        map.getController().setCenter(center);
        map.getController().setZoom(18.0);
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        double[] latitudes = new double[vertices.size()];
        double[] longitudes = new double[vertices.size()];
        for (int i = 0; i < vertices.size(); i++) {
            latitudes[i] = vertices.get(i).getLatitude();
            longitudes[i] = vertices.get(i).getLongitude();
        }
        out.putDoubleArray("boundary_lat", latitudes);
        out.putDoubleArray("boundary_lon", longitudes);
        out.putBoolean("suggested_boundary", suggestedBoundary);
        out.putBoolean("user_edited_boundary", userEditedBoundary);
        out.putString("plot_name", nameInput == null ? "" : nameInput.getText().toString());
        out.putString("editing_plot_id", editing == null ? null : editing.getPlotId());
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (map != null) map.onResume();
    }

    @Override
    protected void onPause() {
        if (walking) {
            walking = false;
            if (walkButton != null) walkButton.setText("تسجيل بالمشي");
        }
        stopLocationUpdates();
        if (map != null) map.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        stopLocationUpdates();
        if (map != null) map.onDetach();
        if (farms != null) farms.close();
        if (plots != null) plots.close();
        super.onDestroy();
    }
}
package com.rootpulse.intelligence;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * Initial Arabic-first entry screen for RootPulse Intelligence.
 *
 * This screen deliberately reports implementation status instead of presenting
 * unconnected or estimated values as live farm recommendations.
 */
public final class MainActivity extends Activity {

    private static final int COLOR_BACKGROUND = Color.rgb(246, 248, 245);
    private static final int COLOR_PRIMARY = Color.rgb(32, 91, 66);
    private static final int COLOR_TEXT = Color.rgb(35, 45, 39);
    private static final int COLOR_MUTED = Color.rgb(102, 113, 106);
    private static final int COLOR_CARD = Color.WHITE;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(COLOR_PRIMARY);
        getWindow().setNavigationBarColor(Color.rgb(22, 64, 47));
        getWindow().getDecorView().setSystemUiVisibility(0);
        setContentView(createContentView());
    }

    private View createContentView() {
        ScrollView scrollView = new ScrollView(this);
        scrollView.setFillViewport(true);
        scrollView.setBackgroundColor(COLOR_BACKGROUND);

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(20), dp(24), dp(20), dp(28));
        page.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        scrollView.addView(page);

        TextView brand = text("RootPulse Intelligence", 14, COLOR_PRIMARY, true);
        brand.setGravity(Gravity.RIGHT);
        page.addView(brand);

        TextView title = text("نبض الجذور", 30, COLOR_TEXT, true);
        title.setPadding(0, dp(8), 0, dp(4));
        page.addView(title);

        TextView subtitle = text(
                "منصة ذكية لدعم إدارة المياه والري الزراعي في حضرموت",
                15, COLOR_MUTED, false);
        subtitle.setPadding(0, 0, 0, dp(20));
        page.addView(subtitle);

        LinearLayout statusCard = card();
        statusCard.addView(text("حالة الإصدار", 14, COLOR_MUTED, true));
        TextView status = text("النسخة التأسيسية للتطبيق", 19, COLOR_PRIMARY, true);
        status.setPadding(0, dp(8), 0, dp(4));
        statusCard.addView(status);
        statusCard.addView(text(
                "تم تجهيز واجهة Android مستقلة كبداية لربط المحرك العلمي ومصادر البيانات.",
                14, COLOR_TEXT, false));
        page.addView(statusCard);

        page.addView(sectionTitle("مكونات المنصة"));

        addFeatureCard(page, "المحرك الزراعي",
                "توجد مكونات علمية لحساب البخر-نتح واحتياجات المحاصيل وميزان مياه منطقة الجذور. لم تُربط بعد بواجهة تشغيل المزرعة.");

        addFeatureCard(page, "بيانات حضرموت",
                "تتضمن المستودعات بيانات مرجعية للمحاصيل والتربة والري والمناطق الزراعية. البيانات المرجعية ليست بديلاً عن القياسات الحقلية.");

        addFeatureCard(page, "الطقس والاستشعار عن بُعد",
                "توجد موصلات برمجية لمصادر طقس وبيانات بيئية. لم يتم تفعيل المزامنة الحية داخل هذه الشاشة بعد.");

        addFeatureCard(page, "إدارة المزرعة",
                "سيتم بناء ملف مستقل لكل مزرعة لربط الموقع والمحصول والتربة ومصدر المياه وسجل الري.");

        TextView notice = text(
                "تنبيه: هذه نسخة تطوير أولية. لا تعرض حالياً توصيات ري تشغيلية، ولا ينبغي استخدامها لتحديد كمية أو مدة تشغيل المضخة.",
                13, COLOR_MUTED, false);
        notice.setPadding(dp(4), dp(12), dp(4), 0);
        page.addView(notice);

        TextView footer = text("الإصدار 0.1.0 • قيد التطوير", 12, COLOR_MUTED, false);
        footer.setGravity(Gravity.CENTER);
        footer.setPadding(0, dp(24), 0, 0);
        page.addView(footer);

        return scrollView;
    }

    private void addFeatureCard(LinearLayout parent, String heading, String description) {
        LinearLayout feature = card();
        feature.addView(text(heading, 17, COLOR_PRIMARY, true));
        TextView body = text(description, 14, COLOR_TEXT, false);
        body.setPadding(0, dp(7), 0, 0);
        feature.addView(body);
        parent.addView(feature);
    }

    private TextView sectionTitle(String value) {
        TextView view = text(value, 19, COLOR_TEXT, true);
        view.setPadding(0, dp(22), 0, dp(10));
        return view;
    }

    private LinearLayout card() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        layout.setPadding(dp(16), dp(16), dp(16), dp(16));
        layout.setBackgroundColor(COLOR_CARD);

        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        params.bottomMargin = dp(12);
        layout.setLayoutParams(params);
        return layout;
    }

    private TextView text(String value, int sizeSp, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sizeSp);
        view.setTextColor(color);
        view.setGravity(Gravity.RIGHT);
        view.setTextDirection(View.TEXT_DIRECTION_RTL);
        view.setTypeface(Typeface.DEFAULT, bold ? Typeface.BOLD : Typeface.NORMAL);
        view.setLineSpacing(dp(3), 1.0f);
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}

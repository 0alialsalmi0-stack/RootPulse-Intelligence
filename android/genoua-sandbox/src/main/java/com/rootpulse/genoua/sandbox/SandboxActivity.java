package com.rootpulse.genoua.sandbox;

import android.app.Activity;
import android.os.Bundle;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.rootpulse.integration.AccessTokenProvider;
import com.rootpulse.integration.RootPulseGatewayClient;

import java.io.IOException;

/**
 * Standalone host-app shell. It exercises the AAR dependency and UI contract
 * without pretending that Janwah identity, backend, or production API exist.
 */
public final class SandboxActivity extends Activity {
    private TextView status;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(28, 28, 28, 28);

        TextView heading = new TextView(this);
        heading.setText("جنوة × RootPulse\nبيئة اختبار التكامل");
        heading.setTextSize(24);
        heading.setGravity(Gravity.RIGHT);
        content.addView(heading, matchWrap());

        TextView warning = new TextView(this);
        warning.setText("هذه نسخة مضيفة مستقلة وليست تطبيق جنوة الأصلي. "
                + "جميع بيانات العرض اصطناعية، ولا توجد جلسة مستخدم أو BFF حقيقي.");
        warning.setTextSize(15);
        warning.setPadding(0, 20, 0, 20);
        warning.setGravity(Gravity.RIGHT);
        content.addView(warning, matchWrap());

        status = new TextView(this);
        status.setText("حالة التكامل: AAR مضمّن في التطبيق التجريبي.\n"
                + "حالة الخادم: غير مهيأ — لا توجد اتصالات شبكية.");
        status.setTextSize(16);
        status.setGravity(Gravity.RIGHT);
        content.addView(status, matchWrap());

        Button run = new Button(this);
        run.setText("تشغيل سيناريو الاختبار المحلي");
        run.setOnClickListener(v -> runLocalScenario());
        content.addView(run, matchWrap());

        Button reset = new Button(this);
        reset.setText("إعادة ضبط");
        reset.setOnClickListener(v -> status.setText(
                "حالة التكامل: AAR مضمّن في التطبيق التجريبي.\n"
                + "حالة الخادم: غير مهيأ — لا توجد اتصالات شبكية."));
        content.addView(reset, matchWrap());

        ScrollView scroll = new ScrollView(this);
        scroll.addView(content);
        setContentView(scroll);

        // Compile-time/runtime linkage check only. No request is sent.
        AccessTokenProvider sandboxSession = () -> {
            throw new IOException("No real host user session is configured in sandbox mode.");
        };
        RootPulseGatewayClient unusedUntilConfigured =
                new RootPulseGatewayClient("https://bff-not-configured.invalid", sandboxSession);
        if (unusedUntilConfigured == null) {
            throw new IllegalStateException("Integration AAR failed to initialize.");
        }
    }

    private void runLocalScenario() {
        status.setText(SandboxScenario.farmSummary() + "\n"
                + SandboxScenario.plotSummary() + "\n\n"
                + SandboxScenario.evidenceSummary() + "\n\n"
                + SandboxScenario.safetySummary() + "\n\n"
                + "النتيجة: نجح مسار العرض المحلي فقط؛ لم يُختبر BFF أو حساب جنوة.");
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
    }
}

package com.rootpulse.genoua.sandbox;

/**
 * Deterministic, synthetic UI scenario for integration wiring checks.
 * Values in this class are illustrative fixtures, never agronomic evidence.
 */
public final class SandboxScenario {
    private SandboxScenario() {}

    public static String farmSummary() {
        return "مزرعة اختبار تجريبية — بيانات اصطناعية فقط";
    }

    public static String plotSummary() {
        return "قطعة تجريبية PLOT-DEMO-001 — حدود غير حقيقية";
    }

    public static String evidenceSummary() {
        return "حالة الأدلة: DEMO_ONLY / NOT_ASSESSED\n"
                + "لم يتم الاتصال بمصادر الأقمار الصناعية أو الطقس.";
    }

    public static String safetySummary() {
        return "قرار الري: BLOCKED_BY_EVIDENCE\n"
                + "لا توجد كمية ري أو مدة تشغيل في وضع المحاكاة.";
    }
}

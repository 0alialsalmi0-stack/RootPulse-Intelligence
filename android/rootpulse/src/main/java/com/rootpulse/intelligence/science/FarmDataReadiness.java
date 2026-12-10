package com.rootpulse.intelligence.science;

import com.rootpulse.intelligence.models.FarmOperation;
import com.rootpulse.intelligence.models.FarmProfile;

import java.util.Collections;
import java.util.List;

/**
 * Explains which farm-level evidence is available before operational advice.
 *
 * This is a data-readiness assessment, not a crop-health diagnosis or an
 * irrigation recommendation. Missing evidence is never replaced by defaults.
 */
public final class FarmDataReadiness {

    private FarmDataReadiness() {
    }

    public static String build(FarmProfile farm) {
        return build(farm, Collections.emptyList());
    }

    public static String build(
            FarmProfile farm,
            List<FarmOperation> operations
    ) {
        if (farm == null) {
            throw new IllegalArgumentException("Farm profile is required.");
        }
        if (operations == null) {
            throw new IllegalArgumentException("Operation history is required.");
        }

        boolean hasIrrigation = false;
        boolean hasObservedRainfall = false;
        boolean hasFieldObservation = false;
        for (FarmOperation operation : operations) {
            if (operation == null) {
                throw new IllegalArgumentException("Operation history cannot contain null.");
            }
            if (!farm.getFarmId().equals(operation.getFarmId())) {
                throw new IllegalArgumentException(
                        "Operation history must belong to the supplied farm."
                );
            }
            hasIrrigation |= operation.getType() == FarmOperation.Type.IRRIGATION;
            hasObservedRainfall |= operation.getType()
                    == FarmOperation.Type.OBSERVED_RAINFALL;
            hasFieldObservation |= operation.getType()
                    == FarmOperation.Type.FIELD_OBSERVATION;
        }

        StringBuilder report = new StringBuilder();
        report.append("جاهزية بيانات التقييم الزراعي\n");

        if (farm.getLatitude() != null && farm.getLongitude() != null) {
            report.append("• موقع المزرعة مسجل؛ يمكن طلب بيانات الطقس التقديرية.\n");
        } else {
            report.append("• الموقع غير مسجل؛ يلزم تحديد الإحداثيات لجلب الطقس المحلي التقديري.\n");
        }

        if (farm.getPlantingDateIso().isEmpty()) {
            report.append("• تاريخ الزراعة غير مسجل؛ لا يمكن استنتاج مرحلة النمو من سجل المزرعة.\n");
        } else {
            report.append("• تاريخ الزراعة مسجل (")
                    .append(farm.getPlantingDateIso())
                    .append(")، لكن مرحلة النمو تحتاج إلى مطابقة الصنف وملاحظات الحقل.\n");
        }

        if (farm.getFieldCapacity() == null || farm.getWiltingPoint() == null) {
            report.append("• خصائص احتفاظ التربة بالماء (FC وWP) غير متوفرة؛ لا يمكن حساب مخزون الماء المتاح في التربة اعتمادًا عليها.\n");
        } else if ("USER_ENTERED_UNVERIFIED".equals(
                farm.getSoilParameterQuality())) {
            report.append("• قيم FC وWP مدخلة لكنها غير متحققة مستقلًا؛ لا تُعامل كقياسات مخبرية مؤكدة.\n");
        } else {
            report.append("• بيانات FC وWP متاحة بحالة الجودة: ")
                    .append(farm.getSoilParameterQuality())
                    .append(".\n");
        }

        if (farm.getSoilType().isEmpty()) {
            report.append("• نوع التربة غير محدد.\n");
        }

        if (farm.getIrrigationMethod().isEmpty()) {
            report.append("• طريقة الري غير محددة.\n");
        }

        if (farm.getFlowRateM3PerHour() == null) {
            report.append("• معدل تدفق شبكة الري غير مسجل؛ لا يمكن تقدير زمن تشغيل المضخة.\n");
        }

        if (farm.getApplicationEfficiency() == null) {
            report.append("• كفاءة تطبيق مياه الري غير معروفة؛ لا يمكن تحويل الاحتياج الصافي إلى كمية تشغيلية موثوقة.\n");
        }

        report.append(hasIrrigation
                ? "• تظهر عملية ري ضمن أحدث السجلات المعروضة؛ تحقق من أساس الكمية ومصدرها قبل استخدامها في الحسابات.\n"
                : "• لا تظهر عملية ري ضمن أحدث السجلات المعروضة.\n");
        report.append(hasObservedRainfall
                ? "• تظهر أمطار مرصودة ضمن أحدث السجلات؛ يجب التمييز بين القياس والتقدير الميداني.\n"
                : "• لا تظهر أمطار مرصودة ضمن أحدث السجلات؛ توقعات الطقس لا تُعد أمطارًا فعلية.\n");
        report.append(hasFieldObservation
                ? "• تظهر ملاحظة حقلية ضمن أحدث السجلات.\n"
                : "• لا تظهر ملاحظة حقلية ضمن أحدث السجلات المعروضة.\n");
        report.append("• قياسات رطوبة منطقة الجذور المباشرة غير مرتبطة بعد بملف المزرعة في هذا الإصدار.\n");
        report.append("\nالمتاح حاليًا: متابعة الطقس، وشرح ملف المزرعة، وحفظ سجل العمليات والملاحظات.\n");
        report.append("غير المتاح بعد: تقدير موثوق لعجز منطقة الجذور أو كمية الري أو مدة تشغيل المضخة.\n");
        report.append("هذا فحص لاكتمال البيانات، وليس حكمًا على صحة المحصول أو وجود مشكلة في المزرعة.");
        return report.toString();
    }
}

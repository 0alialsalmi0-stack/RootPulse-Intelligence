# نشر RootPulse Rainfall API على Render

## 1. وصف الخدمة

هذه الخدمة توفر واجهة REST API للوصول إلى موصلي الأمطار الموجودين في المشروع:

- ClimateSERV: بيانات الأمطار ذات سلالة CHIRPS v2.0.
- Open-Meteo Historical: مصدر مستقل للمقارنة.
- Health endpoint: فحص حالة الخدمة.
- Providers endpoint: تعريف مصادر البيانات.

لا تقوم الخدمة بحساب المطر الفعال أو احتياجات الري.

لا تمرر الأمطار الخام مباشرة إلى effectiveRainfallMm في محرك الري.

## 2. متطلبات المستودع

يجب أن يحتوي المستودع على:

- render.yaml في الجذر.
- backend/chirps/api.py
- backend/chirps/requirements.txt
- backend/chirps/climateserv_client.py
- backend/chirps/open_meteo_rainfall.py

## 3. النشر باستخدام Blueprint

1. افتح:
   https://dashboard.render.com/blueprints

2. اختر إنشاء Blueprint جديد.

3. اربط حساب GitHub.

4. اختر المستودع:
   0alialsalmi0-stack/RootPulse-Intelligence

5. اختر الفرع main.

6. سيقرأ Render ملف render.yaml من جذر المستودع.

7. راجع اسم الخدمة:
   rootpulse-rainfall-api

8. أنشئ الخدمة.

9. يقوم Render بإنشاء ROOTPULSE_API_TOKEN تلقائياً.

10. بعد النشر، افتح إعدادات Environment واحتفظ بالرمز السري في مكان آمن.

لا تضع الرمز في GitHub أو داخل الكود أو داخل تطبيق Android.

## 4. فحص الخدمة

بعد النشر سيظهر عنوان شبيه بالتالي:

https://rootpulse-rainfall-api.onrender.com

اختبر:

GET /healthz

يجب أن تعود استجابة JSON تحتوي على:

- status = ok
- service = rootpulse-rainfall-api
- authentication_configured = true
- effective_rainfall_calculated = false

## 5. اختبار المصادقة

المسارات /v1/* تتطلب:

Authorization: Bearer ROOTPULSE_API_TOKEN

لا ترسل الرمز السري في المحادثة.

## 6. نقاط النهاية

| Method | Path | Purpose |
|---|---|---|
| GET | /healthz | فحص الخدمة |
| GET | /v1/providers | تعريف مصادر البيانات |
| POST | /v1/rainfall/climateserv | أمطار ClimateSERV |
| POST | /v1/rainfall/open-meteo | أمطار Open-Meteo |

## 7. نموذج الطلب

```json
{
  "longitude": 49.124,
  "latitude": 14.543,
  "start_date": "2025-11-01",
  "end_date": "2025-11-03"
}

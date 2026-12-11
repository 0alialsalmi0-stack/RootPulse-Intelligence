package com.rootpulse.intelligence;

import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.TextView;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

/**
 * UI smoke tests for the farmer-facing onboarding entry step.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public class GuidedFarmSetupActivityTest {

    @Test
    public void rendersArabicFirstOnboardingAndThreeStepProgress() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        TextView title = findText(activity.getWindow().getDecorView(), "نبض الجذور");
        assertNotNull(title);
        assertNotNull(findText(activity.getWindow().getDecorView(), "الخطوة 1 من 3"));
        assertEquals(
                View.LAYOUT_DIRECTION_RTL,
                ((View) title.getParent()).getLayoutDirection()
        );
    }

    @Test
    public void preventsMovingForwardWithoutFarmNameAndArea() {
        GuidedFarmSetupActivity activity =
                Robolectric.buildActivity(GuidedFarmSetupActivity.class)
                        .setup()
                        .get();

        Button next = findButton(activity.getWindow().getDecorView(), "التالي");
        assertNotNull(next);
        next.performClick();

        TextView error = findTextContaining(
                activity.getWindow().getDecorView(),
                "أدخل اسم المزرعة"
        );
        assertNotNull(error);
        assertTrue(error.getText().toString().contains("من فضلك"));
        assertNotNull(findText(activity.getWindow().getDecorView(), "الخطوة 1 من 3"));
    }

    private static Button findButton(View root, String label) {
        if (root instanceof Button
                && label.contentEquals(((Button) root).getText())) {
            return (Button) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                Button result = findButton(group.getChildAt(i), label);
                if (result != null) {
                    return result;
                }
            }
        }
        return null;
    }

    private static TextView findText(View root, String label) {
        if (root instanceof TextView
                && label.contentEquals(((TextView) root).getText())) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView result = findText(group.getChildAt(i), label);
                if (result != null) {
                    return result;
                }
            }
        }
        return null;
    }

    private static TextView findTextContaining(View root, String fragment) {
        if (root instanceof TextView
                && ((TextView) root).getText().toString().contains(fragment)) {
            return (TextView) root;
        }
        if (root instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) root;
            for (int i = 0; i < group.getChildCount(); i++) {
                TextView result = findTextContaining(group.getChildAt(i), fragment);
                if (result != null) {
                    return result;
                }
            }
        }
        return null;
    }
}

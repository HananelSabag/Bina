package dev.bina.app;

import android.content.Intent;
import android.os.Bundle;
import androidx.activity.OnBackPressedCallback;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(VoicePlugin.class); // the app's own plugins (voice typing, alarms); before super, as Capacitor asks
        registerPlugin(AlarmPlugin.class);
        registerPlugin(CalendarPlugin.class);
        registerPlugin(ContactsPickerPlugin.class);
        registerPlugin(SpeakPlugin.class); // reading answers aloud (stage 6, 21.11)
        registerPlugin(OutsidePlugin.class); // WhatsApp and other apps, straight away (26.11)
        super.onCreate(savedInstanceState);
        openWhatsAppFrom(getIntent());

        // Back closes what's open in the app (Settings, a menu, an image: ui/src/back.ts). With nothing
        // open the app goes to the background, still in the same conversation, instead of closing.
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                getBridge().getWebView().evaluateJavascript("window.binaBack ? window.binaBack() : false", (handled) -> {
                    if (!"true".equals(handled)) moveTaskToBack(true);
                });
            }
        });
    }

    @Override
    protected void onNewIntent(Intent intent) {
        openWhatsAppFrom(intent);
        super.onNewIntent(intent);
    }

    /**
     * A tap on "לשלוח לאישתי? 💌" (a push whose data has "wa"): WhatsApp opens with the message right away,
     * before the app has even loaded (26.11: it opened the app, then a browser page). The extra is taken
     * off, so the app's own handler opens Bina's inbox behind it instead of opening WhatsApp twice.
     */
    private void openWhatsAppFrom(Intent intent) {
        if (intent == null) return;
        // a tapped "בינה · לחיצה כאן" (tools/phone.py, when the app wasn't open): do it now
        String action = intent.getStringExtra("phone_action");
        if (action != null) {
            intent.removeExtra("phone_action");
            try {
                OutsidePlugin.run(this, new org.json.JSONObject(action));
            } catch (org.json.JSONException ignored) {
                // not ours
            }
        }
        String wa = intent.getStringExtra("wa");
        if (wa == null || !wa.startsWith("https://wa.me/")) return;
        intent.removeExtra("wa");
        OutsidePlugin.openWhatsApp(this, wa);
    }
}

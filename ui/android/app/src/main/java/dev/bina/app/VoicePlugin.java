package dev.bina.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.speech.RecognizerIntent;
import androidx.activity.result.ActivityResult;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.ArrayList;

/**
 * Voice typing with Google's speech dialog (the same one the keyboard's mic opens): the phone listens,
 * and the text comes back to the app's composer. Google's app holds the microphone, so Bina's app
 * needs no microphone permission of its own. JS: registerPlugin('Voice').listen({ lang }).
 */
@CapacitorPlugin(name = "Voice")
public class VoicePlugin extends Plugin {

    @PluginMethod
    public void listen(PluginCall call) {
        Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, call.getString("lang", "he-IL"));
        intent.putExtra(RecognizerIntent.EXTRA_PROMPT, call.getString("prompt", "בינה מקשיבה"));
        try {
            startActivityForResult(call, intent, "onResult");
        } catch (ActivityNotFoundException e) {
            call.reject("there's no speech recognizer on this phone", "UNAVAILABLE");
        }
    }

    @ActivityCallback
    private void onResult(PluginCall call, ActivityResult result) {
        if (call == null) return;
        JSObject out = new JSObject();
        Intent data = result.getData();
        ArrayList<String> texts = result.getResultCode() == Activity.RESULT_OK && data != null
            ? data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS) : null;
        out.put("text", texts != null && !texts.isEmpty() ? texts.get(0) : "");
        call.resolve(out);
    }
}

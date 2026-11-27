package dev.bina.app;

import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/** Reads answers with an installed Hebrew voice and reports actual playback completion. */
@CapacitorPlugin(name = "Speak")
public class SpeakPlugin extends Plugin {
    private final Handler main = new Handler(Looper.getMainLooper());
    private TextToSpeech tts;
    private Boolean ready; // null while the engine starts
    private boolean destroyed;
    private PluginCall active;
    private long playback;
    private String prefix;
    private String lastUtterance;
    private final Runnable initTimeout = () -> updateReady(false);

    @Override
    public void load() {
        main.post(() -> {
            tts = new TextToSpeech(getContext(), status -> main.post(() -> updateReady(status == TextToSpeech.SUCCESS)));
            main.postDelayed(initTimeout, 10_000);
        });
    }

    private void updateReady(boolean initialized) {
        main.removeCallbacks(initTimeout);
        if (destroyed) return;
        ready = initialized && tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) {}

            @Override public void onDone(String id) {
                main.post(() -> { if (id.equals(lastUtterance)) finish(null); });
            }

            @Override public void onError(String id) {
                onError(id, TextToSpeech.ERROR);
            }

            @Override public void onError(String id, int errorCode) {
                main.post(() -> {
                    if (!isCurrent(id)) return;
                    finish(errorCode == TextToSpeech.ERROR_NOT_INSTALLED_YET ? "VOICE_UNAVAILABLE" : "PLAYBACK_FAILED");
                    tts.stop();
                });
            }

            @Override public void onStop(String id, boolean interrupted) {
                main.post(() -> { if (isCurrent(id)) finish("PLAYBACK_FAILED"); });
            }
        }) == TextToSpeech.SUCCESS;
        if (active != null) startPlayback();
    }

    private Voice hebrewVoice() {
        Set<Voice> voices = tts.getVoices();
        if (voices == null) return null;
        Voice best = null;
        for (Voice voice : voices) {
            String language = voice.getLocale().getLanguage();
            Set<String> features = voice.getFeatures();
            if ((!language.equals("he") && !language.equals("iw")) || voice.isNetworkConnectionRequired()) continue;
            if (features != null && features.contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) continue;
            if (best == null || voice.getQuality() > best.getQuality()) best = voice;
        }
        return best;
    }

    @PluginMethod
    public void speak(PluginCall call) {
        main.post(() -> {
            if (destroyed) {
                call.reject("Speech engine is not available", "UNAVAILABLE");
                return;
            }
            stopPlayback();
            active = call;
            if (ready != null) startPlayback();
        });
    }

    private void startPlayback() {
        if (!Boolean.TRUE.equals(ready)) {
            finish("UNAVAILABLE");
            return;
        }
        Voice voice = hebrewVoice();
        if (voice == null || tts.setVoice(voice) != TextToSpeech.SUCCESS) {
            finish("VOICE_UNAVAILABLE");
            return;
        }
        int max = TextToSpeech.getMaxSpeechInputLength();
        List<String> parts = pieces(active.getString("text", ""), max);
        if (parts.isEmpty()) {
            finish(null);
            return;
        }
        tts.setSpeechRate(active.getFloat("rate", 1.0f));
        prefix = "bina-" + (++playback) + "-";
        lastUtterance = prefix + (parts.size() - 1);
        for (int i = 0; i < parts.size(); i++) {
            int mode = i == 0 ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD;
            if (tts.speak(parts.get(i), mode, null, prefix + i) != TextToSpeech.SUCCESS) {
                finish("PLAYBACK_FAILED");
                tts.stop();
                return;
            }
        }
    }

    @PluginMethod
    public void stop(PluginCall call) {
        main.post(() -> {
            stopPlayback();
            call.resolve();
        });
    }

    private boolean isCurrent(String utterance) {
        return prefix != null && utterance.startsWith(prefix);
    }

    private void stopPlayback() {
        boolean queued = prefix != null;
        finish(null);
        if (queued) tts.stop();
    }

    private void finish(String error) {
        PluginCall call = active;
        active = null;
        prefix = null;
        lastUtterance = null;
        if (call == null) return;
        if (error == null) call.resolve();
        else call.reject("Hebrew playback could not complete", error);
    }

    /** Cut near a word boundary without exceeding the engine's UTF-16 input limit. */
    private static List<String> pieces(String text, int max) {
        List<String> out = new ArrayList<>();
        String rest = text.trim();
        while (rest.length() > max) {
            int split = Math.max(rest.lastIndexOf(' ', max), rest.lastIndexOf('\n', max));
            if (split < max / 2) {
                split = Character.isHighSurrogate(rest.charAt(max - 1)) ? max - 1 : max;
            }
            out.add(rest.substring(0, split).trim());
            rest = rest.substring(split).trim();
        }
        if (!rest.isEmpty()) out.add(rest);
        return out;
    }

    @Override
    protected void handleOnDestroy() {
        main.post(() -> {
            destroyed = true;
            main.removeCallbacks(initTimeout);
            stopPlayback();
            if (tts != null) tts.shutdown();
        });
    }
}

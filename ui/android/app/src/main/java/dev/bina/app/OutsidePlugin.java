package dev.bina.app;

import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.provider.AlarmClock;
import android.provider.MediaStore;
import android.provider.Settings;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import org.json.JSONObject;

/**
 * Opening other apps straight away (26.11). A "https://wa.me/..." link went through the browser first
 * ("continue to chat"), so tapping "לשלוח לאישתי?" didn't open WhatsApp with the message: here WhatsApp
 * gets the chat and the text directly. The user still presses send; nothing is sent from here.
 */
@CapacitorPlugin(name = "Outside")
public class OutsidePlugin extends Plugin {
    private static final String[] WHATSAPP = {"com.whatsapp", "com.whatsapp.w4b"};

    /** A wa.me link (digits, optional ?text=) as WhatsApp's own chat intent; false when it isn't one. */
    static boolean openWhatsApp(Context context, String waUrl) {
        Uri link = Uri.parse(waUrl);
        if (!"https".equals(link.getScheme()) || !"wa.me".equals(link.getHost())) return false;
        String phone = link.getPath() == null ? "" : link.getPath().replace("/", "");
        if (!phone.matches("\\d{9,15}")) return false;
        String text = link.getQueryParameter("text");
        Uri chat = Uri.parse("whatsapp://send?phone=" + phone + (text == null ? "" : "&text=" + Uri.encode(text)));
        for (String pkg : WHATSAPP) {
            try {
                context.startActivity(new Intent(Intent.ACTION_VIEW, chat).setPackage(pkg).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                return true;
            } catch (ActivityNotFoundException ignored) {
                // not installed: the next one, then the plain link
            }
        }
        try {
            context.startActivity(new Intent(Intent.ACTION_VIEW, link).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return true;
        } catch (ActivityNotFoundException e) {
            return false;
        }
    }

    private static boolean start(Context context, Intent intent) {
        if (intent == null) return false;
        try {
            context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return true;
        } catch (ActivityNotFoundException | SecurityException e) {
            return false;
        }
    }

    private static boolean installed(Context context, String pkg) {
        return context.getPackageManager().getLaunchIntentForPackage(pkg) != null;
    }

    /**
     * One action from Bina's phone_action tool (core/bina/tools/phone.py), from the open app or from a tapped
     * notification. Returns null when it happened, or what went wrong. Nothing here calls or sends: a call opens
     * the dialer, navigation opens Waze with the route.
     */
    static String run(Context context, JSONObject cmd) {
        String kind = cmd.optString("kind");
        switch (kind) {
            case "navigate": {
                String q = cmd.optString("q");
                Intent waze = new Intent(Intent.ACTION_VIEW, Uri.parse("waze://?q=" + Uri.encode(q) + "&navigate=yes")).setPackage("com.waze");
                if (start(context, waze)) return null;
                if (start(context, new Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=" + Uri.encode(q))))) return null;
                return start(context, new Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + Uri.encode(q)))) ? null : "no maps app";
            }
            case "dial": {
                String number = cmd.optString("number");
                if (!number.matches("\\+?\\d{6,15}")) return "not a phone number";
                return start(context, new Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + number))) ? null : "no dialer";
            }
            case "timer": {
                Intent timer = new Intent(AlarmClock.ACTION_SET_TIMER)
                        .putExtra(AlarmClock.EXTRA_LENGTH, cmd.optInt("seconds"))
                        .putExtra(AlarmClock.EXTRA_MESSAGE, cmd.optString("message", "בינה"))
                        .putExtra(AlarmClock.EXTRA_SKIP_UI, true);
                return start(context, timer) ? null : "the clock app didn't take the timer";
            }
            case "torch": {
                try {
                    CameraManager cameras = (CameraManager) context.getSystemService(Context.CAMERA_SERVICE);
                    for (String id : cameras.getCameraIdList()) {
                        Boolean flash = cameras.getCameraCharacteristics(id).get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
                        if (Boolean.TRUE.equals(flash)) {
                            cameras.setTorchMode(id, cmd.optBoolean("on", true));
                            return null;
                        }
                    }
                    return "this phone has no flashlight";
                } catch (Exception e) {
                    return "the flashlight is busy (the camera is in use?)";
                }
            }
            case "app": {
                String app = cmd.optString("app");
                Intent intent;
                switch (app) {
                    case "camera": intent = new Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA); break;
                    case "settings": intent = new Intent(Settings.ACTION_SETTINGS); break;
                    case "clock": intent = new Intent(AlarmClock.ACTION_SHOW_ALARMS); break;
                    case "calculator": intent = Intent.makeMainSelectorActivity(Intent.ACTION_MAIN, Intent.CATEGORY_APP_CALCULATOR); break;
                    case "phone": intent = new Intent(Intent.ACTION_DIAL); break;
                    default: intent = context.getPackageManager().getLaunchIntentForPackage(cmd.optString("package"));
                }
                return start(context, intent) ? null : "that app isn't on the phone";
            }
            case "music": {
                String q = cmd.optString("q");
                if (installed(context, "com.spotify.music")
                        && start(context, new Intent(Intent.ACTION_VIEW, Uri.parse("spotify:search:" + Uri.encode(q))).setPackage("com.spotify.music"))) {
                    return null;
                }
                Uri yt = Uri.parse("https://music.youtube.com/search?q=" + Uri.encode(q));
                if (installed(context, "com.google.android.apps.youtube.music")
                        && start(context, new Intent(Intent.ACTION_VIEW, yt).setPackage("com.google.android.apps.youtube.music"))) {
                    return null;
                }
                return start(context, new Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/results?search_query=" + Uri.encode(q))))
                        ? null : "no music app";
            }
            case "link": {
                String url = cmd.optString("url");
                if (!url.startsWith("https://")) return "only https links";
                return start(context, new Intent(Intent.ACTION_VIEW, Uri.parse(url))) ? null : "nothing opens that link";
            }
            default:
                return "unknown action " + kind;
        }
    }

    @PluginMethod
    public void run(PluginCall call) {
        JSObject action = call.getObject("action");
        String error = action == null ? "no action" : run(getContext(), action);
        if (error == null) call.resolve();
        else call.reject(error);
    }

    @PluginMethod
    public void whatsapp(PluginCall call) {
        String url = call.getString("url", "");
        if (openWhatsApp(getContext(), url)) call.resolve();
        else call.reject("not a WhatsApp link, or WhatsApp isn't installed");
    }

    /** Is the phone on a network, and is a VPN (Tailscale) up: for saying why the computer can't be reached. */
    @PluginMethod
    @SuppressWarnings("deprecation") // getAllNetworks: the one-off question this is; a callback would be for watching
    public void network(PluginCall call) {
        boolean online = false, vpn = false, wifi = false;
        ConnectivityManager cm = (ConnectivityManager) getContext().getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm != null) {
            for (Network n : cm.getAllNetworks()) {
                NetworkCapabilities c = cm.getNetworkCapabilities(n);
                if (c == null) continue;
                if (c.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) vpn = true;
                else if (c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) {
                    online = true;
                    if (c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) wifi = true;
                }
            }
        }
        call.resolve(new JSObject().put("online", online).put("vpn", vpn).put("wifi", wifi));
    }

    /** Another app by its package (Waze, Spotify...), or a web/intent link when there's no package. */
    @PluginMethod
    public void open(PluginCall call) {
        String url = call.getString("url", "");
        String pkg = call.getString("package", "");
        Intent intent = url.isEmpty() && !pkg.isEmpty()
                ? getContext().getPackageManager().getLaunchIntentForPackage(pkg)
                : new Intent(Intent.ACTION_VIEW, Uri.parse(url));
        if (intent == null) {
            call.reject("that app isn't installed");
            return;
        }
        if (!url.isEmpty() && !pkg.isEmpty()) intent.setPackage(pkg);
        try {
            getContext().startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            call.resolve();
        } catch (ActivityNotFoundException e) {
            call.reject("nothing on the phone opens that");
        }
    }
}

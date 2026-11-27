package dev.bina.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.ContactsContract;
import android.provider.ContactsContract.CommonDataKinds.Phone;
import android.telephony.SmsManager;
import androidx.activity.result.ActivityResult;
import androidx.core.content.ContextCompat;
import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.util.ArrayList;
import java.util.UUID;

/** Access the contact the user selects and send an SMS only after native confirmation. */
@CapacitorPlugin(name = "ContactsPicker", permissions = {
    @Permission(alias = "sendSms", strings = { Manifest.permission.SEND_SMS })
})
public class ContactsPickerPlugin extends Plugin {
    private final Handler main = new Handler(Looper.getMainLooper());
    private SmsAttempt sending;

    private static final class SmsAttempt {
        final PluginCall call;
        final String to;
        final ArrayList<String> parts;
        final SmsManager manager;
        final boolean[] reported;
        final ArrayList<PendingIntent> receipts = new ArrayList<>();
        AlertDialog confirmation;
        BroadcastReceiver receiver;
        Runnable timeout;
        int reportedCount;
        int sentCount;

        SmsAttempt(PluginCall call, String to, ArrayList<String> parts, SmsManager manager) {
            this.call = call;
            this.to = to;
            this.parts = parts;
            this.manager = manager;
            this.reported = new boolean[parts.size()];
        }
    }

    @PluginMethod
    public void pickPhone(PluginCall call) {
        Intent intent = new Intent(Intent.ACTION_PICK);
        intent.setType(Phone.CONTENT_TYPE);
        try {
            startActivityForResult(call, intent, "onPhonePicked");
        } catch (ActivityNotFoundException e) {
            call.reject("No contacts picker on this phone", "UNAVAILABLE");
        }
    }

    @PluginMethod
    public void sendSms(PluginCall call) {
        String phone = call.getString("phone", "");
        String recipient = call.getString("recipient", "").trim();
        String text = call.getString("text", "");
        if (!phone.matches("\\+[0-9]{9,15}") || recipient.isEmpty() || recipient.length() > 80
            || text.trim().isEmpty() || text.length() > 500) {
            call.reject("Invalid SMS fields", "INVALID_SMS");
            return;
        }
        getActivity().runOnUiThread(() -> confirmSms(call, recipient, phone, text));
    }

    private void confirmSms(PluginCall call, String recipient, String phone, String text) {
        if (sending != null || getActivity().isFinishing() || getActivity().isDestroyed()) {
            call.reject("Another SMS is in progress", "SMS_BUSY");
            return;
        }
        SmsManager manager;
        ArrayList<String> parts;
        try {
            int subscriptionId = SmsManager.getDefaultSmsSubscriptionId();
            if (subscriptionId < 0 || subscriptionId == Integer.MAX_VALUE) {
                smsResult(call, "no-sim", 0, 0);
                return;
            }
            manager = managerFor(subscriptionId);
            if (manager == null) {
                smsResult(call, "unavailable", 0, 0);
                return;
            }
            parts = manager.divideMessage(text);
        } catch (RuntimeException e) {
            smsResult(call, "unavailable", 0, 0);
            return;
        }
        if (parts.isEmpty()) {
            call.reject("Invalid SMS text", "INVALID_SMS");
            return;
        }
        SmsAttempt attempt = new SmsAttempt(call, phone, parts, manager);
        sending = attempt;
        String message = recipient + "\n\u2066" + phone + "\u2069\n\n" + text;
        if (parts.size() > 1) message += "\n\nההודעה מורכבת מ־" + parts.size() + " חלקים.";
        attempt.confirmation = new AlertDialog.Builder(getActivity())
            .setTitle("אישור שליחת SMS")
            .setMessage(message)
            .setPositiveButton("שליחה", (dialog, which) -> {
                if (sending != attempt) return;
                if (getPermissionState("sendSms") == PermissionState.GRANTED) dispatchSms(attempt);
                else requestPermissionForAlias("sendSms", attempt.call, "onSmsPermission");
            })
            .setNegativeButton("ביטול", (dialog, which) -> finishSms(attempt, "cancelled"))
            .setOnCancelListener(dialog -> finishSms(attempt, "cancelled"))
            .create();
        attempt.confirmation.show();
    }

    @SuppressWarnings("deprecation")
    private SmsManager managerFor(int subscriptionId) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
            return SmsManager.getSmsManagerForSubscriptionId(subscriptionId);
        }
        SmsManager manager = getContext().getSystemService(SmsManager.class);
        return manager == null ? null : manager.createForSubscriptionId(subscriptionId);
    }

    @PermissionCallback
    private void onSmsPermission(PluginCall call) {
        SmsAttempt attempt = sending;
        if (attempt == null || attempt.call != call) return;
        if (getPermissionState("sendSms") == PermissionState.GRANTED) dispatchSms(attempt);
        else finishSms(attempt, "permission-denied");
    }

    private void dispatchSms(SmsAttempt attempt) {
        Context context = getContext().getApplicationContext();
        String action = context.getPackageName() + ".SMS_STATUS_" + UUID.randomUUID();
        BroadcastReceiver receiver = new BroadcastReceiver() {
            @Override
            public void onReceive(Context ignored, Intent intent) {
                int part = intent.getIntExtra("part", -1);
                if (sending != attempt || part < 0 || part >= attempt.reported.length || attempt.reported[part]) return;
                attempt.reported[part] = true;
                attempt.reportedCount++;
                if (getResultCode() == Activity.RESULT_OK) attempt.sentCount++;
                if (attempt.reportedCount == attempt.parts.size()) {
                    finishSms(attempt, attempt.sentCount == attempt.parts.size() ? "sent"
                        : attempt.sentCount > 0 ? "partial" : "failed");
                }
            }
        };
        try {
            ContextCompat.registerReceiver(context, receiver, new IntentFilter(action), ContextCompat.RECEIVER_NOT_EXPORTED);
            attempt.receiver = receiver;
            for (int part = 0; part < attempt.parts.size(); part++) {
                Intent result = new Intent(action).setPackage(context.getPackageName()).putExtra("part", part);
                attempt.receipts.add(PendingIntent.getBroadcast(context, part, result,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_ONE_SHOT));
            }
            attempt.timeout = () -> finishSms(attempt, "unknown");
            main.postDelayed(attempt.timeout, 60_000);
            if (attempt.parts.size() == 1) {
                attempt.manager.sendTextMessage(attempt.to, null, attempt.parts.get(0), attempt.receipts.get(0), null);
            } else {
                attempt.manager.sendMultipartTextMessage(attempt.to, null, attempt.parts, attempt.receipts, null);
            }
        } catch (SecurityException e) {
            finishSms(attempt, "permission-denied");
        } catch (RuntimeException e) {
            finishSms(attempt, "failed");
        }
    }

    private void finishSms(SmsAttempt attempt, String status) {
        if (sending != attempt) return;
        sending = null;
        if (attempt.confirmation != null) attempt.confirmation.dismiss();
        if (attempt.timeout != null) main.removeCallbacks(attempt.timeout);
        if (attempt.receiver != null) getContext().getApplicationContext().unregisterReceiver(attempt.receiver);
        for (PendingIntent receipt : attempt.receipts) receipt.cancel();
        smsResult(attempt.call, status, attempt.sentCount, attempt.parts.size());
    }

    private void smsResult(PluginCall call, String status, int sentParts, int totalParts) {
        JSObject result = new JSObject();
        result.put("status", status);
        result.put("sentParts", sentParts);
        result.put("totalParts", totalParts);
        call.resolve(result);
    }

    @Override
    protected void handleOnDestroy() {
        SmsAttempt attempt = sending;
        if (attempt != null) finishSms(attempt, attempt.receiver == null ? "cancelled" : "unknown");
    }

    @ActivityCallback
    private void onPhonePicked(PluginCall call, ActivityResult result) {
        if (call == null) return;
        if (result.getResultCode() != Activity.RESULT_OK) {
            JSObject cancelled = new JSObject();
            cancelled.put("cancelled", true);
            call.resolve(cancelled);
            return;
        }

        Intent data = result.getData();
        Uri uri = data == null ? null : data.getData();
        try {
            if (uri == null || !ContentResolver.SCHEME_CONTENT.equals(uri.getScheme())
                || !ContactsContract.AUTHORITY.equals(uri.getHost()) || ContentUris.parseId(uri) < 0) {
                call.reject("The picker did not return a phone entry", "INVALID_SELECTION");
                return;
            }
            readPhone(call, uri);
        } catch (SecurityException | IllegalArgumentException e) {
            call.reject("Could not open the selected phone entry", "INVALID_SELECTION");
        }
    }

    private void readPhone(PluginCall call, Uri uri) {
        String[] columns = { Phone.DISPLAY_NAME, Phone.NORMALIZED_NUMBER, Phone.NUMBER };
        try (Cursor row = getContext().getContentResolver().query(uri, columns, null, null, null)) {
            if (row == null || !row.moveToFirst() || !row.isLast()) {
                call.reject("The picker did not return one phone entry", "INVALID_SELECTION");
                return;
            }
            String name = row.getString(0);
            String phone = row.getString(1);
            if (phone == null || phone.trim().isEmpty()) phone = row.getString(2);
            if (phone == null || phone.trim().isEmpty()) {
                call.reject("The selected entry has no phone number", "INVALID_SELECTION");
                return;
            }
            JSObject contact = new JSObject();
            contact.put("name", name == null ? "" : name);
            contact.put("phone", phone.trim());
            call.resolve(contact);
        }
    }
}

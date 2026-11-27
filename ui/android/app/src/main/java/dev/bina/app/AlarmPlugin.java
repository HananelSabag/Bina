package dev.bina.app;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.provider.AlarmClock;
import com.getcapacitor.JSArray;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.ArrayList;
import org.json.JSONException;

/**
 * Sets an alarm in the phone's own Clock app, for reminders that must not be missed. Android's
 * alarm intent takes an hour and a minute (the next time that comes around), not a date, so the
 * app calls this for reminders due within the next 24 hours. With `days` (Calendar.SUNDAY = 1 ...)
 * it's a repeating alarm in the Clock app: "wake me every weekday at 6:30" is set once.
 * JS: registerPlugin('Alarm').set(...).
 */
@CapacitorPlugin(name = "Alarm")
public class AlarmPlugin extends Plugin {

    @PluginMethod
    public void set(PluginCall call) {
        Integer hour = call.getInt("hour");
        Integer minute = call.getInt("minute");
        if (hour == null || minute == null) {
            call.reject("hour and minute are needed");
            return;
        }
        Intent intent = new Intent(AlarmClock.ACTION_SET_ALARM)
            .putExtra(AlarmClock.EXTRA_HOUR, hour)
            .putExtra(AlarmClock.EXTRA_MINUTES, minute)
            .putExtra(AlarmClock.EXTRA_MESSAGE, call.getString("message", "בינה"))
            .putExtra(AlarmClock.EXTRA_SKIP_UI, true)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        JSArray days = call.getArray("days");
        if (days != null && days.length() > 0) {
            ArrayList<Integer> list = new ArrayList<>();
            try {
                for (int i = 0; i < days.length(); i++) list.add(days.getInt(i));
            } catch (JSONException e) {
                call.reject("days must be numbers (Sunday = 1)");
                return;
            }
            intent.putExtra(AlarmClock.EXTRA_DAYS, list);
        }
        try {
            getActivity().startActivity(intent);
            call.resolve();
        } catch (ActivityNotFoundException e) {
            call.reject("there's no clock app that takes alarms", "UNAVAILABLE");
        }
    }
}

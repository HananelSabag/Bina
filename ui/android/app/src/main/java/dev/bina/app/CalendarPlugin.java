package dev.bina.app;

import android.Manifest;
import android.content.ContentResolver;
import android.content.ContentUris;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.provider.CalendarContract;
import android.provider.CalendarContract.Calendars;
import android.provider.CalendarContract.Events;
import android.provider.CalendarContract.Instances;
import android.provider.CalendarContract.Reminders;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.util.TimeZone;

/**
 * The phone's own calendar (Google Calendar and whatever else is synced to the phone), through
 * Android's calendar provider: no Google key, no sign-in, and what Bina adds syncs to the user's
 * Google account like any event they added themselves (so Gemini and the web see it too).
 * Bina's reminders become events here, and the coming weeks are shared with the core so she can
 * answer "what do I have tomorrow". JS: registerPlugin('Calendar').
 */
@CapacitorPlugin(name = "Calendar", permissions = {
    @Permission(alias = "calendar", strings = { Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR })
})
public class CalendarPlugin extends Plugin {
    private static final String BINA_EVENT_DESCRIPTION = "נוסף על ידי בינה";

    private String state() {
        PermissionState s = getPermissionState("calendar");
        return s == PermissionState.GRANTED ? "granted" : s == PermissionState.DENIED ? "denied" : "prompt";
    }

    @PluginMethod
    public void permission(PluginCall call) {
        JSObject r = new JSObject();
        r.put("state", state());
        call.resolve(r);
    }

    @PluginMethod
    public void request(PluginCall call) {
        if ("granted".equals(state())) {
            permission(call);
            return;
        }
        requestPermissionForAlias("calendar", call, "afterRequest");
    }

    @PermissionCallback
    private void afterRequest(PluginCall call) {
        permission(call);
    }

    /**
     * A whole number from JS. Not call.getDouble: the bridge parses 1795193760000 (a time in ms) as
     * a Long, getDouble only takes a Double or an Integer, and so it returned the default, 0. That
     * put the first reminder in the calendar on 1 January 1970 (20.11).
     */
    private static long number(PluginCall call, String name) {
        return call.getData().optLong(name, 0L);
    }

    private boolean allowed(PluginCall call) {
        if ("granted".equals(state())) return true;
        call.reject("the calendar permission isn't granted", "DENIED");
        return false;
    }

    /** Calendars Bina may write to: the user's own (owner or editor), visible ones. */
    @PluginMethod
    public void calendars(PluginCall call) {
        if (!allowed(call)) return;
        String[] cols = { Calendars._ID, Calendars.CALENDAR_DISPLAY_NAME, Calendars.ACCOUNT_NAME, Calendars.ACCOUNT_TYPE,
                          Calendars.IS_PRIMARY, Calendars.CALENDAR_ACCESS_LEVEL };
        JSArray list = new JSArray();
        try (Cursor c = getContext().getContentResolver().query(Calendars.CONTENT_URI, cols,
                Calendars.VISIBLE + " = 1 AND " + Calendars.CALENDAR_ACCESS_LEVEL + " >= " + Calendars.CAL_ACCESS_CONTRIBUTOR,
                null, null)) {
            while (c != null && c.moveToNext()) {
                JSObject o = new JSObject();
                o.put("id", c.getLong(0));
                o.put("name", c.getString(1));
                o.put("account", c.getString(2));
                o.put("google", "com.google".equals(c.getString(3)));
                o.put("primary", c.getInt(4) == 1);
                list.put(o);
            }
        } catch (SecurityException e) {
            call.reject("the calendar permission isn't granted", "DENIED");
            return;
        }
        JSObject r = new JSObject();
        r.put("calendars", list);
        call.resolve(r);
    }

    /**
     * A new event: {calendarId, title, description, start (ms), minutes (length), rrule, alert
     * (minutes before; -1 none), busy}. A repeating event takes a DURATION instead of an end time,
     * as the provider requires.
     */
    @PluginMethod
    public void insert(PluginCall call) {
        if (!allowed(call)) return;
        long start = number(call, "start");
        if (start < 946_684_800_000L) { // before 2000: a number that didn't come through, never a real reminder
            call.reject("no start time");
            return;
        }
        int minutes = Math.max(0, call.getInt("minutes", 0));
        String rrule = call.getString("rrule", "");
        ContentValues v = new ContentValues();
        v.put(Events.CALENDAR_ID, number(call, "calendarId"));
        v.put(Events.TITLE, call.getString("title", "בינה"));
        v.put(Events.DESCRIPTION, call.getString("description", ""));
        v.put(Events.DTSTART, start);
        if (rrule.isEmpty()) {
            v.put(Events.DTEND, start + minutes * 60_000L);
        } else {
            v.put(Events.RRULE, rrule);
            v.put(Events.DURATION, "PT" + minutes + "M");
        }
        v.put(Events.EVENT_TIMEZONE, TimeZone.getDefault().getID());
        v.put(Events.AVAILABILITY, call.getBoolean("busy", false) ? Events.AVAILABILITY_BUSY : Events.AVAILABILITY_FREE);
        int alert = call.getInt("alert", 0);
        v.put(Events.HAS_ALARM, alert >= 0 ? 1 : 0);
        ContentResolver cr = getContext().getContentResolver();
        try {
            Uri uri = cr.insert(Events.CONTENT_URI, v);
            if (uri == null) {
                call.reject("the calendar didn't take the event");
                return;
            }
            long id = ContentUris.parseId(uri);
            if (alert >= 0) {
                ContentValues r = new ContentValues();
                r.put(Reminders.EVENT_ID, id);
                r.put(Reminders.MINUTES, alert);
                r.put(Reminders.METHOD, Reminders.METHOD_ALERT);
                cr.insert(Reminders.CONTENT_URI, r);
            }
            JSObject out = new JSObject();
            out.put("id", id);
            out.put("start", start); // what was stored: the app checks it against what it sent
            call.resolve(out);
        } catch (SecurityException | IllegalArgumentException e) {
            call.reject("couldn't add the event: " + e.getMessage());
        }
    }

    /** Edit the event corresponding to an upcoming item in Bina. */
    @PluginMethod
    public void update(PluginCall call) {
        if (!allowed(call)) return;
        long id = number(call, "id");
        long start = number(call, "start");
        long calendarId = number(call, "calendarId");
        if (id < 1 || calendarId < 1 || start < 946_684_800_000L) {
            call.reject("invalid event or start");
            return;
        }
        ContentValues v = new ContentValues();
        v.put(Events.TITLE, call.getString("title", "בינה"));
        v.put(Events.DTSTART, start);
        if (!call.getBoolean("repeating", false)) {
            v.put(Events.DTEND, start + Math.max(0, call.getInt("minutes", 0)) * 60_000L);
        }
        try {
            int changed = getContext().getContentResolver().update(ContentUris.withAppendedId(Events.CONTENT_URI, id), v,
                Events.CALENDAR_ID + " = ? AND " + Events.DESCRIPTION + " = ?",
                new String[]{Long.toString(calendarId), BINA_EVENT_DESCRIPTION});
            if (changed == 1) call.resolve();
            else call.reject("the Bina event is no longer in this calendar");
        } catch (SecurityException | IllegalArgumentException e) {
            call.reject("couldn't update the calendar event");
        }
    }

    /** Delete one event Bina added (a repeating one: the whole series). */
    @PluginMethod
    public void remove(PluginCall call) {
        if (!allowed(call)) return;
        long id = number(call, "id");
        try {
            int n = getContext().getContentResolver().delete(ContentUris.withAppendedId(Events.CONTENT_URI, id), null, null);
            JSObject out = new JSObject();
            out.put("removed", n);
            call.resolve(out);
        } catch (SecurityException e) {
            call.reject("the calendar permission isn't granted", "DENIED");
        }
    }

    /** The occurrences between `from` and `to` (ms) in visible calendars: repeating events expanded. */
    @PluginMethod
    public void events(PluginCall call) {
        if (!allowed(call)) return;
        long from = number(call, "from");
        long to = number(call, "to");
        Uri.Builder b = Instances.CONTENT_URI.buildUpon();
        ContentUris.appendId(b, from);
        ContentUris.appendId(b, to);
        String[] cols = { Instances.EVENT_ID, Instances.TITLE, Instances.BEGIN, Instances.END, Instances.ALL_DAY,
                          Instances.EVENT_LOCATION, Instances.CALENDAR_DISPLAY_NAME, Instances.DESCRIPTION };
        JSArray list = new JSArray();
        try (Cursor c = getContext().getContentResolver().query(b.build(), cols, Instances.VISIBLE + " = 1", null,
                Instances.BEGIN + " ASC")) {
            while (c != null && c.moveToNext() && list.length() < 800) {
                JSObject o = new JSObject();
                o.put("event", c.getLong(0));
                o.put("title", c.getString(1));
                o.put("begin", c.getLong(2));
                o.put("end", c.getLong(3));
                o.put("allDay", c.getInt(4) == 1);
                o.put("location", c.getString(5));
                o.put("calendar", c.getString(6));
                o.put("fromBina", BINA_EVENT_DESCRIPTION.equals(c.getString(7)));
                list.put(o);
            }
        } catch (SecurityException e) {
            call.reject("the calendar permission isn't granted", "DENIED");
            return;
        }
        JSObject r = new JSObject();
        r.put("events", list);
        call.resolve(r);
    }
}

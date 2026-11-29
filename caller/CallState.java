package io.github.phoneassistant.caller;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.SystemClock;
import android.telephony.TelephonyManager;

public final class CallState extends BroadcastReceiver {
    private static void muteDedicatedPhone(Context context) {
        if (!context.getSharedPreferences("config", 0).getBoolean("dedicated", false)) return;
        AudioManager audio = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
        audio.setMicrophoneMute(true);
    }

    @Override public void onReceive(Context context, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            muteDedicatedPhone(context);
            return;
        }
        if (!TelephonyManager.ACTION_PHONE_STATE_CHANGED.equals(intent.getAction())) return;
        muteDedicatedPhone(context);
        String state = intent.getStringExtra(TelephonyManager.EXTRA_STATE);
        if (state == null) return;
        SharedPreferences data = context.getSharedPreferences("call", 0);
        String previous = data.getString("state", "");
        String number = data.getString("number", "");
        if (TelephonyManager.EXTRA_STATE_IDLE.equals(state) ||
            (TelephonyManager.EXTRA_STATE_RINGING.equals(state) && !state.equals(previous))) number = "";
        // 두 권한이 있으면 번호가 없는 방송도 온다. 같은 수신의 번호를 지우지 않는다.
        if (TelephonyManager.EXTRA_STATE_RINGING.equals(state) && intent.hasExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)) {
            String incoming = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER);
            if (incoming != null && !incoming.isEmpty()) number = incoming;
        }
        data.edit().putString("state", state).putString("number", number)
            .putLong("at", SystemClock.elapsedRealtime()).commit();
    }

    public static final class Activate extends Activity {
        @Override public void onCreate(Bundle state) { super.onCreate(state); muteDedicatedPhone(this); finish(); }
    }

    public static final class StateProvider extends ContentProvider {
        @Override public boolean onCreate() { muteDedicatedPhone(getContext()); return true; }
        @Override public Bundle call(String method, String arg, Bundle extras) {
            if (Binder.getCallingUid() != 2000 || !("microphone".equals(method) || "dedicated".equals(method)))
                throw new SecurityException("등록된 ADB 마이크 제어만 허용합니다.");
            if (arg != null && !"true".equals(arg) && !"false".equals(arg))
                throw new IllegalArgumentException("음소거 값이 올바르지 않습니다.");
            // shell에는 MODIFY_AUDIO_SETTINGS가 없어 이 앱의 정상 선언으로 처리한다.
            long identity = Binder.clearCallingIdentity();
            try {
                AudioManager audio = (AudioManager) getContext().getSystemService(Context.AUDIO_SERVICE);
                Bundle result = new Bundle();
                result.putBoolean("previous", audio.isMicrophoneMute());
                if ("dedicated".equals(method)) {
                    if (arg == null) throw new IllegalArgumentException("전용폰 설정값이 필요합니다.");
                    getContext().getSharedPreferences("config", 0).edit().putBoolean("dedicated", Boolean.parseBoolean(arg)).commit();
                }
                if (arg != null) audio.setMicrophoneMute(Boolean.parseBoolean(arg));
                result.putBoolean("muted", audio.isMicrophoneMute());
                return result;
            } finally {
                Binder.restoreCallingIdentity(identity);
            }
        }
        @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String sort) {
            if (Binder.getCallingUid() != 2000 || !"/state".equals(uri.getPath()))
                throw new SecurityException("등록된 ADB 조회만 허용합니다.");
            SharedPreferences data = getContext().getSharedPreferences("call", 0);
            MatrixCursor cursor = new MatrixCursor(new String[]{"state", "number", "age_ms"});
            cursor.addRow(new Object[]{data.getString("state", ""), data.getString("number", ""),
                SystemClock.elapsedRealtime() - data.getLong("at", 0)});
            return cursor;
        }
        @Override public String getType(Uri uri) { return "vnd.android.cursor.item/vnd.phoneassistant.callstate"; }
        @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
        @Override public int update(Uri uri, ContentValues values, String selection, String[] args) { throw new UnsupportedOperationException(); }
        @Override public int delete(Uri uri, String selection, String[] args) { throw new UnsupportedOperationException(); }
    }
}

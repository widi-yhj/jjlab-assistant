// 승인된 ADB shell의 연락처를 JSON으로 읽고 지정한 연락처만 로컬에 추가한다.
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.IBinder;
import android.provider.ContactsContract;
import android.util.Base64;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public final class ContactsBridge {
    private static final String ORIGIN = "vnd.android.cursor.item/vnd.phoneassistant.phone.origin";
    private static final String GROUP = "vnd.android.cursor.item/group_membership";
    private static final Uri CONTACTS = ContactsContract.Contacts.CONTENT_URI;
    private static final Uri DATA = ContactsContract.Data.CONTENT_URI;
    private static final Uri RAW = ContactsContract.RawContacts.CONTENT_URI;
    private static final Uri GROUPS = ContactsContract.Groups.CONTENT_URI;

    private static final class Provider implements AutoCloseable {
        final Object manager, provider, attribution;
        final IBinder token = new Binder();
        Provider() throws Exception {
            if (android.os.Process.myUid() != 2000) throw new SecurityException("승인된 ADB shell만 지원");
            // Android content 명령과 같은 외부 제공자 경로 및 실제 shell UID를 쓴다.
            manager = Class.forName("android.app.ActivityManager").getMethod("getService").invoke(null);
            Object holder = Class.forName("android.app.IActivityManager").getMethod("getContentProviderExternal",
                String.class, int.class, IBinder.class, String.class).invoke(manager, ContactsContract.AUTHORITY, 0, token, "*cmd*");
            provider = holder.getClass().getField("provider").get(holder);
            if (android.os.Build.VERSION.SDK_INT >= 31) {
                Class<?> builder = Class.forName("android.content.AttributionSource$Builder");
                Object value = builder.getConstructor(int.class).newInstance(android.os.Process.myUid());
                builder.getMethod("setPackageName", String.class).invoke(value, "com.android.shell");
                attribution = builder.getMethod("build").invoke(value);
            } else attribution = null;
        }
        Object call(String name, Object... args) throws Exception {
            Object[] head = attribution == null ? new Object[]{"com.android.shell", null} : new Object[]{attribution};
            Object[] all = new Object[head.length + args.length];
            System.arraycopy(head, 0, all, 0, head.length); System.arraycopy(args, 0, all, head.length, args.length);
            for (java.lang.reflect.Method method : Class.forName("android.content.IContentProvider").getMethods()) {
                if (method.getName().equals(name) && method.getParameterCount() == all.length) return method.invoke(provider, all);
            }
            throw new NoSuchMethodException(name);
        }
        Cursor query(Uri uri, String[] columns, String selection, String[] args, String sort) throws Exception {
            Bundle query = new Bundle();
            if (selection != null) query.putString(ContentResolver.QUERY_ARG_SQL_SELECTION, selection);
            if (args != null) query.putStringArray(ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS, args);
            if (sort != null) query.putString(ContentResolver.QUERY_ARG_SQL_SORT_ORDER, sort);
            return (Cursor) call("query", uri, columns, query, null);
        }
        Uri insert(Uri uri, ContentValues values) throws Exception { return (Uri) call("insert", uri, values, new Bundle()); }
        void applyBatch(String authority, ArrayList<ContentProviderOperation> ops) throws Exception { call("applyBatch", authority, ops); }
        public void close() throws Exception {
            Class.forName("android.app.IActivityManager").getMethod("removeContentProviderExternalAsUser",
                String.class, IBinder.class, int.class).invoke(manager, ContactsContract.AUTHORITY, token, 0);
        }
    }

    private static JSONObject row(Cursor c) throws Exception {
        JSONObject out = new JSONObject();
        for (int i = 0; i < c.getColumnCount(); i++) {
            if (c.isNull(i)) continue;
            Object value;
            switch (c.getType(i)) {
                case Cursor.FIELD_TYPE_BLOB:
                    value = new JSONObject().put("base64", Base64.encodeToString(c.getBlob(i), Base64.NO_WRAP)); break;
                case Cursor.FIELD_TYPE_INTEGER: value = c.getLong(i); break;
                case Cursor.FIELD_TYPE_FLOAT: value = c.getDouble(i); break;
                default: value = c.getString(i);
            }
            out.put(c.getColumnName(i), value);
        }
        return out;
    }

    private static JSONObject export(Provider resolver) throws Exception {
        JSONArray contacts = new JSONArray();
        Map<Long, JSONObject> byId = new LinkedHashMap<>();
        try (Cursor c = resolver.query(CONTACTS, new String[]{"_id", "lookup", "display_name", "starred"}, null, null, "_id")) {
            while (c.moveToNext()) {
                JSONObject item = row(c).put("rows", new JSONArray());
                byId.put(c.getLong(0), item); contacts.put(item);
            }
        }
        Map<String, String> groups = new HashMap<>();
        try (Cursor c = resolver.query(GROUPS, new String[]{"_id", "title"}, "deleted=0", null, null)) {
            while (c.moveToNext()) groups.put(c.getString(0), c.getString(1));
        }
        ArrayList<String> columns = new ArrayList<>(Arrays.asList("contact_id", "mimetype", "is_primary", "is_super_primary"));
        for (int i = 1; i <= 15; i++) columns.add("data" + i);
        try (Cursor c = resolver.query(DATA, columns.toArray(new String[0]), null, null, "contact_id,_id")) {
            while (c.moveToNext()) {
                JSONObject contact = byId.get(c.getLong(0));
                if (contact == null) continue;
                JSONObject item = row(c); item.remove("contact_id");
                if (GROUP.equals(item.optString("mimetype"))) {
                    String title = groups.get(item.optString("data1"));
                    if (title == null) throw new IllegalStateException("연락처 그룹 참조를 찾지 못함");
                    item.put("group_title", title);
                }
                contact.getJSONArray("rows").put(item);
            }
        }
        return new JSONObject().put("schema", 1).put("contacts", contacts);
    }

    private static int importContacts(Provider resolver, JSONObject plan) throws Exception {
        if (plan.getInt("schema") != 1) throw new IllegalArgumentException("연락처 형식 불일치");
        Set<String> existing = new HashSet<>();
        try (Cursor c = resolver.query(DATA, new String[]{"data1"}, "mimetype=?", new String[]{ORIGIN}, null)) {
            while (c.moveToNext()) existing.add(c.getString(0));
        }
        Map<String, Long> groups = new HashMap<>();
        try (Cursor c = resolver.query(GROUPS, new String[]{"_id", "title"}, "deleted=0 AND account_type IS NULL AND account_name IS NULL", null, null)) {
            while (c.moveToNext()) groups.put(c.getString(1), c.getLong(0));
        }
        int added = 0;
        JSONArray contacts = plan.getJSONArray("contacts");
        for (int n = 0; n < contacts.length(); n++) {
            JSONObject contact = contacts.getJSONObject(n);
            String origin = contact.getString("origin");
            if (!origin.matches("s21:[a-f0-9]{64}")) throw new IllegalArgumentException("출처 식별자 오류");
            if (existing.contains(origin)) continue;
            ArrayList<ContentProviderOperation> ops = new ArrayList<>();
            ops.add(ContentProviderOperation.newInsert(RAW)
                .withValue("account_name", null).withValue("account_type", null)
                .withValue("starred", contact.optInt("starred", 0)).build());
            JSONArray rows = contact.getJSONArray("rows");
            for (int r = 0; r < rows.length(); r++) {
                JSONObject item = rows.getJSONObject(r);
                String mime = item.getString("mimetype");
                if (ORIGIN.equals(mime)) continue;
                ContentValues values = new ContentValues(); values.put("mimetype", mime);
                for (Iterator<String> it = item.keys(); it.hasNext();) {
                    String key = it.next();
                    if (!key.matches("data(?:[1-9]|1[0-5])|is_primary|is_super_primary")) continue;
                    Object value = item.get(key);
                    if (value instanceof JSONObject) values.put(key, Base64.decode(((JSONObject)value).getString("base64"), Base64.DEFAULT));
                    else if (value instanceof Number) values.put(key, ((Number)value).longValue());
                    else if (value instanceof String) values.put(key, (String)value);
                }
                if (GROUP.equals(mime)) {
                    String title = item.getString("group_title");
                    if (!groups.containsKey(title)) {
                        ContentValues group = new ContentValues(); group.put("title", title); group.put("group_visible", 1);
                        group.putNull("account_name"); group.putNull("account_type");
                        groups.put(title, ContentUris.parseId(resolver.insert(GROUPS, group)));
                    }
                    values.put("data1", groups.get(title));
                }
                ops.add(ContentProviderOperation.newInsert(DATA).withValues(values).withValueBackReference("raw_contact_id", 0).build());
            }
            ops.add(ContentProviderOperation.newInsert(DATA).withValue("mimetype", ORIGIN)
                .withValue("data1", origin).withValueBackReference("raw_contact_id", 0).build());
            resolver.applyBatch(ContactsContract.AUTHORITY, ops);
            existing.add(origin); added++;
        }
        return added;
    }

    public static void main(String[] args) {
        try (Provider resolver = new Provider()) {
            if (args.length == 1 && args[0].equals("export")) System.out.println(export(resolver));
            else if (args.length == 1 && args[0].equals("import")) {
                // ADB exec-out은 입력 EOF를 전달하지 않으므로 JSON 한 줄로 끝을 구분한다.
                String input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8)).readLine();
                System.out.println(new JSONObject().put("added", importContacts(resolver,
                    new JSONObject(input))));
            } else throw new IllegalArgumentException("export 또는 import 필요");
        } catch (Throwable error) {
            while (error instanceof java.lang.reflect.InvocationTargetException && error.getCause() != null) error = error.getCause();
            // 연락처 본문이 예외 메시지에 섞이지 않도록 형식만 출력한다.
            System.err.println(error.getClass().getName());
            if (args.length == 1 && args[0].equals("export")) {
                System.err.println(error.getMessage());
                for (StackTraceElement frame : error.getStackTrace()) System.err.println(frame);
            }
            System.exit(1);
        }
        System.exit(0);
    }
}

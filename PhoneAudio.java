// 승인된 ADB shell에서 전용폰 통화 음성을 인증된 USB 연결로만 전달한다.
import android.app.Application;
import android.content.Context;
import android.content.ContextWrapper;
import android.media.*;
import android.os.Looper;
import android.os.SystemClock;
import java.io.*;
import java.lang.reflect.Field;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.concurrent.atomic.AtomicBoolean;

public final class PhoneAudio {
    private static final int RATE = 16000;
    private static final int FRAME = 640;

    private static final class ShellContext35 extends ContextWrapper {
        ShellContext35(Context base) { super(base); }
        public String getPackageName() { return "com.android.shell"; }
        public String getOpPackageName() { return "com.android.shell"; }
        public Context getApplicationContext() { return this; }
        public android.content.AttributionSource getAttributionSource() {
            return new android.content.AttributionSource.Builder(android.os.Process.myUid())
                .setPackageName("com.android.shell").build();
        }
    }

    private static void field(Class<?> type, Object owner, String name, Object value) throws Exception {
        Field f = type.getDeclaredField(name);
        f.setAccessible(true);
        f.set(owner, value);
    }

    private static Context shellContext() throws Exception {
        int sdk = android.os.Build.VERSION.SDK_INT;
        if (android.os.Process.myUid() != 2000 || (sdk != 30 && sdk != 35))
            throw new IllegalStateException("이 연결은 승인된 Android 11·15 shell만 지원합니다.");
        Looper.prepareMainLooper();
        Class<?> type = Class.forName("android.app.ActivityThread");
        Object thread = type.getDeclaredMethod("systemMain").invoke(null);
        Context system = (Context) type.getDeclaredMethod("getSystemContext").invoke(thread);
        if (system.getPackageManager().getPackageUid("com.android.shell", 0) != android.os.Process.myUid())
            throw new SecurityException("실행 UID와 shell 패키지가 일치하지 않음");
        Context context = sdk == 35 ? new ShellContext35(system) : new ContextWrapper(system) {
            public String getPackageName() { return "com.android.shell"; }
            public String getOpPackageName() { return "com.android.shell"; }
            public Context getApplicationContext() { return this; }
        };
        Application app = new Application();
        field(ContextWrapper.class, app, "mBase", context);
        field(type, thread, "mInitialApplication", app);
        return context;
    }

    public static void main(String[] args) throws Exception {
        try {
            run(args);
            System.exit(0);
        } catch (Throwable error) {
            System.err.println(error.getClass().getSimpleName() + ": " + error.getMessage());
            System.exit(1);
        }
    }

    private static void run(String[] args) throws Exception {
        Context context = shellContext();
        AudioManager audio = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
        AudioDeviceInfo telephony = null;
        for (AudioDeviceInfo device : audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
            if (device.getType() == AudioDeviceInfo.TYPE_TELEPHONY) telephony = device;
        }
        System.err.println("TELEPHONY=" + (telephony != null) + " mode=" + audio.getMode());
        if (args.length == 1 && args[0].equals("check")) {
            if (android.os.Build.VERSION.SDK_INT >= 35) createRecord(context).release();
            System.err.println("CAPTURE_READY=true");
            return;
        }
        boolean prepared = args.length == 2 && args[0].equals("prepare");
        int maxSeconds = args.length == 0 ? 600 : Integer.parseInt(args[prepared ? 1 : 0]);
        if ((!prepared && args.length > 1) || maxSeconds < 0 || maxSeconds > 600)
            throw new IllegalArgumentException("지원하지 않는 통화 시간 제한");
        if (prepared && audio.getMode() != AudioManager.MODE_NORMAL && audio.getMode() != AudioManager.MODE_RINGTONE)
            throw new IllegalStateException("사전 준비는 대기 또는 수신 벨 상태에서만 가능합니다.");
        if (telephony == null || (!prepared && audio.getMode() != AudioManager.MODE_IN_CALL))
            throw new IllegalStateException("활성 이동통신 통화가 필요합니다.");
        String token = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.US_ASCII)).readLine();
        if (token == null || !token.matches("[0-9a-f]{64}")) throw new IllegalArgumentException("일회용 인증값 없음");
        byte[] expected = token.getBytes(StandardCharsets.US_ASCII);
        try (ServerSocket server = new ServerSocket()) {
            server.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), 18745));
            server.setSoTimeout(20000);
            System.err.println("READY");
            try (Socket socket = server.accept()) {
                socket.setTcpNoDelay(true);
                socket.setSoTimeout(5000);
                DataInputStream input = new DataInputStream(socket.getInputStream());
                byte[] received = new byte[64];
                input.readFully(received);
                if (!MessageDigest.isEqual(expected, received)) throw new SecurityException("인증 실패");
                if (prepared) {
                    socket.getOutputStream().write("PREPARED\n".getBytes(StandardCharsets.US_ASCII));
                    socket.setSoTimeout(90000);
                    if (input.readUnsignedByte() != 1) throw new IOException("음성 시작 신호 오류");
                    // 전화 응답이 감지된 직후에는 Android 오디오 모드가 아직 벨 상태일 수 있다.
                    long modeDeadline = SystemClock.elapsedRealtime() + 1500;
                    int mode = audio.getMode();
                    while ((mode == AudioManager.MODE_RINGTONE || mode == AudioManager.MODE_NORMAL)
                            && SystemClock.elapsedRealtime() < modeDeadline) {
                        SystemClock.sleep(25);
                        mode = audio.getMode();
                    }
                    if (mode != AudioManager.MODE_IN_CALL)
                        throw new IllegalStateException("전화 응답 뒤 통화 오디오 모드 전환 실패: " + mode);
                }
                socket.setSoTimeout(15000);
                bridge(context, audio, telephony, socket, input, maxSeconds);
            }
        }
    }

    private static AudioRecord createRecord(Context context) {
        AudioFormat captureFormat = new AudioFormat.Builder().setSampleRate(RATE)
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_IN_MONO).build();
        AudioRecord.Builder builder = new AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_DOWNLINK)
            .setAudioFormat(captureFormat).setBufferSizeInBytes(Math.max(FRAME * 4,
                AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)));
        // Android 15 녹음 요청에는 실제 shell 실행 주체의 출처 정보가 필요하다.
        if (android.os.Build.VERSION.SDK_INT >= 35) builder.setContext(context);
        return builder.build();
    }

    private static void bridge(Context context, AudioManager audio, AudioDeviceInfo telephony, Socket socket, DataInputStream input, int maxSeconds) throws Exception {
        AudioFormat playbackFormat = new AudioFormat.Builder().setSampleRate(RATE)
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build();
        AudioRecord record = createRecord(context);
        AudioTrack track = null;
        boolean oldMute = audio.isMicrophoneMute();
        AtomicBoolean running = new AtomicBoolean(true);
        Thread capture = null;
        try {
            track = new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(playbackFormat).setTransferMode(AudioTrack.MODE_STREAM)
                .setBufferSizeInBytes(Math.max(FRAME * 2, AudioTrack.getMinBufferSize(RATE,
                    AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT))).build();
            if (!track.setPreferredDevice(telephony)) throw new IllegalStateException("통화 출력 경로 거부");
            audio.setMicrophoneMute(true);
            System.err.println("MIC_MUTED=" + audio.isMicrophoneMute());
            record.startRecording();
            track.play();
            OutputStream output = socket.getOutputStream();
            output.write("PCM16/16000/1\n".getBytes(StandardCharsets.US_ASCII));
            capture = new Thread(() -> {
                byte[] pcm = new byte[FRAME];
                try {
                    while (running.get()) {
                        int count = record.read(pcm, 0, pcm.length, AudioRecord.READ_BLOCKING);
                        if (count <= 0) throw new IOException("음성 입력 실패 " + count);
                        output.write(pcm, 0, count);
                    }
                } catch (Exception error) {
                    System.err.println("CAPTURE_STOP=" + error.getClass().getSimpleName());
                    try { socket.close(); } catch (IOException ignored) { }
                }
            }, "phone-downlink");
            capture.start();
            byte[] pcm = new byte[FRAME];
            int frames = 0;
            long deadline = maxSeconds == 0 ? Long.MAX_VALUE : System.nanoTime() + (maxSeconds + 60L) * 1_000_000_000L;
            while (System.nanoTime() < deadline) {
                input.readFully(pcm);
                int offset = 0;
                while (offset < pcm.length) {
                    int count = track.write(pcm, offset, pcm.length - offset, AudioTrack.WRITE_BLOCKING);
                    if (count <= 0) throw new IOException("음성 출력 실패 " + count);
                    offset += count;
                }
                if (++frames == 10) {
                    AudioDeviceInfo routed = track.getRoutedDevice();
                    System.err.println("ROUTED=" + (routed == null ? -1 : routed.getType()));
                    if (routed == null || routed.getType() != AudioDeviceInfo.TYPE_TELEPHONY)
                        throw new IllegalStateException("이동통신 출력으로 연결되지 않음");
                }
            }
        } finally {
            running.set(false);
            record.release();
            if (track != null) track.release();
            audio.setMicrophoneMute(oldMute);
            if (capture != null) capture.join(2000);
            System.err.println("RESTORED_MIC=" + audio.isMicrophoneMute());
        }
    }
}

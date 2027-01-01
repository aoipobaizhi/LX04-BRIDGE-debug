"""Exercise the real Android video server on a disposable JVM loopback port (JDK 11+)."""
from pathlib import Path
import subprocess
import tempfile

SRC = Path(__file__).resolve().parents[1] / "app/src/main/java/com/lx04/pcbridge"
CLOCK = """package android.os;
public class SystemClock {
    public static long elapsedRealtime() { return System.nanoTime() / 1000000L; }
}"""
CHECK = """package com.lx04.pcbridge;
import java.io.*;
import java.net.*;
import java.util.concurrent.*;

final class BridgeService {
    static final BridgeService STATE = new BridgeService();
    boolean clientConnected = true, screenMirror = true, virtualDesktop;
}

final class WifiPairServer {
    static final WifiPairServer INSTANCE = new WifiPairServer();
    volatile boolean paired = true;
    boolean acceptPeer(Socket s) { return paired && s.getInetAddress().isLoopbackAddress(); }
}

public class VideoCheck {
    static final BlockingQueue<Integer> seen = new LinkedBlockingQueue<>();
    static final TcpVideoServer server = new TcpVideoServer((data,format) -> seen.add((data[0] & 255) + 256 * format));
    static Socket connect() throws Exception {
        java.lang.reflect.Field field = TcpVideoServer.class.getDeclaredField("server");
        field.setAccessible(true);
        for (int i=0; i<150; ++i) {
            synchronized (server) {
                ServerSocket ss = (ServerSocket)field.get(server);
                if (ss != null && ss.isBound()) {
                    Socket s = new Socket("127.0.0.1", ss.getLocalPort());
                    s.setSoTimeout(1500);
                    return s;
                }
            }
            Thread.sleep(10);
        }
        throw new AssertionError("no listener");
    }
    static void frame(Socket s, int seq) throws Exception {
        int format = seq % 4;
        byte[] data = new byte[format != 0 ? 12 : 128];
        data[0] = (byte)seq;
        s.getOutputStream().write(Protocol.encode(Protocol.VIDEO,(byte)format,seq,0,data));
        Protocol.Frame reply = Protocol.readFrame(s.getInputStream());
        if (reply == null || reply.type != Protocol.VIDEO_ACK || reply.seq != seq ||
                !Integer.valueOf(seq + 256 * format).equals(seen.poll(1, TimeUnit.SECONDS))) throw new AssertionError(seq);
    }
    static void closed(Socket s) throws Exception {
        try {
            if (s.getInputStream().read() != -1) throw new AssertionError("still readable");
        } catch (SocketException reset) { }
    }
    public static void main(String[] args) throws Exception {
        server.start();
        try (Socket old = connect()) {
            frame(old, 1);
            try (Socket replacement = connect()) {
                frame(replacement, 2);
                closed(old);
                WifiPairServer.INSTANCE.paired = false;
                try (Socket rejected = connect()) { closed(rejected); }
                WifiPairServer.INSTANCE.paired = true;
                frame(replacement, 3);
                replacement.getOutputStream().write(new byte[]{76,88,66});
                try (Socket latest = connect()) {
                    frame(latest, 4);
                    closed(replacement);
                    frame(latest, 5);
                    server.stop();
                    closed(latest);
                }
            }
            server.start();
            try (Socket fresh = connect()) { frame(fresh, 6); }
            System.out.println("PASS: idle, rejected peer, partial frame, ACK, stop and restart");
        } finally { server.stop(); }
    }
}
"""


def main():
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "SystemClock.java").write_text(CLOCK, encoding="utf8")
        (work / "VideoCheck.java").write_text(CHECK, encoding="utf8")
        for name in ("Protocol.java", "TcpVideoServer.java"):
            code = (SRC / name).read_text(encoding="utf-8-sig")
            code = code.replace('"0.0.0.0"), Protocol.VIDEO_PORT', '"127.0.0.1"), 0')
            if name == "TcpVideoServer.java":
                assert '"127.0.0.1"), 0' in code
            (work / name).write_text(code, encoding="utf8")
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-d", ".",
                        *[p.name for p in work.glob("*.java")]], cwd=work, check=True)
        subprocess.run(["java", "-cp", ".", "com.lx04.pcbridge.VideoCheck"],
                       cwd=work, timeout=20, check=True)


if __name__ == "__main__":
    main()

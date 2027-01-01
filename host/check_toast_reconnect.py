"""Exercise the Android notification channel on a throwaway JVM loopback port."""
from pathlib import Path
import subprocess
import tempfile

from check_video_reconnect import CLOCK, SRC


JSON = """package org.json;
public class JSONObject {
    private final String raw;
    public JSONObject(String raw) { this.raw = raw; }
    public String toString() { return raw; }
}"""
CHECK = r"""package com.lx04.pcbridge;

import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import org.json.JSONObject;

final class WifiPairServer {
    static final WifiPairServer INSTANCE = new WifiPairServer();
    volatile boolean paired = true;
    boolean acceptPeer(Socket s) { return paired && s.getInetAddress().isLoopbackAddress(); }
}

public class ToastCheck {
    static final BlockingQueue<String> controls = new LinkedBlockingQueue<>();
    static final TcpToastServer server = new TcpToastServer(json -> controls.add(json.toString()));
    static Socket connect() throws Exception {
        java.lang.reflect.Field field = TcpToastServer.class.getDeclaredField("server");
        field.setAccessible(true);
        for (int i=0; i<150; ++i) {
            ServerSocket ss;
            synchronized (server) { ss = (ServerSocket)field.get(server); }
            if (ss != null && ss.isBound() && !ss.isClosed()) {
                Socket socket = new Socket("127.0.0.1", ss.getLocalPort());
                socket.setSoTimeout(1500);
                return socket;
            }
            Thread.sleep(10);
        }
        throw new AssertionError("toast server did not start");
    }
    static void ping(Socket socket, int seq) throws Exception {
        socket.getOutputStream().write(Protocol.encode(Protocol.PING, (byte)0, seq, 0, null));
        Protocol.Frame reply = Protocol.readFrame(socket.getInputStream());
        if (reply == null || reply.type != Protocol.PONG || reply.seq != seq ||
                reply.payloadLength != 0 || !server.connected()) throw new AssertionError("ping " + seq);
    }
    static void exchange(Socket socket, int seq) throws Exception {
        ping(socket, seq);
        String text = "{\"cmd\":\"toast_overlay\",\"title\":\"测试" + seq + "\"}";
        byte[] request = Protocol.encode(Protocol.CONTROL, (byte)0, seq, 0,
                text.getBytes(StandardCharsets.UTF_8));
        socket.getOutputStream().write(request);
        if (!text.equals(controls.poll(1, TimeUnit.SECONDS))) throw new AssertionError("control " + seq);
        String event = "{\"cmd\":\"toast_ack\",\"id\":" + seq + "}";
        if (!server.sendEvent(new JSONObject(event))) throw new AssertionError("enqueue " + seq);
        Protocol.Frame ack = Protocol.readFrame(socket.getInputStream());
        if (ack == null || ack.type != Protocol.EVENT ||
                !event.equals(new String(ack.payload, StandardCharsets.UTF_8)))
            throw new AssertionError("event " + seq);
    }
    static void closed(Socket socket) throws Exception {
        try {
            if (socket.getInputStream().read() != -1) throw new AssertionError("old connection still open");
        } catch (SocketException reset) { }
    }
    public static void main(String[] args) throws Exception {
        server.start();
        try (Socket old = connect()) {
            exchange(old, 1);
            try (Socket next = connect()) {
                exchange(next, 2);
                closed(old);
                WifiPairServer.INSTANCE.paired = false;
                try (Socket denied = connect()) { closed(denied); }
                WifiPairServer.INSTANCE.paired = true;
                exchange(next, 3);
                byte[] partial = Protocol.encode(Protocol.CONTROL, (byte)0, 4, 0,
                        "{\"cmd\":\"incomplete\"}".getBytes(StandardCharsets.UTF_8));
                next.getOutputStream().write(partial, 0, Protocol.HEADER_SIZE + 8);
                try (Socket replacement = connect()) {
                    exchange(replacement, 5);
                    closed(next);
                    replacement.getOutputStream().write(partial, 0, 3);
                    try (Socket last = connect()) {
                        exchange(last, 6);
                        closed(replacement);
                        server.stop();
                        closed(last);
                        if (server.connected() || server.sendEvent(new JSONObject("{}")))
                            throw new AssertionError("still accepting events after stop");
                    }
                }
            }
            server.start();
            try (Socket fresh = connect()) { exchange(fresh, 7); }
            if (!controls.isEmpty()) throw new AssertionError("incomplete control was dispatched");
            System.out.println("PASS: toast PING/PONG, CONTROL/EVENT, idle, rejected peer, partial body/header, stop/restart");
        } finally { server.stop(); }
    }
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="lx04-toast-") as folder:
        work = Path(folder)
        (work / "SystemClock.java").write_text(CLOCK, encoding="utf8")
        (work / "JSONObject.java").write_text(JSON, encoding="utf8")
        (work / "ToastCheck.java").write_text(CHECK, encoding="utf8")
        for name in ("Protocol.java", "TcpToastServer.java"):
            code = (SRC / name).read_text(encoding="utf-8-sig")
            if name == "TcpToastServer.java":
                code = code.replace('"0.0.0.0"), Protocol.TOAST_PORT', '"127.0.0.1"), 0')
                assert '"127.0.0.1"), 0' in code and "Protocol.TOAST_PORT" not in code
            (work / name).write_text(code, encoding="utf8")
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-d", ".",
                        *[p.name for p in work.glob("*.java")]], cwd=work, check=True)
        subprocess.run(["java", "-cp", ".", "com.lx04.pcbridge.ToastCheck"],
                       cwd=work, timeout=20, check=True)


if __name__ == "__main__":
    main()

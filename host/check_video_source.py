"""Check the PC sender and Android video receiver with synthetic frames and in-memory sockets."""
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import screen_mirror as mirror
from check_video_reconnect import CLOCK, SRC


def sender():
    class Encoder:
        def __init__(self, level, fmt):
            assert fmt in (1, 2, 3), "wire flags reached encoder"
            self.level, self.video_format = level, fmt

        def encode(self, data):
            return data

    seen = Queue()

    def send(payload, seq, *flags):
        device.note_ack(seq)
        seen.put((payload, flags, device._delivery_mode[0]))
        return True

    device = mirror.ScreenSender(send)
    assert device.tag_source is False
    monitor = mirror.Monitor("fake", 2, 800, 0, 800, 480, False)
    with patch.object(mirror, "list_monitors", return_value=[monitor]), \
            patch.object(device, "_capture_loop", return_value=None), \
            patch.dict(sys.modules, avc_stream=SimpleNamespace(Encoder=Encoder)):
        for tagged, extended, expected in ((False, False, 0), (False, True, 0),
                                           (True, False, 0x40), (True, True, 0x60)):
            device.tag_source = tagged
            try:
                assert device.start(monitor.key, extended=extended) is monitor
                device.tag_source = not tagged  # next negotiation cannot alter this generation
                for fmt in (0, 1, 2, 3, 0):
                    payload = bytes([fmt]) * 32
                    item = (payload, "test", fmt) if fmt else payload
                    with device._wake:
                        device._latest = item, mirror._clock()
                        device._wake.notify_all()
                    flags = (expected | fmt,) if expected or fmt else ()
                    assert seen.get(timeout=2) == (payload, flags, fmt)
                    assert not device.blocked_codecs and not device._pending
            finally:
                device.stop()


CHECK = r'''
package com.lx04.pcbridge;
import java.io.*;
import java.net.Socket;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.*;

final class BridgeService {
    static final BridgeService STATE = new BridgeService();
    boolean clientConnected = true, screenMirror = true, virtualDesktop;
}

final class WifiPairServer {
    static final WifiPairServer INSTANCE = new WifiPairServer();
    boolean acceptPeer(Socket s) { throw new AssertionError("network access"); }
}

public class SourceCheck {
    static final BridgeService state = BridgeService.STATE;
    static final List<Integer> seen = new ArrayList<>();
    static final TcpVideoServer server = new TcpVideoServer((data, fmt) -> {
        assert fmt >= 0 && fmt <= 3 : "wire flags reached decoder";
        seen.add((data[0] & 255) * 4 + fmt);
    });

    static final class MemorySocket extends Socket {
        final ByteArrayInputStream input;
        final ByteArrayOutputStream output = new ByteArrayOutputStream() {
            int countAcks;
            @Override public void flush() {
                assert !Thread.holdsLock(state) && !Thread.holdsLock(server) : "locked on ACK";
                switch (++countAcks) {
                    case 2: state.virtualDesktop = true; break;
                    case 4: state.virtualDesktop = false; break;
                    case 6: state.screenMirror = false; break;
                    case 7: state.screenMirror = true; state.clientConnected = false; break;
                    case 9: state.clientConnected = true; break;
                }
            }
        };
        MemorySocket(byte[] bytes) { input = new ByteArrayInputStream(bytes); }
        @Override public InputStream getInputStream() { return input; }
        @Override public OutputStream getOutputStream() { return output; }
        @Override public void setTcpNoDelay(boolean value) {}
        @Override public void setSoTimeout(int value) {}
        @Override public void setReceiveBufferSize(int value) {}
        @Override public void setSendBufferSize(int value) {}
    }

    static void set(String field, Object value) throws Exception {
        Field f = TcpVideoServer.class.getDeclaredField(field);
        f.setAccessible(true);
        f.set(server, value);
    }

    public static void main(String[] args) throws Exception {
        // Switch display as the ACK goes out. Stale frames must never reach the decoder.
        int[] flags = {0x40, 0x41, 0x62, 0x63, 0x43, 0x40, 0x41, 0, 0x42, 0x41, 3};
        ByteArrayOutputStream wire = new ByteArrayOutputStream();
        for (int i = 0; i < flags.length; i++) {
            byte[] data = new byte[32];
            data[0] = (byte) (i+1);
            wire.write(Protocol.encode(Protocol.VIDEO, (byte)flags[i], i+1, 0, data));
        }
        MemorySocket socket = new MemorySocket(wire.toByteArray());
        set("running", true);
        set("client", socket);
        Method handle = TcpVideoServer.class.getDeclaredMethod("handleClient", Socket.class);
        handle.setAccessible(true);
        handle.invoke(server, socket);
        ByteArrayInputStream replies = new ByteArrayInputStream(socket.output.toByteArray());
        for (int seq = 1; seq <= flags.length; seq++) {
            Protocol.Frame ack = Protocol.readFrame(replies);
            assert ack != null && ack.type == Protocol.VIDEO_ACK && ack.seq == seq : seq;
        }
        assert replies.available() == 0;
        assert seen.equals(Arrays.asList(4, 14, 23, 32, 38, 41, 47)) : seen;
    }
}
'''


def receiver():
    with tempfile.TemporaryDirectory(prefix="lx04-sources-") as folder:
        root = Path(folder)
        (root / "SystemClock.java").write_text(CLOCK, encoding="utf8")
        (root / "SourceCheck.java").write_text(CHECK, encoding="utf8")
        subprocess.run(["javac", "--release", "8", "-encoding", "UTF-8", "-d", ".",
                        "SystemClock.java", "SourceCheck.java", str(SRC / "Protocol.java"),
                        str(SRC / "TcpVideoServer.java")], cwd=root, check=True)
        subprocess.run(["java", "-ea", "-cp", ".", "com.lx04.pcbridge.SourceCheck"],
                       cwd=root, timeout=15, check=True)


if __name__ == "__main__":
    sender()
    receiver()
    print("PASS: frozen source, legacy frames, clean codec IDs, late-frame rejection, ACKs")

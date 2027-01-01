package com.lx04.pcbridge;

import android.os.SystemClock;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;

final class TcpVideoServer {
    private static final int VIDEO_SOURCE = 0x40;
    private static final int VIDEO_EXTENDED = 0x20;

    interface Callback {
        void onVideo(byte[] payload, int format);
    }

    private final Callback callback;
    private volatile boolean running;
    private ServerSocket server;
    private Thread acceptThread;
    private volatile Socket client;

    TcpVideoServer(Callback callback) {
        this.callback = callback;
    }

    synchronized void start() {
        if (running) {
            return;
        }
        running = true;
        acceptThread = new Thread(this::acceptLoop, "lx04-video");
        acceptThread.start();
    }

    synchronized void stop() {
        running = false;
        closeQuietly(client);
        client = null;
        closeQuietly(server);
        server = null;
        if (acceptThread != null) {
            acceptThread.interrupt();
            acceptThread = null;
        }
    }

    private void acceptLoop() {
        try (ServerSocket bound = new ServerSocket()) {
            synchronized (this) {
                if (acceptThread != Thread.currentThread()) return;
                bound.setReuseAddress(true);
                bound.bind(new java.net.InetSocketAddress(InetAddress.getByName("0.0.0.0"), Protocol.VIDEO_PORT), 1);
                server = bound;
            }
            while (!bound.isClosed()) {
                Socket socket = bound.accept();
                if (!WifiPairServer.INSTANCE.acceptPeer(socket)) {
                    closeQuietly(socket);
                    continue;
                }
                synchronized (this) {
                    if (server != bound) {
                        closeQuietly(socket);
                        return;
                    }
                    // An idle video socket can outlive a PC reboot. Keep accepting
                    // while a reader is blocked, then retire it on a paired reconnect.
                    closeQuietly(client);
                    client = socket;
                    Thread reader = new Thread(() -> handleClient(socket), "lx04-video-in");
                    reader.setDaemon(true);
                    reader.start();
                }
            }
        } catch (Exception ignored) {
        } finally {
            synchronized (this) {
                if (acceptThread == Thread.currentThread()) stop();
            }
        }
    }

    private void handleClient(Socket socket) {
        try {
            socket.setTcpNoDelay(true);
            socket.setSoTimeout(0);
            try {
                socket.setReceiveBufferSize(24 * 1024);
                socket.setSendBufferSize(8 * 1024);
            } catch (Exception ignored) {
            }
            InputStream in = socket.getInputStream();
            OutputStream out = socket.getOutputStream();
            byte[] header = new byte[Protocol.HEADER_SIZE];
            while (running && client == socket && !socket.isClosed()) {
                if (!readFully(in, header)) {
                    break;
                }
                Protocol.Frame frame = Protocol.decodeHeader(header);
                if (frame == null) {
                    break;
                }
                byte[] payload = new byte[frame.payloadLength];
                if (frame.payloadLength > 0 && !readFully(in, payload)) {
                    break;
                }
                int flags = frame.flags & 255;
                boolean tagged = (flags & VIDEO_SOURCE) != 0;
                boolean extended = (flags & VIDEO_EXTENDED) != 0;
                int format = tagged ? flags & ~(VIDEO_SOURCE | VIDEO_EXTENDED) : flags;
                if (frame.type != Protocol.VIDEO || format > 3 || payload.length < (format == 0 ? 24 : 5)) {
                    continue;
                }
                byte[] ack = Protocol.encode(Protocol.VIDEO_ACK, (byte) 0, frame.seq,
                        SystemClock.elapsedRealtime(), new byte[0]);
                out.write(ack);
                out.flush();
                // ACK even stale frames. Serialize tagged delivery with setDisplayMode's
                // decoder reset, without holding a server lock during the mode check.
                synchronized (tagged ? BridgeService.STATE : this) {
                    if (client != socket) break;
                    if (tagged && (!BridgeService.STATE.clientConnected || !BridgeService.STATE.screenMirror
                            || BridgeService.STATE.virtualDesktop != extended)) continue;
                    callback.onVideo(payload, format);
                }
            }
        } catch (Exception ignored) {
        } finally {
            synchronized (this) {
                if (client == socket) client = null;
            }
            closeQuietly(socket);
        }
    }

    private static boolean readFully(InputStream in, byte[] dest) throws Exception {
        int off = 0;
        while (off < dest.length) {
            int n = in.read(dest, off, dest.length - off);
            if (n < 0) {
                return false;
            }
            off += n;
        }
        return true;
    }

    private static void closeQuietly(Socket socket) {
        if (socket == null) {
            return;
        }
        try {
            socket.close();
        } catch (Exception ignored) {
        }
    }

    private static void closeQuietly(ServerSocket socket) {
        if (socket == null) {
            return;
        }
        try {
            socket.close();
        } catch (Exception ignored) {
        }
    }
}

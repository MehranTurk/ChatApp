"""ChatApp server.

Features:
- Line-based JSON protocol (shared with the client via protocol.py)
- Username registration + duplicate-name rejection
- Broadcast to everyone / private messages
- Join/leave announcements and live online-user list
- Safe disconnect handling, SO_REUSEADDR, clean shutdown on Ctrl+C
"""

import argparse
import logging
import signal
import socket
import sys
import threading
import time

import protocol
from protocol import LineReader, encode, valid_username

log = logging.getLogger("chatapp.server")

HANDSHAKE_TIMEOUT = 15.0   # seconds to wait for the first "join" message


class Client:
    """Represents one connected user."""

    def __init__(self, sock, addr):
        self.sock = sock
        self.addr = addr
        self.reader = LineReader(sock)
        self.username = None          # set after a successful join
        self.lock = threading.Lock()  # guards concurrent sends
        self.alive = True

    def send(self, obj):
        """Send one protocol message; returns False on failure."""
        if not self.alive:
            return False
        try:
            with self.lock:
                self.sock.sendall(encode(obj))
            return True
        except OSError as exc:
            log.debug("send to %s failed: %s", self.addr, exc)
            self.alive = False
            return False


class ChatServer:
    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.clients = {}                     # {Client: None} ordered dict
        self.by_name = {}                     # {username: Client}
        self.lock = threading.Lock()          # guards clients / by_name
        self._server_sock = None
        self._stop = threading.Event()

    # ---------- connection bookkeeping ----------

    def online_names(self):
        with self.lock:
            return sorted(self.by_name.keys())

    def all_clients(self):
        with self.lock:
            return list(self.clients.keys())

    def register(self, client, username):
        with self.lock:
            if username in self.by_name:
                return False
            self.clients[client] = None
            self.by_name[username] = client
            client.username = username
            return True

    def unregister(self, client):
        with self.lock:
            self.clients.pop(client, None)
            if client.username and self.by_name.get(client.username) is client:
                del self.by_name[client.username]
        client.alive = False

    # ---------- fan-out ----------

    def broadcast(self, obj, exclude=None):
        """Send a message to every connected client (thread-safe)."""
        dead = []
        for c in self.all_clients():
            if c is exclude:
                continue
            if not c.send(obj):
                dead.append(c)
        for c in dead:
            self.unregister(c)

    # ---------- per-client handler ----------

    def handle_client(self, sock, addr):
        client = Client(sock, addr)
        try:
            sock.settimeout(HANDSHAKE_TIMEOUT)
            hello = client.reader.read_json()
            if not hello or hello.get("type") != "join":
                client.send({"type": "error",
                             "reason": "expected a join message"})
                return
            username = str(hello.get("username", "")).strip()
            if not valid_username(username):
                client.send({"type": "error",
                             "reason": "invalid username "
                                       "(2-24 letters/digits/_-.)"})
                return
            if not self.register(client, username):
                client.send({"type": "error",
                             "reason": "username already taken"})
                return

            sock.settimeout(None)  # normal blocking mode from now on
            log.info("%s joined from %s", username, addr)
            client.send({"type": "welcome",
                         "you": username,
                         "online": self.online_names(),
                         "version": protocol.PROTOCOL_VERSION})
            self.broadcast({"type": "joined",
                            "who": username,
                            "online": self.online_names()},
                           exclude=client)

            while not self._stop.is_set():
                msg = client.reader.read_json()
                if msg is None:
                    break                      # connection closed
                if not msg:
                    continue                   # invalid payload, ignore
                self.dispatch(client, msg)
        except OSError as exc:
            log.debug("connection error from %s: %s", addr, exc)
        finally:
            self.disconnect(client)

    def dispatch(self, client, msg):
        mtype = msg.get("type")
        if mtype == "msg":
            text = str(msg.get("text", "")).strip()
            if not text:
                return
            text = text[:protocol.MAX_MESSAGE_CHARS]
            self.broadcast({"type": "msg", "from": client.username,
                            "text": text, "ts": time.time()})
        elif mtype == "pm":
            to = str(msg.get("to", "")).strip()
            text = str(msg.get("text", "")).strip()
            if not text:
                return
            text = text[:protocol.MAX_MESSAGE_CHARS]
            with self.lock:
                target = self.by_name.get(to)
            if target is None:
                client.send({"type": "error",
                             "reason": f"user '{to}' is not online"})
                return
            payload = {"type": "pm", "from": client.username,
                       "to": to, "text": text, "ts": time.time()}
            target.send(payload)
            client.send(payload)               # echo back to the sender
        elif mtype == "leave":
            self.disconnect(client, reason="bye")
        else:
            client.send({"type": "error", "reason": f"unknown type {mtype!r}"})

    def disconnect(self, client, reason=None):
        with self.lock:
            was_registered = (client.username is not None and
                              client in self.clients)
        self.unregister(client)
        try:
            client.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        finally:
            client.sock.close()
        if was_registered:
            log.info("%s left (%s)", client.username, reason or "disconnect")
            self.broadcast({"type": "left",
                            "who": client.username,
                            "online": self.online_names()})

    # ---------- main loop ----------

    def serve_forever(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(64)
        sock.settimeout(1.0)                   # periodic stop check
        self._server_sock = sock
        log.info("listening on %s:%d", self.host, self.port)
        threads = []
        while not self._stop.is_set():
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self.handle_client,
                                 args=(conn, addr), daemon=True)
            t.start()
            threads.append(t)
            threads = [x for x in threads if x.is_alive()]
        self.shutdown()

    def shutdown(self):
        self._stop.set()
        for c in self.all_clients():
            c.send({"type": "error", "reason": "server shutting down"})
            self.unregister(c)
            try:
                c.sock.close()
            except OSError:
                pass
        if self._server_sock:
            try:
                self._server_sock.close()
            except OSError:
                pass
        log.info("server stopped")


def main(argv=None):
    parser = argparse.ArgumentParser(description="ChatApp TCP server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=protocol.DEFAULT_PORT)
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    server = ChatServer(args.host, args.port)

    def stop(signum, _frame):
        log.info("received signal %s, stopping...", signum)
        server._stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, stop)
        except (ValueError, AttributeError):
            pass  # not on the main thread / unsupported platform

    try:
        server.serve_forever()
    except OSError as exc:
        log.error("failed to start: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

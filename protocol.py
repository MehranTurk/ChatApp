"""Shared ChatApp protocol.

Message format: each message is a single JSON line terminated by '\\n'.

Message types (client -> server):
    {"type": "join", "username": "..."}
    {"type": "msg",  "text": "..."}
    {"type": "pm",   "to": "...", "text": "..."}
    {"type": "leave"}

Message types (server -> client):
    {"type": "welcome", "you": "...", "online": [...], "version": N}
    {"type": "error",   "reason": "..."}          (then the server closes)
    {"type": "joined",  "who": "...", "online": [...]}
    {"type": "left",    "who": "...", "online": [...]}
    {"type": "msg",     "from": "...", "text": "...", "ts": epoch_seconds}
    {"type": "pm",      "from": "...", "to": "...", "text": "...", "ts": ...}
"""

import json
import re
import socket

PROTOCOL_VERSION = 1

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5500

MAX_MESSAGE_CHARS = 1000      # maximum length of a message body
MAX_USERNAME_CHARS = 24       # maximum length of a username
RECV_CHUNK = 65536            # bytes per socket recv call

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-\u0600-\u06FF]{2,24}$")


def valid_username(name):
    """Return True if the username is acceptable."""
    return isinstance(name, str) and bool(USERNAME_RE.match(name.strip()))


def encode(obj):
    """Serialize a dict into protocol bytes (one JSON line)."""
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")


class LineReader:
    """Line-based reader over a TCP socket.

    Protects against glued / partial messages that naive recv() parsing
    would corrupt.
    """

    def __init__(self, sock):
        self.sock = sock
        self._buf = b""

    def readline(self):
        """Return one full decoded line, or None when the peer closed."""
        while b"\n" not in self._buf:
            try:
                chunk = self.sock.recv(RECV_CHUNK)
            except OSError:
                return None
            if not chunk:          # peer closed the connection
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        try:
            return line.decode("utf-8")
        except UnicodeDecodeError:
            return ""              # caller treats invalid data as garbage

    def read_json(self):
        """Read one line and parse it as JSON; {} on parse error, None on close."""
        line = self.readline()
        if line is None:
            return None
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            return {}              # invalid payload, ignored by the caller
        return obj if isinstance(obj, dict) else {}


def connect(host, port, timeout=10.0):
    """Open a TCP connection to the chat server."""
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock

"""
پروتکل مشترک چت (ChatApp Protocol)

ساختار پیام: هر پیام یک خط JSON است که با '\n' تمام می‌شود.
  ->  {"type": "join",       "username": "..."}
  ->  {"type": "msg",        "text": "..."}
  ->  {"type": "pm",         "to": "...", "text": "..."}
  <-  {"type": "welcome",    "you": "...", "users": [...]}
  <-  {"type": "chat",       "from": "...", "text": "...", "ts": epoch, "pm": bool}
  <-  {"type": "system",     "text": "..."}
  <-  {"type": "users",      "users": [...]}
  <-  {"type": "error",      "text": "..."}
"""

import json
import socket

MAX_MESSAGE_CHARS = 1000      # حداکثر طول متن پیام
MAX_USERNAME_CHARS = 24       # حداکثر طول نام کاربری
RECV_CHUNK = 65536            # اندازه هر بار recv


def encode(obj: dict) -> bytes:
    """یک دیکشنری را به بایت‌های پروتکل (یک خط JSON) تبدیل می‌کند."""
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")


class LineReader:
    """خواننده‌ی خطوط از سوکت TCP؛ از پیام‌های چسبیده/نیمه‌کاره محافظت می‌کند."""

    def __init__(self, sock: socket.socket):
        self._sock = sock
        self._buf = b""

    def read_line(self) -> str:
        """یک خط کامل برمی‌گرداند. در صورت بسته شدن اتصال None برمی‌گرداند."""
        while b"\n" not in self._buf:
            try:
                chunk = self._sock.recv(RECV_CHUNK)
            except (ConnectionError, TimeoutError):
                return None
            if not chunk:          # طرف مقابل اتصال را بسته است
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8", errors="replace")

    def read_json(self):
        """یک خط می‌خواند و به دیکشنری تبدیل می‌کند؛ در خطا یا قطع اتصال None."""
        line = self.read_line()
        if line is None:
            return None
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            return {}              # پیام نامعتبر: نادیده گرفته شود، اتصال نکند
        return data if isinstance(data, dict) else {}


def sanitize_username(name: str) -> str:
    """نام کاربری را اعتبارسنجی/پاکسازی می‌کند. اگر نامعتبر بود رشته خالی برمی‌گرداند."""
    name = (name or "").strip().replace("\n", " ").replace("\r", " ")
    if not (1 <= len(name) <= MAX_USERNAME_CHARS):
        return ""
    return name

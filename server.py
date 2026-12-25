"""
سرور چت ChatApp

ویژگی‌ها:
- پروتکل خط‌محور JSON (مشترک با کلاینت در protocol.py)
- ثبت‌نام نام کاربری + جلوگیری از نام تکراری
- پخش پیام برای همه / پشتیبانی پیام خصوصی
- اعلام ورود/خروج کاربران و به‌روزرسانی لیست آنلاین‌ها
- مدیریت امن قطع اتصال، SO_REUSEADDR، خاموش‌سازی تمیز با Ctrl+C
"""

import argparse
import logging
import signal
import socket
import sys
import threading
import time

from protocol import (
    LineReader,
    MAX_MESSAGE_CHARS,
    encode,
    sanitize_username,
)

log = logging.getLogger("chatserver")


class Client:
    """نماد یک کاربر متصل."""

    __slots__ = ("sock", "addr", "username", "lock")

    def __init__(self, sock: socket.socket, addr):
        self.sock = sock
        self.addr = addr
        self.username = None          # پس از join پر می‌شود
        self.lock = threading.Lock()  # محافظت از send هم‌زمان

    def send(self, obj: dict) -> bool:
        try:
            with self.lock:
                self.sock.sendall(encode(obj))
            return True
        except OSError:
            return False


class ChatServer:
    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.clients: set[Client] = set()
        self.users: dict[str, Client] = {}   # username -> Client
        self.lock = threading.Lock()          # محافظت از clients/users
        self._stop = threading.Event()
        self._sock = None

    # ---------- ابزارهای داخلی ----------
    def _broadcast(self, obj: dict, exclude: Client | None = None):
        with self.lock:
            targets = list(self.clients)
        for c in targets:
            if c is not exclude:
                c.send(obj)

    def _user_list(self) -> list[str]:
        with self.lock:
            return sorted(self.users)

    # ---------- هندلینگ هر کلاینت ----------
    def _handle_client(self, client: Client):
        reader = LineReader(client.sock)
        try:
            if not self._handshake(client, reader):
                return
            self._message_loop(client, reader)
        except OSError as exc:
            log.warning("خطای اتصال %s: %s", client.addr, exc)
        finally:
            self._disconnect(client)

    def _handshake(self, client: Client, reader: LineReader) -> bool:
        """انتظار پیام join؛ در صورت موفقیت True."""
        client.sock.settimeout(15)          # مهلت ارسال join (ضد stall)
        data = reader.read_json()
        client.sock.settimeout(None)

        if not data or data.get("type") != "join":
            client.send({"type": "error", "text": "اولین پیام باید join باشد."})
            return False

        name = sanitize_username(str(data.get("username", "")))
        if not name:
            client.send({"type": "error",
                         "text": "نام کاربری نامعتبر است (۱ تا ۲۴ نویسه)."})
            return False

        with self.lock:
            if name in self.users:
                dup = True
            else:
                dup = False
                client.username = name
                self.users[name] = client
                self.clients.add(client)

        if dup:
            client.send({"type": "error", "text": f"نام «{name}» قبلاً گرفته شده."})
            return False

        client.send({"type": "welcome", "you": name, "users": self._user_list()})
        self._broadcast({"type": "system", "text": f"🟢 {name} وارد شد."}, exclude=client)
        self._broadcast({"type": "users", "users": self._user_list()})
        log.info("ورود: %s از %s (آنلاین: %d)", name, client.addr, len(self.clients))
        return True

    def _message_loop(self, client: Client, reader: LineReader):
        while not self._stop.is_set():
            data = reader.read_json()
            if data is None:               # اتصال بسته شد
                break
            if not data:                   # پیام خراب؛ نادیده‌گرفته می‌شود
                continue

            mtype = data.get("type")
            if mtype == "msg":
                self._relay(client, data, private_to=None)
            elif mtype == "pm":
                self._relay(client, data, private_to=str(data.get("to", "")))
            elif mtype == "ping":
                client.send({"type": "pong"})
            # بقیه انواع: نادیده

    def _relay(self, sender: Client, data: dict, private_to: str | None):
        text = str(data.get("text", "")).strip()[:MAX_MESSAGE_CHARS]
        if not text:
            return
        packet = {"type": "chat", "from": sender.username, "text": text,
                  "ts": time.time()}

        if private_to:                     # پیام خصوصی
            with self.lock:
                target = self.users.get(private_to)
            if target is None:
                sender.send({"type": "system",
                             "text": f"⚠️ کاربر «{private_to}» یافت نشد."})
                return
            packet["pm"] = True
            label = f"(خصوصی به {private_to})" if target is not sender else "(خصوصی)"
            sender.send({**packet, "note": label})
            target.send(packet)
        else:                              # پیام عمومی
            self._broadcast(packet)

    def _disconnect(self, client: Client):
        with self.lock:
            existed = client in self.clients
            self.clients.discard(client)
            if client.username and self.users.get(client.username) is client:
                del self.users[client.username]
        try:
            client.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        client.sock.close()
        if existed and client.username:
            self._broadcast({"type": "system",
                             "text": f"🔴 {client.username} خارج شد."})
            self._broadcast({"type": "users", "users": self._user_list()})
            log.info("خروج: %s (آنلاین: %d)", client.username, len(self.clients))

    # ---------- حلقه اصلی ----------
    def serve_forever(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self._sock.bind((self.host, self.port))
        except OSError as exc:
            log.critical("عدم امکان bind روی %s:%s -> %s", self.host, self.port, exc)
            sys.exit(1)
        self._sock.listen(64)
        log.info("سرور در حال گوش‌دادن روی %s:%s ...", self.host, self.port)

        threads = []
        while not self._stop.is_set():
            try:
                sock, addr = self._sock.accept()
            except OSError:
                break                       # سوکت بسته شده (shutdown)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            client = Client(sock, addr)
            t = threading.Thread(target=self._handle_client, args=(client,),
                                 daemon=True, name=f"chat-{addr}")
            threads.append(t)
            t.start()

        for t in threads:
            t.join(timeout=2)
        self._sock.close()
        log.info("سرور متوقف شد.")

    def shutdown(self):
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()          # بیدار کردن accept بلوکه‌شده
            except OSError:
                pass


def main():
    parser = argparse.ArgumentParser(description="ChatApp Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5500)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    server = ChatServer(args.host, args.port)

    def stop(signum, _frame):
        log.info("درخواست توقف (%s)...", signal.Signals(signum).name)
        server.shutdown()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    server.serve_forever()


if __name__ == "__main__":
    main()

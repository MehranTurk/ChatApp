"""
تست یکپارچگی سرور و پروتکل ChatApp (بدون نیاز به Tkinter)

سه کلاینت ساختگی هم‌زمان: join، پیام عمومی، نام تکراری، پیام خصوصی،
پیام خراب، قطع اتصال. اگر همه درست باشد "ALL TESTS PASSED" چاپ می‌شود.
"""

import json
import socket
import threading
import time

from protocol import LineReader, encode
from server import ChatServer

HOST, PORT = "127.0.0.1", 5655


def recv_until(reader: LineReader, mtype: str, timeout_packets=30):
    """تا رسیدن پیامی از نوع mtype بسته‌ها را می‌خواند."""
    for _ in range(timeout_packets):
        data = reader.read_json()
        if data is None:
            raise AssertionError("connection closed while waiting for " + mtype)
        if data.get("type") == mtype:
            return data
    raise AssertionError(f"did not receive {mtype}")


def join(name):
    s = socket.create_connection((HOST, PORT), timeout=5)
    s.sendall(encode({"type": "join", "username": name}))
    r = LineReader(s)
    welcome = recv_until(r, "welcome")
    assert welcome["you"] == name, welcome
    return s, r


def send_msg(reader_sock, obj):
    reader_sock[0].sendall(encode(obj))


def main():
    server = ChatServer(HOST, PORT)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.4)

    # 1) دو کاربر عادی + بررسی اعلام ورود
    alice_s, alice_r = join("Alice")
    bob_s, bob_r = join("Bob")
    sysmsg = recv_until(alice_r, "system")
    assert "Bob" in sysmsg["text"], sysmsg
    users = recv_until(alice_r, "users")
    assert users["users"] == ["Alice", "Bob"], users

    # 2) نام تکراری باید رد شود
    dup = socket.create_connection((HOST, PORT), timeout=5)
    dup.sendall(encode({"type": "join", "username": "Alice"}))
    dr = LineReader(dup)
    err = dr.read_json()
    assert err and err.get("type") == "error", err
    dup.close()

    # 3) پیام عمومی: Alice -> Bob
    send_msg((alice_s, alice_r), {"type": "msg", "text": "سلام باب!"})
    chat = recv_until(bob_r, "chat")
    assert chat["from"] == "Alice" and chat["text"] == "سلام باب!", chat

    # 4) پیام خصوصی: Bob -> Alice (فقط Alice و Bob آن را می‌بینند)
    carol_s, carol_r = join("Carol")
    recv_until(alice_r, "system")   # ورود Carol
    recv_until(bob_r, "system")
    send_msg((bob_s, bob_r), {"type": "pm", "to": "Alice", "text": "راز!"})
    a = recv_until(alice_r, "chat")
    assert a.get("pm") and a["text"] == "راز!", a
    b = recv_until(bob_r, "chat")   # نسخه خودِ فرستنده
    assert b.get("pm") and "note" in b, b
    carol_r._sock.settimeout(1)     # کارول نباید ببیند
    try:
        leak = carol_r.read_json()
        assert not (leak and leak.get("type") == "chat"), "PM leaked!"
    except (TimeoutError, socket.timeout):
        pass

    # 5) پیام به کاربر ناموجود -> سیستم هشدار
    send_msg((bob_s, bob_r), {"type": "pm", "to": "Nobody", "text": "hi"})
    warn = recv_until(bob_r, "system")
    assert "یافت نشد" in warn["text"], warn

    # 6) داده خراب (نه JSON) -> اتصال نباید قطع شود
    bob_s.sendall(b"this is not json\n")
    send_msg((bob_s, bob_r), {"type": "msg", "text": "بعد از داده خراب"})
    c = recv_until(alice_r, "chat")
    assert c["text"] == "بعد از داده خراب", c

    # 7) خروج Bob -> اعلام به بقیه + آزاد شدن نام
    bob_s.close()
    left = recv_until(alice_r, "system")
    assert "Bob" in left["text"] and "خارج" in left["text"], left
    time.sleep(0.3)
    re_s, re_r = join("Bob")        # نام آزاد شده باید دوباره قابل استفاده باشد
    re_s.close()

    server.shutdown()
    print("ALL TESTS PASSED ✅")


if __name__ == "__main__":
    main()

"""Integration test for the ChatApp server + protocol (no Tkinter needed).

Three scripted clients run concurrently: join, public message, duplicate
name rejection, private message isolation, garbage tolerance, and name
release after disconnect. Prints "ALL TESTS PASSED" on success.
"""

import socket
import threading
import time

import protocol
from protocol import LineReader, encode


def make_client(port, username):
    sock = protocol.connect("127.0.0.1", port, timeout=5)
    reader = LineReader(sock)
    sock.sendall(encode({"type": "join", "username": username}))
    return sock, reader


def wait_for(reader, mtype, timeout=5.0):
    """Read messages until one with the given type arrives."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = reader.read_json()
        if msg is None:
            raise AssertionError("connection closed while waiting")
        if msg.get("type") == mtype:
            return msg
    raise AssertionError(f"timeout waiting for {mtype!r}")


def main():
    from server import ChatServer

    port = 5599
    server = ChatServer("127.0.0.1", port)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.3)

    # 1) Two normal users + join announcements
    alice_s, alice_r = make_client(port, "Alice")
    welcome = wait_for(alice_r, "welcome")
    assert welcome["you"] == "Alice", welcome

    bob_s, bob_r = make_client(port, "Bob")
    wait_for(bob_r, "welcome")
    joined = wait_for(alice_r, "joined")
    assert joined["who"] == "Bob", joined

    # 2) Duplicate username must be rejected
    dup_s, dup_r = make_client(port, "Alice")
    err = wait_for(dup_r, "error")
    assert "taken" in err["reason"], err
    dup_s.close()

    # 3) Public message: Alice -> everyone
    alice_s.sendall(encode({"type": "msg", "text": "Hello Bob!"}))
    chat = wait_for(bob_r, "msg")
    assert chat["from"] == "Alice" and chat["text"] == "Hello Bob!", chat

    # 4) Private message: Bob -> Alice (only Alice and Bob see it)
    bob_s.sendall(encode({"type": "pm", "to": "Alice",
                          "text": "secret stuff"}))
    pm = wait_for(alice_r, "pm")
    assert pm["from"] == "Bob" and pm["text"] == "secret stuff", pm
    echo = wait_for(bob_r, "pm")
    assert echo["to"] == "Alice", echo

    # 5) Garbage / invalid payloads must not crash the server
    carol_s, carol_r = make_client(port, "Carol")
    wait_for(carol_r, "welcome")
    carol_s.sendall(b"this is not json\n")
    carol_s.sendall(encode({"type": "bogus"}))
    bad = wait_for(carol_r, "error")
    assert "unknown type" in bad["reason"], bad
    carol_s.sendall(encode({"type": "msg", "text": "still works"}))
    ok = wait_for(alice_r, "msg")
    assert ok["text"] == "still works", ok

    # 6) Glued messages in a single write are parsed correctly
    carol_s.sendall(encode({"type": "msg", "text": "one"}) +
                    encode({"type": "msg", "text": "two"}))
    m1 = wait_for(alice_r, "msg")
    m2 = wait_for(alice_r, "msg")
    assert {m1["text"], m2["text"]} == {"one", "two"}, (m1, m2)

    # 7) Disconnect releases the username and announces leaving
    carol_s.close()
    left = wait_for(alice_r, "left")
    assert left["who"] == "Carol", left
    re_s, re_r = make_client(port, "Carol")
    wait_for(re_r, "welcome")   # same name accepted again
    re_s.close()

    alice_s.close()
    bob_s.close()
    server._stop.set()
    time.sleep(0.2)
    print("ALL TESTS PASSED")


if __name__ == "__main__":
    main()

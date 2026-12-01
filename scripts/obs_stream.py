# -*- coding: utf-8 -*-
"""Управление вещанием OBS через obs-websocket (localhost, официальный API плагина).

Команды: status | start | stop
Порт и пароль читаются из конфигурации плагина obs-websocket, секреты в проект не копируются.

Коды выхода: 0 — успешно (status: 0 = не вещает, 2 = вещает), 1 — ошибка связи/протокола.
"""
import base64
import hashlib
import json
import os
import socket
import struct
import sys

CONFIG_PATH = os.path.join(
    os.environ.get("APPDATA", ""),
    "obs-studio", "plugin_config", "obs-websocket", "config.json",
)


class WebSocket:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            "GET / HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise ConnectionError("obs-websocket не ответил на handshake")
            response += chunk
        status_line = response.split(b"\r\n", 1)[0]
        if b"101" not in status_line:
            raise ConnectionError("obs-websocket отклонил handshake: " + status_line.decode(errors="replace"))

    def _recvn(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("obs-websocket закрыл соединение")
            buf += chunk
        return buf

    def send_text(self, text):
        payload = text.encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        size = len(payload)
        if size < 126:
            header.append(0x80 | size)
        elif size < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", size)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", size)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self):
        data = b""
        while True:
            header = self._recvn(2)
            fin = header[0] & 0x80
            opcode = header[0] & 0x0F
            length = header[1] & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recvn(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recvn(8))[0]
            payload = self._recvn(length)
            if opcode == 0x9:  # ping -> masked pong
                pong = bytearray([0x8A])
                pmask = os.urandom(4)
                pong.append(0x80 | len(payload))
                pong += pmask
                pong += bytes(b ^ pmask[i % 4] for i, b in enumerate(payload))
                self.sock.sendall(bytes(pong))
                continue
            data += payload
            if fin and opcode in (0x0, 0x1):
                return data.decode()


def read_plugin_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def connect_identified(cfg):
    ws = WebSocket("127.0.0.1", int(cfg.get("server_port", 4455)))
    hello = json.loads(ws.recv_text())
    if hello.get("op") != 0:
        raise ConnectionError("неожиданный ответ obs-websocket (op=%s)" % hello.get("op"))
    identify = {"op": 1, "d": {"rpcVersion": 1}}
    auth = hello.get("d", {}).get("authentication")
    if auth and cfg.get("auth_required"):
        password = cfg.get("server_password", "")
        salted = hashlib.sha256((password + auth["salt"]).encode()).digest()
        secret = base64.b64encode(salted).decode()
        challenge = hashlib.sha256((secret + auth["challenge"]).encode()).digest()
        identify["d"]["authentication"] = base64.b64encode(challenge).decode()
    ws.send_text(json.dumps(identify))
    identified = json.loads(ws.recv_text())
    if identified.get("op") != 2:
        raise ConnectionError("авторизация obs-websocket не пройдена (op=%s)" % identified.get("op"))
    return ws


def request(ws, request_type, request_id):
    ws.send_text(json.dumps({"op": 6, "d": {"requestType": request_type, "requestId": request_id}}))
    while True:
        message = json.loads(ws.recv_text())
        if message.get("op") == 7 and message["d"].get("requestId") == request_id:
            data = message["d"]
            if not data.get("requestStatus", {}).get("result"):
                raise RuntimeError("obs-websocket: %s" % data.get("requestStatus", {}).get("comment"))
            return data.get("responseData", {})


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("status", "start", "stop"):
        print("Использование: python obs_stream.py status|start|stop", file=sys.stderr)
        return 1
    command = sys.argv[1]
    cfg = read_plugin_config()
    ws = connect_identified(cfg)
    try:
        if command == "status":
            data = request(ws, "GetStreamStatus", "s1")
            if data.get("outputActive"):
                print("вещает")
                return 2
            print("не вещает")
            return 0
        request_type = "StartStream" if command == "start" else "StopStream"
        request(ws, request_type, "c1")
        print("команда принята: " + ("старт вещания" if command == "start" else "остановка вещания"))
        return 0
    finally:
        try:
            ws.sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())

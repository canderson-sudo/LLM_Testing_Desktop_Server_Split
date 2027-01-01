"""The only door out of a worker's sandbox. It has no network at all; this passes model questions through a file
socket, and the outside half refuses everything except asking the model something.

Inside the sandbox this file runs as a script: bridge.py SOCKET PORT command..."""
import socket
import socketserver
import subprocess
import sys
import threading
from urllib.parse import urlsplit

ALLOWED = b"POST /v1/chat/completions HTTP/1.1"


def pump(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class ModelOnly(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(30)
        head = b""
        while b"\r\n\r\n" not in head:
            more = self.request.recv(65536)
            if not more or len(head) > 65536:
                return
            head += more
        head, body = head.split(b"\r\n\r\n", 1)
        first, *lines = head.split(b"\r\n")
        sizes = [x.split(b":", 1)[1].strip() for x in lines if x.lower().startswith(b"content-length:")]
        if first != ALLOWED or len(sizes) != 1 or not sizes[0].isdigit() or int(sizes[0]) > 20_000_000:
            self.server.refused.append(first[:200].decode(errors="replace"))
            self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        size = int(sizes[0])
        while len(body) < size:
            more = self.request.recv(65536)
            if not more:
                return
            body += more
        # Rebuilt from scratch, so nothing extra can be smuggled along with the question.
        clean = ALLOWED + b"\r\nHost: %s:%d\r\nContent-Type: application/json\r\nAuthorization: Bearer local\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % (self.server.model[0].encode(), self.server.model[1], size)
        self.request.settimeout(None)
        with socket.create_connection(self.server.model, 10) as up:
            up.settimeout(None)
            up.sendall(clean + body[:size])
            pump(up, self.request)


class Door(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, url):
        u = urlsplit(url)
        if u.scheme != "http" or not u.hostname or u.path.rstrip("/") != "/v1":
            raise ValueError(f"a worker's url must look like http://host:port/v1, not {url}")
        self.model, self.refused = (u.hostname, u.port or 80), []
        super().__init__(path, ModelOnly)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, request, client_address):
        pass


def inside(path, port, command):
    listener = socket.create_server(("127.0.0.1", port))

    def accept():
        while True:
            c, _ = listener.accept()
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(path)
            except OSError:
                c.close()
                continue
            for a, b in ((c, s), (s, c)):
                threading.Thread(target=pump, args=(a, b), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    return subprocess.run(command).returncode


if __name__ == "__main__":
    sys.exit(inside(sys.argv[1], int(sys.argv[2]), sys.argv[3:]))

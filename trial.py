"""Exercise the Blood binary on Linux with a real terminal and loopback HTTP."""

import io
import json
import os
import pty
import select
import signal
import subprocess
import tempfile
import termios
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def sample():
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", ""))
        wav.writeframes(bytes(16000))
    return data.getvalue()


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/catalog":
            body = json.dumps({"data": [{"cid": "001", "name": "試験", "artistes": ["A"]}]}).encode()
        elif self.path == "/sample.wav":
            body = sample()
        elif self.path == "/slow":
            body = bytes(65536)
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body) * (1024 if self.path == "/slow" else 1)))
        self.end_headers()
        if self.path != "/slow" or self.server.send_chunk:
            self.wfile.write(body)
        if self.path == "/slow":
            self.server.started.set()
            self.connection.settimeout(10)
            if self.connection.recv(1) == b"":
                self.server.disconnected.set()


def expect(fd, marker):
    deadline = time.monotonic() + 8
    output = b""
    while marker not in output:
        if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
            raise AssertionError(f"Missing {marker!r} in {output!r}")
        output += os.read(fd, 4096)
    return output


def exercise(server, root, master, slave):
    termios.tcsetwinsize(slave, (24, 80))
    original = termios.tcgetattr(slave)
    binary = Path(__file__).resolve().with_name("msr_trial")
    with subprocess.Popen(
        [binary, str(server.server_port)], cwd=root, stdin=slave, stdout=slave, stderr=slave,
        start_new_session=True,
    ) as app:
        try:
            output = expect(master, b"MSR 80x24")
            assert "001 試験".encode() in output
            assert termios.tcgetattr(slave) != original
            directory = root / f"trial-{app.pid}"
            partial = directory / "slow.part"
            assert server.started.wait(3)
            deadline = time.monotonic() + 3
            while server.send_chunk and (not partial.exists() or partial.stat().st_size == 0):
                if time.monotonic() > deadline:
                    raise AssertionError("curl did not write a partial file")
                time.sleep(0.01)
            if not server.send_chunk:
                assert not partial.exists()
            children = Path(f"/proc/{app.pid}/task/{app.pid}/children").read_text().split()
            assert len(children) == 1, children
            child = Path("/proc") / children[0]
            assert (child / "comm").read_text().strip() == "curl"
            termios.tcsetwinsize(slave, (30, 100))
            app.send_signal(signal.SIGWINCH)
            expect(master, b"MSR 100x30")
            os.write(master, b"\x03")
            code = app.wait(timeout=3)
            assert code == 130, code
            assert termios.tcgetattr(slave) == original
            assert server.disconnected.wait(2) and not child.exists()
            assert list(directory.iterdir()) == [directory / "sample.flac"]
            result = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration_ts",
                "-of", "json", directory / "sample.flac",
            ])
            assert json.loads(result)["streams"] == [{"codec_name": "flac", "duration_ts": 8000}]
        finally:
            if app.poll() is None:
                app.kill()


def run_trial(send_chunk):
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server, tempfile.TemporaryDirectory() as tmp:
        server.send_chunk = send_chunk
        server.started = threading.Event()
        server.disconnected = threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        master, slave = pty.openpty()
        try:
            exercise(server, Path(tmp), master, slave)
        finally:
            os.close(master)
            os.close(slave)
            server.shutdown()


if __name__ == "__main__":
    run_trial(send_chunk=False)
    run_trial(send_chunk=True)
    print("Passed catalog, FLAC, rename, resize, cancellation before and during transfer, and terminal restoration")

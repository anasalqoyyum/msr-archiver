"""Test full live Monster Siren archiving with a local curl substitute."""

import json
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import tempfile
import termios
import time
import unittest

from test_archive import BINARY, LYRICS, ffmpeg
from test_tui import normalize_termios


MOCK_CURL = r"""#!/usr/bin/env python3
import hashlib, json, os, sys, time
from pathlib import Path

args = sys.argv[1:]
out_file = None
hdr_file = None
write_out = None
url = None
i = 0
while i < len(args):
    a = args[i]
    if a == "-o":
        out_file = args[i + 1]; i += 2
    elif a == "-D":
        hdr_file = args[i + 1]; i += 2
    elif a == "-w":
        write_out = args[i + 1]; i += 2
    elif a in ("--max-redirs", "--proto", "--proto-redir", "--connect-timeout", "--max-time", "-H"):
        i += 2
    elif a == "--":
        url = args[i + 1]; break
    elif a.startswith("-"):
        i += 1
    else:
        url = a; i += 1

fixture = Path(os.environ["FIXTURE"])
with (fixture / "calls").open("a") as f:
    f.write(f"{url}\n")

routes = json.loads((fixture / "routes.json").read_text()) if (fixture / "routes.json").exists() else {}
if url not in routes:
    if out_file:
        sys.stdout.write("404\ttext/plain\t0")
    else:
        sys.stdout.write("\n404")
    sys.exit(0)

spec = routes[url]
if isinstance(spec, list):
    counter_path = fixture / f"count-{hashlib.sha1(url.encode()).hexdigest()}"
    n = int(counter_path.read_text()) if counter_path.exists() else 0
    counter_path.write_text(str(n + 1))
    spec = spec[min(n, len(spec) - 1)]

if spec.get("marker"):
    Path(spec["marker"]).write_text(str(os.getpid()))
    time.sleep(30)

if spec.get("delay"):
    time.sleep(spec["delay"])

status = spec.get("status", 200)
ctype = spec.get("content_type", "application/json")
headers = spec.get("headers", "")
body = Path(spec["file"]).read_bytes() if "file" in spec else spec.get("body", "").encode()

if hdr_file:
    Path(hdr_file).write_text(f"HTTP/2 {status}\r\nContent-Type: {ctype}\r\n{headers}\r\n")

if out_file:
    Path(out_file).write_bytes(body)
    sys.stdout.write(f"{status}\t{ctype}\t{len(body)}")
else:
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.write(f"\n{status}".encode())
"""


class LiveMSRTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "out"
        self.calls = self.root / "calls"

        ffmpeg("-f", "lavfi", "-i", "color=c=orange:s=32x32", "-frames:v", "1",
               "-threads", "1", self.root / "cover.png")
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.5", self.root / "t1.wav")
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.5", self.root / "t2.mp3")
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.5", self.root / "t3.wav")
        (self.root / "lyrics.lrc").write_text(LYRICS)

        self.album = {
            "cid": "003",
            "name": "酸橙色信笺",
            "artistes": ["塞壬唱片-MSR"],
            "coverUrl": "https://web.hycdn.cn/siren/pic/test.png",
        }
        self.songs = [
            {"cid": "008", "name": "第一封信", "artistes": ["小林", "가수"]},
            {"cid": "002", "name": "夜/明け", "artistes": ["塞壬唱片-MSR"]},
            {"cid": "009", "name": "바다의 노래", "artistes": ["乐团"]},
        ]
        self.routes = {
            "https://monster-siren.hypergryph.com/api/albums": {
                "body": json.dumps({"code": 0, "msg": "", "data": [self.album]}),
            },
            "https://monster-siren.hypergryph.com/api/songs": {
                "body": json.dumps({"code": 0, "msg": "", "data": {"list": [
                    {"cid": s["cid"], "name": s["name"], "albumCid": "003", "artists": s["artistes"]}
                    for s in self.songs
                ]}}),
            },
            "https://monster-siren.hypergryph.com/api/album/003/detail": {
                "body": json.dumps({"code": 0, "msg": "", "data": {"cid": "003", "songs": self.songs}}),
            },
            "https://monster-siren.hypergryph.com/api/song/008": {
                "body": json.dumps({"code": 0, "msg": "", "data": {
                    "cid": "008", "name": "第一封信", "albumCid": "003",
                    "sourceUrl": "https://res01.hycdn.cn/sig1/ts/siren/audio/t1.wav",
                    "lyricUrl": "https://web.hycdn.cn/siren/lyric/t1.lrc",
                    "artists": ["小林", "가수"],
                }}),
            },
            "https://monster-siren.hypergryph.com/api/song/002": {
                "body": json.dumps({"code": 0, "msg": "", "data": {
                    "cid": "002", "name": "夜/明け", "albumCid": "003",
                    "sourceUrl": "https://res01.hycdn.cn/sig2/ts/siren/audio/t2.mp3",
                    "lyricUrl": None,
                    "artists": ["塞壬唱片-MSR"],
                }}),
            },
            "https://monster-siren.hypergryph.com/api/song/009": {
                "body": json.dumps({"code": 0, "msg": "", "data": {
                    "cid": "009", "name": "바다의 노래", "albumCid": "003",
                    "sourceUrl": "https://res01.hycdn.cn/sig3/ts/siren/audio/t3.wav",
                    "lyricUrl": "https://web.hycdn.cn/siren/lyric/t3.lrc",
                    "artists": ["乐团"],
                }}),
            },
            "https://web.hycdn.cn/siren/pic/test.png": {
                "file": str(self.root / "cover.png"), "content_type": "image/png",
            },
            "https://res01.hycdn.cn/sig1/ts/siren/audio/t1.wav": {
                "file": str(self.root / "t1.wav"), "content_type": "audio/wav",
            },
            "https://res01.hycdn.cn/sig2/ts/siren/audio/t2.mp3": {
                "file": str(self.root / "t2.mp3"), "content_type": "audio/mpeg",
            },
            "https://res01.hycdn.cn/sig3/ts/siren/audio/t3.wav": {
                "file": str(self.root / "t3.wav"), "content_type": "audio/wav",
            },
            "https://web.hycdn.cn/siren/lyric/t1.lrc": {
                "file": str(self.root / "lyrics.lrc"), "content_type": "application/octet-stream",
            },
            "https://web.hycdn.cn/siren/lyric/t3.lrc": {
                "file": str(self.root / "lyrics.lrc"), "content_type": "application/octet-stream",
            },
        }
        wrapper = self.root / "curl"
        wrapper.write_text(MOCK_CURL)
        wrapper.chmod(0o755)
        self.write_routes()

    def write_routes(self):
        (self.root / "routes.json").write_text(json.dumps(self.routes))

    def env(self, **extra):
        return dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}", FIXTURE=str(self.root)) | extra

    def invoke(self, *args, code=0, env=None):
        run = subprocess.run(
            [BINARY, *args, "--output", self.dest],
            env=self.env() if env is None else env,
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return run

    def call_list(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def clear_calls(self):
        if self.calls.exists():
            self.calls.unlink()

    def verify_album_files(self):
        folder = self.dest / "酸橙色信笺"
        expected = [
            ("第一封信.flac", "flac", "第一封信", "小林, 가수", LYRICS),
            ("夜_明け.mp3", "mp3", "夜/明け", "塞壬唱片-MSR", None),
            ("바다의 노래.flac", "flac", "바다의 노래", "乐团", LYRICS),
        ]
        cover = (folder / "cover.png").read_bytes()
        for idx, (fname, codec, title, artist, lyrics) in enumerate(expected, 1):
            path = folder / fname
            self.assertTrue(path.exists(), f"missing {fname}")
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path
            ]))
            audio, image = probe["streams"]
            self.assertEqual(audio["codec_name"], codec)
            self.assertEqual(image["disposition"]["attached_pic"], 1)
            embedded = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", path, "-map", "0:v", "-c", "copy", "-f", "image2pipe", "-"
            ])
            self.assertEqual(embedded, cover)
            tags = {k.lower(): v for k, v in probe["format"]["tags"].items()}
            self.assertEqual(tags["album"], "酸橙色信笺")
            self.assertEqual(tags["title"], title)
            self.assertEqual(tags["artist"], artist)
            self.assertEqual(tags["album_artist"], "塞壬唱片-MSR")
            self.assertEqual(tags["track"], str(idx))
            self.assertEqual(tags.get("lyrics"), lyrics)
            lrc = path.with_suffix(".lrc")
            if lyrics is not None:
                self.assertEqual(lrc.read_text(), lyrics)
            else:
                self.assertFalse(lrc.exists())

    def test_full_download_resume_repair_and_offline_verify(self):
        # Default live mode dry-run does not touch disk or fetch song details/media.
        dry = self.invoke("--album", "橙色", "--dry-run")
        self.assertIn("Would save", dry.stdout)
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.call_list(), [
            "https://monster-siren.hypergryph.com/api/albums",
            "https://monster-siren.hypergryph.com/api/album/003/detail",
        ])

        # Full archive run downloads cover, lyrics, WAV->FLAC, and MP3.
        self.clear_calls()
        run = self.invoke("--album", "003")
        self.assertIn("Complete:", run.stdout)
        self.verify_album_files()

        # Durable manifest must omit temporary signed audio URLs.
        manifest_text = (self.dest / ".msr/albums/303033.json").read_text()
        self.assertNotIn("res01.hycdn.cn", manifest_text)
        self.assertNotIn("sig1", manifest_text)

        # Second run keeps all tracks without requesting any /api/song/* or media URLs.
        folder = self.dest / "酸橙色信笺"
        inodes = {p.name: p.stat().st_ino for p in folder.iterdir()}
        self.clear_calls()
        second = self.invoke("--album", "003")
        self.assertEqual(second.stdout.count("Kept "), 3)
        self.assertEqual(self.call_list(), [
            "https://monster-siren.hypergryph.com/api/album/003/detail",
        ])
        for name, ino in inodes.items():
            self.assertEqual((folder / name).stat().st_ino, ino)

        # Offline verify needs no network calls at all.
        self.clear_calls()
        verified = self.invoke("verify")
        self.assertIn("Verified", verified.stdout)
        self.assertEqual(self.call_list(), [])

        # Delete one audio track and repair only that track via --incomplete.
        (folder / "夜_明け.mp3").unlink()
        self.assertIn("夜_明け.mp3", self.invoke("verify", code=1).stderr)
        self.clear_calls()
        repaired = self.invoke("--incomplete")
        self.assertEqual(repaired.stdout.count("Kept "), 2)
        self.assertIn("Saving 夜_明け.mp3", repaired.stdout)
        self.assertEqual(self.call_list(), [
            "https://monster-siren.hypergryph.com/api/album/003/detail",
            "https://monster-siren.hypergryph.com/api/song/002",
            "https://res01.hycdn.cn/sig2/ts/siren/audio/t2.mp3",
        ])
        self.assertEqual((folder / "第一封信.flac").stat().st_ino, inodes["第一封信.flac"])
        self.assertEqual((folder / "바다의 노래.flac").stat().st_ino, inodes["바다의 노래.flac"])

        # Delete one lyric file and repair only the lyric without re-downloading audio.
        (folder / "第一封信.lrc").unlink()
        self.clear_calls()
        self.invoke("--incomplete")
        self.assertEqual(self.call_list(), [
            "https://monster-siren.hypergryph.com/api/album/003/detail",
            "https://monster-siren.hypergryph.com/api/song/008",
            "https://web.hycdn.cn/siren/lyric/t1.lrc",
        ])
        self.verify_album_files()

    def test_retry_transient_http_and_reject_invalid(self):
        # Transient 429 with Retry-After: 0 succeeds on second attempt.
        self.routes["https://res01.hycdn.cn/sig2/ts/siren/audio/t2.mp3"] = [
            {"status": 429, "content_type": "text/plain", "headers": "Retry-After: 0\r\n", "body": "slow down"},
            {"file": str(self.root / "t2.mp3"), "content_type": "audio/mpeg"},
        ]
        self.write_routes()
        self.invoke("--album", "003")
        self.verify_album_files()

        # Non-HTTPS cover URL falls back to last valid cache when refreshing an existing library.
        self.album["coverUrl"] = "http://example.org/image.png"
        self.routes["https://monster-siren.hypergryph.com/api/albums"] = {
            "body": json.dumps({"code": 0, "msg": "", "data": [self.album]}),
        }
        self.write_routes()
        fallback = self.invoke("--album", "003", "--refresh-albums", code=0)
        self.assertIn("refresh failed", fallback.stderr)

        # Without a valid cached catalog, non-HTTPS cover URL is rejected.
        fresh = self.root / "fresh-out"
        bad = subprocess.run(
            [BINARY, "--album", "003", "--output", fresh],
            env=self.env(), capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn("Invalid", bad.stderr)
        self.assertFalse(fresh.exists())

    def test_reject_html_audio_without_partial_publish(self):
        self.routes["https://res01.hycdn.cn/sig3/ts/siren/audio/t3.wav"] = {
            "status": 200, "content_type": "text/html; charset=utf-8", "body": "<html>error</html>",
        }
        self.write_routes()
        res = self.invoke("--album", "003", code=1)
        self.assertIn("Unexpected audio content type", res.stderr)
        folder = self.dest / "酸橙色信笺"
        self.assertTrue((folder / "第一封信.flac").exists())
        self.assertTrue((folder / "夜_明け.mp3").exists())
        self.assertFalse((folder / "바다의 노래.flac").exists())

    def test_interrupt_during_download_and_resume(self):
        marker = self.root / "dl-paused"
        self.routes["https://res01.hycdn.cn/sig3/ts/siren/audio/t3.wav"] = {
            "marker": str(marker), "file": str(self.root / "t3.wav"), "content_type": "audio/wav",
        }
        self.write_routes()
        with subprocess.Popen(
            [BINARY, "--album", "003", "--output", self.dest],
            env=self.env(), start_new_session=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as app:
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and app.poll() is None:
                    if marker.exists():
                        break
                    time.sleep(0.02)
                self.assertTrue(marker.exists(), app.stderr.read() if app.poll() is not None else "timeout")
                os.killpg(app.pid, signal.SIGINT)
                app.wait(timeout=3)
            finally:
                if app.poll() is None:
                    os.killpg(app.pid, signal.SIGKILL)

        folder = self.dest / "酸橙色信笺"
        self.assertTrue((folder / "第一封信.flac").exists())
        self.assertTrue((folder / "夜_明け.mp3").exists())
        self.assertFalse((folder / "바다의 노래.flac").exists())

        # Offline verify detects the interrupted third track as missing.
        self.assertIn("Missing", self.invoke("verify", code=1).stderr)

        # Resume fetches only track 3 audio (track 3 lyrics were already published before audio!).
        self.routes["https://res01.hycdn.cn/sig3/ts/siren/audio/t3.wav"] = {
            "file": str(self.root / "t3.wav"), "content_type": "audio/wav",
        }
        self.write_routes()
        self.clear_calls()
        resumed = self.invoke("--incomplete")
        self.assertEqual(resumed.stdout.count("Kept "), 2)
        self.assertIn("Saving 바다의 노래.flac", resumed.stdout)
        calls = self.call_list()
        self.assertNotIn("https://monster-siren.hypergryph.com/api/song/008", calls)
        self.assertNotIn("https://monster-siren.hypergryph.com/api/song/002", calls)
        self.assertIn("https://monster-siren.hypergryph.com/api/song/009", calls)
        self.verify_album_files()

    def test_live_tui_browse_and_archive(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        termios.tcsetwinsize(slave, (25, 105))
        original = termios.tcgetattr(slave)
        app = subprocess.Popen(
            [BINARY, "--output", self.dest],
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            env=self.env(TERM="xterm-256color"),
        )
        try:
            def expect(marker, keys=""):
                if keys:
                    os.write(master, keys.encode())
                buf = b""
                end = time.monotonic() + 8
                while marker.encode() not in buf:
                    if not select.select([master], [], [], max(0, end - time.monotonic()))[0]:
                        self.fail(f"missing {marker!r}, exit={app.poll()} {buf[-1200:]!r}")
                    buf += os.read(master, 32768)
                return buf

            expect("酸橙色信笺")
            expect("Enter archive", " \r")
            self.assertFalse(self.dest.exists())
            expect("archiver   /   complete", "\r")
            os.write(master, b"q")
            self.assertEqual(app.wait(3), 0)
            self.assertEqual(normalize_termios(termios.tcgetattr(slave)), normalize_termios(original))
            self.verify_album_files()
        finally:
            if app.poll() is None:
                os.killpg(app.pid, signal.SIGKILL)
                app.wait()

    def test_live_tui_loading_spinner_and_cancel(self):
        # Slow catalog shows loading screen immediately, then transitions to browser.
        self.routes["https://monster-siren.hypergryph.com/api/albums"]["delay"] = 0.35
        self.write_routes()
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        termios.tcsetwinsize(slave, (25, 105))
        original = termios.tcgetattr(slave)
        app = subprocess.Popen(
            [BINARY, "--output", self.dest],
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            env=self.env(TERM="xterm-256color"),
        )
        try:
            buf = b""
            end = time.monotonic() + 5
            while b"archiver   /   loading" not in buf:
                if not select.select([master], [], [], max(0, end - time.monotonic()))[0]:
                    self.fail(f"missing loading screen, exit={app.poll()} {buf[-1200:]!r}")
                buf += os.read(master, 32768)
            while "酸橙色信笺".encode() not in buf:
                if not select.select([master], [], [], max(0, end - time.monotonic()))[0]:
                    self.fail(f"missing album list after load, exit={app.poll()} {buf[-1200:]!r}")
                buf += os.read(master, 32768)
            os.write(master, b"q")
            self.assertEqual(app.wait(3), 0)
            self.assertEqual(normalize_termios(termios.tcgetattr(slave)), normalize_termios(original))
        finally:
            if app.poll() is None:
                os.killpg(app.pid, signal.SIGKILL)
                app.wait()

        # Ctrl+C during stalled catalog load kills curl, exits 130, and restores terminal.
        marker = self.root / "load-stalled"
        self.routes["https://monster-siren.hypergryph.com/api/albums"] = {
            "marker": str(marker), "body": json.dumps({"code": 0, "msg": "", "data": [self.album]}),
        }
        self.write_routes()
        app2 = subprocess.Popen(
            [BINARY, "--output", self.dest],
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            env=self.env(TERM="xterm-256color"),
        )
        try:
            buf = b""
            end = time.monotonic() + 5
            while (b"archiver   /   loading" not in buf or not marker.exists()) and time.monotonic() < end:
                if select.select([master], [], [], 0.05)[0]:
                    buf += os.read(master, 32768)
            self.assertIn(b"archiver   /   loading", buf)
            self.assertTrue(marker.exists())
            curl_pid = int(marker.read_text())
            os.write(master, b"\x03")
            self.assertEqual(app2.wait(3), 130)
            self.assertEqual(normalize_termios(termios.tcgetattr(slave)), normalize_termios(original))
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                try:
                    os.kill(curl_pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.02)
            with self.assertRaises(ProcessLookupError):
                os.kill(curl_pid, 0)
        finally:
            if app2.poll() is None:
                os.killpg(app2.pid, signal.SIGKILL)
                app2.wait()


if __name__ == "__main__":
    unittest.main()

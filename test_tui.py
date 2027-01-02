"""Drive the compiled terminal UI with synthetic albums."""

import os
import pty
import select
import signal
import shutil
import subprocess
import termios
import time
import unittest

import test_archive as archive


def normalize_termios(attrs):
    # macOS PTY sets kernel-managed PENDIN (0x20000000) when restoring ICANON.
    attrs = list(attrs)
    attrs[3] &= ~getattr(termios, "PENDIN", 0)
    return attrs


class PickerTest(unittest.TestCase):
    def setUp(self):
        fixture = archive.ArchiveTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.data = fixture
        fixture.write_catalog(dict(fixture.album, cid="002", name="夜明け", artistes=["소리"]))
        self.master, self.slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        termios.tcsetwinsize(self.slave, (25, 105))
        self.original = termios.tcgetattr(self.slave)

    def start(self, drop_env=(), **env):
        merged = dict(os.environ, TERM="xterm-256color")
        for key in drop_env:
            merged.pop(key, None)
        merged.update(env)
        self.app = subprocess.Popen(
            [archive.BINARY, "--catalog", self.data.catalog, "--output", self.data.output],
            stdin=self.slave, stdout=self.slave, stderr=self.slave, start_new_session=True,
            env=merged)
        self.addCleanup(self.stop)
        self.expect(archive.ALBUM)

    def stop(self):
        if self.app.poll() is None:
            os.write(self.master, b"\x03")
            try:
                self.app.wait(2)
            except subprocess.TimeoutExpired:
                self.app.kill()
                self.app.wait()

    def expect(self, marker, keys=""):
        if keys:
            os.write(self.master, keys.encode())
        result = b""
        end = time.monotonic() + 5
        while marker.encode() not in result:
            if not select.select([self.master], [], [], max(0, end - time.monotonic()))[0]:
                self.fail(f"missing {marker!r}, exit={self.app.poll()} {result[-1200:]!r}")
            result += os.read(self.master, 32768)
        return result

    def test_review(self):
        self.start()
        self.expect("1 selected", " ")
        self.expect("1 hidden", "/소리")
        self.expect("2 selected", "\r\x01")
        self.expect("Enter archive", "\r")
        self.assertFalse(self.data.output.exists())
        self.expect("Space select", "\x1b")
        self.expect("Enter archive", "\r")
        self.expect("b browse", "\r")
        os.write(self.master, b"q")
        self.assertEqual(self.app.wait(3), 0)
        self.assertEqual(normalize_termios(termios.tcgetattr(self.slave)), normalize_termios(self.original))
        self.assertEqual(len(list(self.data.output.glob("*/*.flac"))), 4)

    def test_graphics_and_clipboard(self):
        self.start(drop_env=("KITTY_WINDOW_ID", "HERDR_ENV", "TMUX", "REX_BLOCK"), TERM_PROGRAM="ghostty")
        self.expect("\x1b[6;87H\x1b_Ga=T,f=100")
        self.expect("]52;c;", "y")
        self.expect("\x1b[6;87H\x1b_Ga=T,f=100", "i")
        self.expect("1 hidden", " /소리")
        self.expect("No matches", "x")

    def test_rex_graphics(self):
        self.start(
            drop_env=("KITTY_WINDOW_ID", "HERDR_ENV", "TMUX", "WT_SESSION", "WT_PROFILE_ID", "NO_COLOR"),
            TERM="xterm-256color",
            TERM_PROGRAM="rex",
            REX_BLOCK="block:test",
        )
        self.expect("\x1b[6;87H\x1b_Ga=T,f=100")

    def test_kitty_probe_graphics(self):
        self.start(
            drop_env=("KITTY_WINDOW_ID", "TERM_PROGRAM", "REX_BLOCK", "HERDR_ENV", "TMUX", "WT_SESSION", "WT_PROFILE_ID", "NO_COLOR"),
            TERM="xterm-256color",
        )
        out = self.expect("\x1b[6;87H\x1b_Ga=T,f=100", "\x1b_Gi=31337;OK\x1b\\\x1b[?61;4;6c")
        self.assertNotIn(b"\x1bP0;1;0q", out)

    def test_herdr_graphics(self):
        self.start(
            drop_env=("KITTY_WINDOW_ID", "WT_SESSION", "WT_PROFILE_ID", "REX_BLOCK", "NO_COLOR"),
            TERM="xterm-256color",
            TERM_PROGRAM="herdr",
            HERDR_ENV="1",
            TMUX="/tmp/tmux-test,1,0",
        )
        out = self.expect("\x1b[6;87H\x1b_Ga=T,f=100")
        self.assertNotIn(b"\x1bPtmux;", out)
        clip = self.expect("\x1b]52;c;", "y")
        self.assertNotIn(b"\x1bPtmux;", clip)

    def test_herdr_windows_terminal_halfblock(self):
        self.start(
            drop_env=("KITTY_WINDOW_ID", "WT_SESSION", "TMUX", "REX_BLOCK", "NO_COLOR"),
            TERM="xterm-256color",
            TERM_PROGRAM="herdr",
            HERDR_ENV="1",
            WT_PROFILE_ID="test-wt-profile",
        )
        out = self.expect("\x1b[6;87H\x1b[38;2;")
        self.assertIn("▀".encode(), out)
        self.assertNotIn(b"\x1b_G", out)
        self.assertNotIn(b"\x1bP0;1;0q", out)
        self.assertNotIn(b"\x1b[c", out)
        clip = self.expect("\x1b]52;c;", "y")
        self.assertNotIn(b"\x1bPtmux;", clip)

    def test_sixel_graphics(self):
        self.start(
            drop_env=("KITTY_WINDOW_ID", "TERM_PROGRAM", "REX_BLOCK", "HERDR_ENV", "TMUX", "NO_COLOR"),
            TERM="xterm-256color",
            WT_SESSION="test-wt",
        )
        out = self.expect('\x1b[6;87H\x1bP0;1;0q"1;1;', "\x1b[?61;4;6;7;14;21;22;23;24;28;32;42c")
        self.assertIn(b"\x1b\\", out)

    def test_halfblock_fallback(self):
        self.start(
            drop_env=("KITTY_WINDOW_ID", "TERM_PROGRAM", "REX_BLOCK", "HERDR_ENV", "TMUX", "NO_COLOR", "WT_SESSION", "WT_PROFILE_ID"),
            TERM="xterm-256color",
        )
        out = self.expect("\x1b[6;87H\x1b[38;2;", "\x1b[?61;6;7;22c")
        self.assertIn("▀".encode(), out)
        self.assertNotIn(b"\x1b_G", out)
        self.assertNotIn(b"\x1bP0;1;0q", out)

    def test_retry(self):
        song = self.data.root / self.data.songs[1]["audio"]
        content = song.read_bytes()
        song.unlink()
        self.start()
        self.expect("Enter archive", " \r")
        self.expect("retry failed", "\r")
        self.assertTrue((self.data.folder / archive.FILES[0]).exists())
        song.write_bytes(content)
        self.expect("archiver   /   complete", "r")
        self.data.verify_media()

    def test_cancel_worker(self):
        marker = self.data.root / "active"
        wrapper = self.data.root / "ffmpeg"
        wrapper.write_text(f"""#!/bin/sh
case "$*" in
  *"声音 1.wav"*) echo $$ > "$MARKER"; exec sleep 30 ;;
esac
exec "{shutil.which('ffmpeg')}" "$@"
""")
        wrapper.chmod(0o755)
        self.start(PATH=f"{self.data.root}:{os.environ['PATH']}", MARKER=str(marker))
        self.expect("Enter archive", " \r")
        self.expect("Saving 第一封信", "\r")
        end = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < end:
            time.sleep(0.01)
        pid = int(marker.read_text())
        os.write(self.master, b"\x03")
        self.assertEqual(self.app.wait(3), 130)
        self.assertEqual(normalize_termios(termios.tcgetattr(self.slave)), normalize_termios(self.original))
        self.assertFalse((self.data.folder / archive.FILES[0]).exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_narrow(self):
        self.start()
        termios.tcsetwinsize(self.slave, (15, 42))
        self.app.send_signal(signal.SIGWINCH)
        self.expect("夜/明け", "d")
        os.write(self.master, b"\x03")
        self.assertEqual(self.app.wait(3), 130)
        self.assertEqual(normalize_termios(termios.tcgetattr(self.slave)), normalize_termios(self.original))


if __name__ == "__main__":
    unittest.main()

"""Exercise the compiled archiver using only temporary synthetic media."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

BINARY = Path(__file__).resolve().with_name("msr-archiver")
ALBUM = "酸橙色信笺"
TITLES = ["第一封信", "夜/明け", "바다의 노래"]
FILES = ["第一封信.flac", "夜_明け.mp3", "바다의 노래.flac"]
LYRICS = "[00:00.00]测试\n[00:00.50]かな 한글\n"


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args], check=True, timeout=10)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "音乐 库"
        self.folder = self.output / ALBUM
        self.catalog = self.root / "目录.json"
        self.songs = [
            {"cid": f"0{i}", "name": title, "artistes": ["小林", "가수"],
             "audio": f"声音 {i}." + ("mp3" if i == 2 else "wav")}
            for i, title in enumerate(TITLES, 1)
        ]
        self.songs[0]["lyrics"] = "歌词.lrc"
        self.songs[1]["lyrics"] = "歌词.lrc"
        self.album = {"cid": "001", "name": ALBUM, "artistes": ["乐团", "音楽"],
                      "cover": "封面.png", "songs": self.songs}
        self.write_catalog()
        (self.root / "歌词.lrc").write_text(LYRICS)
        ffmpeg("-f", "lavfi", "-i", "color=c=orange:s=32x32", "-frames:v", "1",
               "-threads", "1", self.root / "封面.png")
        for song in self.songs:
            ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "1",
                   self.root / song["audio"])

    def write_catalog(self, *extra):
        self.catalog.write_text(json.dumps({"data": [self.album, *extra]}, ensure_ascii=False))

    def command(self, query):
        return [BINARY, "--catalog", self.catalog, "--album", query, "--output", self.output]

    def archive(self, query="001", success=True):
        run = subprocess.run(self.command(query), capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0 if success else 1, run.stdout + run.stderr)
        return run.stdout if success else run.stderr

    def verify_media(self):
        cover = (self.folder / "cover.png").read_bytes()
        for i, file in enumerate(FILES):
            path = self.folder / file
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path
            ]))
            audio, image = probe["streams"]
            self.assertEqual(audio["codec_name"], "mp3" if i == 1 else "flac")
            self.assertEqual(image["disposition"]["attached_pic"], 1)
            embedded = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", path, "-map", "0:v", "-c", "copy", "-f", "image2pipe", "-"
            ])
            self.assertEqual(embedded, cover)
            tags = {k.lower(): v for k, v in probe["format"]["tags"].items()}
            self.assertEqual(tags["album"], ALBUM)
            self.assertEqual(tags["title"], TITLES[i])
            self.assertEqual(tags["artist"], "小林, 가수")
            self.assertEqual(tags["album_artist"], "乐团, 音楽")
            self.assertEqual(tags["track"], str(i + 1))
            self.assertEqual(tags.get("lyrics"), LYRICS if i < 2 else None)
            sidecar = path.with_suffix(".lrc")
            if i < 2:
                self.assertEqual(sidecar.read_text(), LYRICS)
            else:
                self.assertFalse(sidecar.exists())

    def test_interrupt_and_resume(self):
        real = shutil.which("ffmpeg")
        wrapper = self.root / "ffmpeg"
        wrapper.write_text(f'''#!/bin/sh
case "$*" in
  *"声音 3.wav"*) touch "$MARKER"; exec sleep 30 ;;
esac
exec "{real}" "$@"
''')
        wrapper.chmod(0o755)
        marker = self.root / "paused"
        env = dict(os.environ, MARKER=str(marker), PATH=f"{self.root}:{os.environ['PATH']}")
        with subprocess.Popen(self.command("橙色"), env=env, start_new_session=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as app:
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and app.poll() is None:
                    if marker.exists():
                        break
                    time.sleep(0.02)
                self.assertTrue(marker.exists(), app.stderr.read() if app.poll() is not None else "timeout")
                self.assertTrue((self.folder / FILES[1]).exists())
                self.assertIn("lock", self.archive(success=False))
                os.killpg(app.pid, signal.SIGINT)
                app.wait(timeout=3)
                self.assertNotEqual(app.returncode, 0)
            finally:
                if app.poll() is None:
                    os.killpg(app.pid, signal.SIGKILL)
        self.assertFalse((self.folder / FILES[2]).exists())
        before = {p: p.stat().st_ino for p in self.folder.iterdir()}
        for file in ["封面.png", "歌词.lrc", "声音 1.wav", "声音 2.mp3"]:
            (self.root / file).unlink()
        resumed = self.archive(ALBUM)
        self.assertIn("Saving " + FILES[2], resumed)
        self.assertEqual(resumed.count("Kept "), 2)
        for path, inode in before.items():
            self.assertEqual(path.stat().st_ino, inode)
        self.verify_media()
        (self.root / "声音 3.wav").unlink()
        self.assertEqual(self.archive().count("Kept "), 3)

    def test_invalid_media_and_repair(self):
        source = self.root / "声音 3.wav"
        original = source.read_bytes()
        source.write_bytes(b"not a WAV")
        self.assertIn("failed", self.archive(success=False))
        self.assertFalse((self.folder / FILES[2]).exists())
        source.write_bytes(original)
        self.assertEqual(self.archive().count("Kept "), 2)
        (self.folder / FILES[0]).unlink()
        self.assertEqual(self.archive().count("Kept "), 2)
        self.verify_media()

    def test_collision_and_source_boundary(self):
        self.songs[2]["name"] = "夜_明け"
        self.songs[2]["audio"] = "../outside.wav"
        self.write_catalog()
        self.assertIn("inside the catalog", self.archive(success=False))
        self.songs[2]["audio"] = "声音 3.wav"
        self.write_catalog()
        self.archive()
        self.assertTrue((self.folder / "夜_明け [3033].flac").exists())

    def test_ambiguity_and_conflict(self):
        self.write_catalog(dict(self.album, name="橙色", cid="002"))
        self.assertIn("002", self.archive("橙", success=False))
        self.assertFalse(self.output.exists())
        self.folder.mkdir(parents=True)
        existing = self.folder / FILES[0]
        existing.write_bytes(b"keep")
        self.assertIn("Refusing", self.archive(ALBUM, success=False))
        self.assertEqual(existing.read_bytes(), b"keep")

    def batch(self, *args, success=True, env=None):
        run = subprocess.run([BINARY, *args, "--output", self.output], env=env,
                             capture_output=True, text=True, timeout=25)
        self.assertEqual(run.returncode, 0 if success else 1, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def snapshot(self):
        return {p: (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
                for p in self.output.rglob("*") if p.is_file()}

    def test_import_legacy_then_repair(self):
        self.album["name"] = "夜の 信笺"
        self.songs[0]["name"] = "第一 封信"
        self.write_catalog()
        self.archive()
        shutil.rmtree(self.output / ".msr")
        folder = self.output / "夜の_信笺"
        (self.output / self.album["name"]).rename(folder)
        for file in list(folder.iterdir()):
            file.rename(file.with_name(file.name.replace(" ", "_")))
        original = folder / "第一_封信.flac"
        tagged = self.root / "legacy.flac"
        ffmpeg("-i", original, "-map", "0", "-c", "copy", "-metadata", "album_artist=乐团音楽",
               "-metadata", "artist=小林가수", tagged)
        tagged.replace(original)
        (self.output / "completed_albums.json").write_text(json.dumps([self.album["name"]]))
        old = {"fetchedAt": "2025-01-01T00:00:00Z",
               "albums": [{"name": self.album["name"], "cid": "001", "artistes": []}]}
        (self.output / "albums_cache.json").write_text(json.dumps(old))
        before = self.snapshot()
        args = ["--catalog", self.catalog, "--all"]
        self.assertIn("Adopt", self.batch(*args, "--dry-run"))
        self.assertEqual(before, self.snapshot())
        self.assertIn("6 verified files", self.batch(*args))
        after = self.snapshot()
        for path, original in before.items():
            self.assertEqual(after[path], original)
        missing = folder / "第一_封信.flac"
        missing.unlink()
        self.assertIn(missing.name, self.batch("verify", success=False))
        self.assertFalse(missing.exists())
        self.assertEqual(self.batch("--catalog", self.catalog, "--incomplete").count("Saving "), 1)
        self.assertTrue(missing.exists())
        self.catalog.unlink()
        (self.output / ".msr/catalog.json").unlink()
        self.assertIn("Verified", self.batch("verify"))

    def test_invalid_legacy_tags(self):
        self.archive()
        shutil.rmtree(self.output / ".msr")
        (self.output / "completed_albums.json").write_text(json.dumps([ALBUM]))
        self.songs[0]["artistes"] = ["別人"]
        self.write_catalog()
        self.assertIn("do not match", self.archive(success=False))
        self.assertFalse(list((self.output / ".msr/albums").glob("*.json")))

    def test_dry_run_and_failed_refresh(self):
        args = ["--catalog", self.catalog, "--all"]
        self.assertIn("Would save", self.batch(*args, "--dry-run"))
        self.assertFalse(self.output.exists())
        self.batch(*args)
        before = self.snapshot()
        self.assertIn("Verified", self.batch("verify"))
        self.batch(*args, "--dry-run", "--refresh-albums")
        self.assertEqual(before, self.snapshot())
        self.catalog.write_text('{"data":[]}')
        msg = self.batch(*args, "--refresh-albums")
        self.assertIn("refresh failed", msg)
        self.assertEqual(msg.count("Kept "), 3)
        self.assertEqual((self.output / ".msr/catalog.json").read_bytes(),
                         before[self.output / ".msr/catalog.json"][2])

    def test_workers_and_duplicate_titles(self):
        self.album["songs"] = [self.songs[0]]
        self.write_catalog(dict(self.album, cid="002"))
        wrapper = self.root / "ffmpeg"
        wrapper.write_text(f"""#!/bin/sh
case "$*" in
  *"声音 1.wav"*)
    touch "$BARRIER/ready-$$"
    for i in $(seq 1 100); do
      count=$(ls "$BARRIER"/ready-* | wc -l)
      [ "$count" -ge 2 ] && break
      sleep 0.03
    done
    [ "$count" -ge 2 ] || exit 1 ;;
esac
exec "{shutil.which('ffmpeg')}" "$@"
""")
        wrapper.chmod(0o755)
        env = dict(os.environ, BARRIER=str(self.root), PATH=f"{self.root}:{os.environ['PATH']}")
        result = self.batch("--catalog", self.catalog, "--all", "--workers", "2", env=env)
        self.assertEqual(result.count("Complete:"), 2)
        self.assertEqual(len(list(self.output.glob("*/第一封信.flac"))), 2)
        self.assertEqual(self.batch("verify").count("Verified"), 2)

    def test_failed_publication_does_not_hide_missing_audio(self):
        wrapper = self.root / "ln"
        wrapper.write_text(f"""#!/bin/sh
case "$*" in
  *"第一封信.flac"*) echo 'No space left on device' >&2; exit 1 ;;
esac
exec "{shutil.which('ln')}" "$@"
""")
        wrapper.chmod(0o755)
        env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}")
        result = self.batch("--catalog", self.catalog, "--all", env=env, success=False)
        self.assertIn("No space", result)
        self.assertFalse((self.folder / FILES[0]).exists())
        self.assertIn(FILES[0], self.batch("verify", success=False))
        self.assertEqual(self.archive().count("Saving "), 3)
        self.verify_media()

    def test_crash_after_link(self):
        wrapper = self.root / "ln"
        wrapper.write_text(f"""#!/bin/sh
"{shutil.which('ln')}" "$@" || exit 1
case "$*" in
  *"第一封信.flac"*) kill -KILL "$PPID" ;;
esac
""")
        wrapper.chmod(0o755)
        env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}")
        run = subprocess.run(self.command("001"), env=env, capture_output=True, timeout=15)
        self.assertEqual(run.returncode, -signal.SIGKILL)
        first = self.folder / FILES[0]
        inode = first.stat().st_ino
        (self.root / "声音 1.wav").unlink()
        self.assertEqual(self.archive().count("Kept "), 1)
        self.assertEqual(first.stat().st_ino, inode)
        self.verify_media()

    def test_failed_album_does_not_stop_sibling(self):
        broken = dict(self.album, name="欠落", cid="002", cover="missing.png")
        self.write_catalog(broken)
        result = self.batch("--catalog", self.catalog, "--albums", "002,001,001",
                            "--workers", "1", success=False)
        self.assertIn("missing.png", result)
        self.assertEqual(result.count("Complete:"), 1)
        self.verify_media()
        self.write_catalog()
        self.archive()
        (self.output / ".msr/catalog.json").unlink()
        self.assertIn("欠落", self.batch("verify", success=False))
        self.assertIn("Verified", self.batch("verify", "--album", ALBUM))

    def test_legacy_duplicate_is_not_adopted(self):
        self.write_catalog(dict(self.album, cid="002"))
        self.folder.mkdir(parents=True)
        (self.output / "completed_albums.json").write_text(json.dumps([ALBUM]))
        before = self.snapshot()
        self.assertIn("Ambiguous legacy", self.archive(success=False))
        self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()

"""Open an isolated local archive with synthetic CJK releases and silent audio."""

import json
import subprocess
import tempfile
from pathlib import Path

TITLES = [
    "酸橙色信笺", "雨上がりの駅", "푸른 새벽", "风穿过街道", "星の航路", "도시의 불빛",
    "海边来信", "夜明けの前に", "여름의 끝", "万家灯火", "白い砂浜", "그림자",
]
TRACKS = ["第一封信", "夜の列車", "푸른 하늘"]
ARTISTS = ["南岸乐团", "月の庭", "새벽 합창단"]


def generate(root):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "anullsrc=r=44100:cl=mono", "-t", "1", root / "sample.wav"], check=True)
    albums = []
    for i, name in enumerate(TITLES):
        cover = f"cover-{i}.png"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size=192x192:rate=1,hue=h={i * 30}", "-frames:v", "1",
                        "-threads", "1", root / cover], check=True)
        artists = [ARTISTS[i % len(ARTISTS)]]
        songs = [{"cid": str(j), "name": title, "artistes": artists, "audio": "sample.wav"}
                 for j, title in enumerate(TRACKS, 1)]
        albums.append({"cid": f"{i + 1:03}", "name": name, "artistes": artists,
                       "cover": cover, "songs": songs})
    catalog = root / "catalog.json"
    catalog.write_text(json.dumps({"data": albums}, ensure_ascii=False), encoding="utf-8")
    return catalog


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="msr-demo-") as tmp:
        root = Path(tmp)
        binary = Path(__file__).resolve().with_name("msr-archiver")
        result = subprocess.run([binary, "--tui", "--catalog", generate(root), "--output", root / "library"])
        raise SystemExit(result.returncode)

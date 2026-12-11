import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as clipkeep  # noqa: E402


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Synthetic clips: a 5 s 'post', a 3 s red 'end card', the post with the end card
    glued on (what TikTok's watermarked download looks like), and an X-style silent GIF mp4."""
    d = tmp_path_factory.mktemp("media")
    p = lambda n: str(d / n)  # noqa: E731
    ff("-f", "lavfi", "-i", "testsrc=d=5:s=540x960:r=30", "-f", "lavfi", "-i", "sine=d=5",
       "-shortest", "-c:v", "libx264", "-c:a", "aac", p("clip.mp4"))
    ff("-f", "lavfi", "-i", "color=red:d=3:s=540x960:r=30", "-f", "lavfi", "-i", "sine=d=3",
       "-shortest", "-c:v", "libx264", "-c:a", "aac", p("outro.mp4"))
    ff("-i", p("clip.mp4"), "-i", p("outro.mp4"), "-filter_complex",
       "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
       "-c:v", "libx264", "-c:a", "aac", p("with_outro.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=d=3:s=301x211:r=20", "-an", "-c:v", "libx264", p("x_gif.mp4"))
    ff("-i", p("x_gif.mp4"), "-vf", "fps=10", p("odd.gif"))
    return {k: p(k) for k in ("clip.mp4", "with_outro.mp4", "x_gif.mp4", "odd.gif")}


@pytest.fixture
def client():
    return clipkeep.app.test_client()


@pytest.fixture
def stub_fetch(monkeypatch):
    """Replace network fetching with a local file."""
    def use(path, is_gif=False, keep=None, title="clip"):
        def fake(url, workdir):
            dst = os.path.join(workdir, "src" + os.path.splitext(path)[1])
            shutil.copy(path, dst)
            return {"src": dst, "is_gif": is_gif, "keep": keep, "title": title}
        monkeypatch.setattr(clipkeep, "fetch", fake)
    return use

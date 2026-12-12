"""Offline byte comparison against the W5 release, including legacy cards."""
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
BASE = "79d64d3aba68f7357d74ed1987a1735b926632fd"


def snapshots():
    from ebsearch import llm
    from ebsearch.citation_eval import fixture_summaries
    from ebsearch.classify.query import REPORT_TYPES
    from ebsearch.config import Config
    from ebsearch.models import ScoredHit, VideoHit
    from ebsearch.render import render_markdown, render_obsidian
    from ebsearch.summarize import fanout
    from ebsearch.synthesize.report import synthesize

    def transport(request, **kwargs):
        if request.data is not None:
            print(request.data.hex())
        else:
            print(request.full_url.encode().hex())
        return io.BytesIO(json.dumps(response).encode())

    def emit(value):
        print(json.dumps(value, ensure_ascii=False).encode().hex())

    with patch("urllib.request.urlopen", transport), patch.object(fanout, "time") as clock, \
            patch("ebsearch.synthesize.report.datetime") as dt:
        clock.time.return_value = 1
        dt.now.return_value = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for kind, asr in itertools.product(("human", "ai", "none"), (False, True)):
            cfg = Config(backend_url="https://jobs.invalid", allow_asr=asr)
            client = Mock()
            segments = [] if kind == "none" else [{"start": 0, "end": 1, "text": "虚构灯箱"}]
            client.fetch_subtitle.return_value = segments, {"id": "BV_SYNTH"}, kind
            hit = VideoHit("BV_SYNTH", url="https://video.invalid/BV_SYNTH")
            response = {"job_id": "j", "status": "done", "result": {"summary": {"tldr": "灯箱"}}}
            item, = fanout.summarize_selected([ScoredHit(hit)], cfg, client=client)
            emit(item.to_dict())

        for name in ("cards", "debate", "long", "sparse"):
            data = json.loads((ROOT / f"tests/fixtures/{name}_research.json").read_text())
            assert data["synthetic"]
            summaries = fixture_summaries(data)
            flags = (False, True)
            for kind, compact, cards, valid in itertools.product(REPORT_TYPES, flags, flags, flags):
                cfg = Config(llm_base_url="https://model.invalid", compress_evidence=compact,
                             evidence_cards=cards)
                raw = json.dumps(data["synthesis"]) if valid else "无法合成"
                response = {"choices": [{"message": {"content": raw}}]}
                result = synthesize(data["topic"], summaries, cfg, report_type=kind,
                                    llm_call=llm.synth_caller(cfg))
                emit(result.to_dict())
                print(render_markdown(result).encode().hex())
                print(render_obsidian(result).encode().hex())


def require_baseline():
    import pytest

    if not shutil.which("git") or subprocess.run(
        ["git", "cat-file", "-e", BASE + "^{commit}"], cwd=ROOT, stderr=subprocess.DEVNULL,
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
    ).returncode:
        message = (f"Missing Git baseline {BASE}. Fetch the branch containing it "
                   "(git fetch origin, or git fetch --unshallow origin for a shallow clone). "
                   "For a source archive only, opt out with EBS_SKIP_MISSING_BASELINE=1.")
        if os.environ.get("EBS_SKIP_MISSING_BASELINE") == "1":
            pytest.skip(message)
        pytest.fail(message)


def test_missing_baseline_requires_explicit_opt_out(monkeypatch):
    import pytest

    monkeypatch.setattr(shutil, "which", lambda _: None)
    for value in ("", "0", "false"):
        monkeypatch.setenv("EBS_SKIP_MISSING_BASELINE", value)
        with pytest.raises(pytest.fail.Exception, match="git fetch"):
            require_baseline()
    monkeypatch.setenv("EBS_SKIP_MISSING_BASELINE", "1")
    with pytest.raises(pytest.skip.Exception, match=BASE):
        require_baseline()


def test_default_bytes(tmp_path):
    require_baseline()
    archive = subprocess.check_output(["git", "archive", "--format=zip", BASE, "ebsearch"],
                                      cwd=ROOT, env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
    with zipfile.ZipFile(io.BytesIO(archive)) as tree:
        tree.extractall(tmp_path)

    def run(folder):
        return subprocess.check_output([sys.executable, "-I", __file__], cwd=folder).splitlines()

    old, new = run(tmp_path), run(ROOT)
    assert len(old) == len(new) == 784
    for i, (a, b) in enumerate(zip(old, new)):
        assert bytes.fromhex(a.decode()) == bytes.fromhex(b.decode()), f"snapshot {i}"
    print(f"{len(old)} identical byte snapshots against {BASE}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    snapshots()

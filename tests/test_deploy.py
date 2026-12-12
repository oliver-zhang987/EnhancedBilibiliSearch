"""Run the deployment shell in a temporary layout without Docker or network."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.fixture
def deploy(tmp_path):
    # Only allow the text and file utilities used by the script. Stub all
    # external services, even if the host has a working Docker installation.
    tools = tmp_path / "bin"
    tools.mkdir()
    for program in ("awk", "cat", "chmod", "cut", "grep", "mkdir", "mv", "tr"):
        (tools / program).symlink_to(shutil.which(program))
    app = tmp_path / "ebsearch"
    app.mkdir()
    (tmp_path / "videosummary").mkdir()
    (tmp_path / "videosummary" / ".env").write_text("VS_API_KEY=backend-marker\n")
    generated = app / ".env"
    generated.write_text("EBS_SERVER_API_KEY=gate-marker\n")
    source = tmp_path / "key file"
    script = (Path(__file__).parents[1] / "deploy" / "deploy.sh").read_text(encoding="utf-8")
    script = script.replace("/opt/", '"$ROOT"/')
    stubs = """
    curl() { :; }
    sleep() { :; }
    docker() {
      if [ "$1" = exec ]; then
        [ "$*" = "exec ebsearch env" ] || return 42
        case "$MODE" in
          failed) cat .env; return 17 ;;
          missing) echo "EBS_LLM_API_KEY=key-marker" ;;
          normal) cat .env ;;
          omit-*) grep -v "^${MODE#omit-}=" .env ;;
          blank-*) grep -v "^${MODE#blank-}=" .env; echo "${MODE#blank-}=  " ;;
        esac
      fi
    }
    """

    def run(contents, mode="normal"):
        source.write_bytes(contents.encode("utf-8"))
        env = {"MODE": mode, "PATH": str(tools), "ROOT": str(tmp_path), "QWEN_ENV_FILE": str(source),
               "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}
        proc = subprocess.run(["/bin/sh", "-s"], input=stubs + script, cwd=tmp_path,
                              env=env, text=True, capture_output=True, timeout=5)
        for marker in ("key-marker", "backend-marker", "gate-marker", "old-marker"):
            assert marker not in proc.stdout + proc.stderr
        assert not (app / "executed").exists()
        return proc, generated.read_text()

    return run


@pytest.mark.parametrize("assignment", [
    "DASHSCOPE_API_KEY=key-marker",
    "DASHSCOPE_API_KEY='key-marker'",
    'DASHSCOPE_API_KEY="key-marker"\r\n',
    "DASHSCOPE_API_KEY=key-marker  \t",
    "DASHSCOPE_API_KEY=key-marker # note",
    "DASHSCOPE_API_KEY='key-marker' # note",
    "export DASHSCOPE_API_KEY=key-marker",
    "  \tDASHSCOPE_API_KEY=key-marker",
    '  export  DASHSCOPE_API_KEY = "key-marker"  # note\r\n',
    "DASHSCOPE_API_KEY=\nDASHSCOPE_API_KEY=key-marker",
    "DASHSCOPE_API_KEY=old-marker\nDASHSCOPE_API_KEY=key-marker",
    "DASHSCOPE_API_KEY=key-marker\n  # DASHSCOPE_API_KEY=old-marker\n\n",
])
def test_literal_key_assignment(deploy, assignment):
    proc, generated = deploy("echo ran > executed\n" + assignment)
    assert proc.returncode == 0
    assert [line for line in generated.splitlines() if line.startswith("EBS_LLM_API_KEY=")] == [
        "EBS_LLM_API_KEY=key-marker"]


def test_quoted_hash_and_equals_are_literal(deploy):
    proc, generated = deploy('DASHSCOPE_API_KEY="key-marker#part==" # ignored')
    assert proc.returncode == 0
    assert "EBS_LLM_API_KEY=key-marker#part==\n" in generated


@pytest.mark.parametrize("contents", [
    "# DASHSCOPE_API_KEY=key-marker\nOTHER_DASHSCOPE_API_KEY=key-marker",
    "DASHSCOPE_API_KEY=   # empty",
    "DASHSCOPE_API_KEY=''",
    "DASHSCOPE_API_KEY=key-marker extra",
    'DASHSCOPE_API_KEY="key-marker end"',
    "DASHSCOPE_API_KEY='key-marker",
    'DASHSCOPE_API_KEY="key-marker"junk',
    "DASHSCOPE_API_KEY=old-marker\nDASHSCOPE_API_KEY=key-marker\tbad",
    "DASHSCOPE_API_KEY=$(echo key-marker > executed)",
])
def test_invalid_key_fails_before_overwriting_environment(deploy, contents):
    proc, generated = deploy(contents)
    assert proc.returncode != 0
    assert "invalid DASHSCOPE_API_KEY" in proc.stderr
    assert generated == "EBS_SERVER_API_KEY=gate-marker\n"


@pytest.mark.parametrize("mode,expected", [("failed", 17), ("missing", 1), ("normal", 0)])
def test_container_environment_check(deploy, mode, expected):
    proc, _ = deploy("DASHSCOPE_API_KEY=key-marker", mode)
    assert proc.returncode == expected
    assert "=== text LLM ===" in proc.stdout
    if mode == "missing":
        for name in ("LLM_BASE_URL", "SYNTH_MODEL", "RERANK_MODEL"):
            assert f"container environment missing or empty: EBS_{name}" in proc.stderr
    if expected:
        assert "EBS_SERVER_API_KEY: set" not in proc.stdout
    else:
        for name in ("LLM_BASE_URL", "SYNTH_MODEL", "RERANK_MODEL"):
            assert f"EBS_{name}=" in proc.stdout


@pytest.mark.parametrize("name", ["EBS_LLM_BASE_URL", "EBS_SYNTH_MODEL", "EBS_RERANK_MODEL"])
@pytest.mark.parametrize("mode", ["omit", "blank"])
def test_container_requires_each_llm_setting(deploy, name, mode):
    proc, _ = deploy("DASHSCOPE_API_KEY=key-marker", f"{mode}-{name}")
    assert proc.returncode == 1
    assert proc.stderr.strip() == f"container environment missing or empty: {name}"
    assert "EBS_SERVER_API_KEY: set" not in proc.stdout

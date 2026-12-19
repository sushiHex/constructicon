"""Fixed Git plumbing for bounded source review operations."""

from __future__ import annotations

import os
import subprocess
from contextlib import suppress
from pathlib import Path
from threading import Timer


def git(
    repository: Path, *arguments: str, literal_paths: bool = True, max_stdout: int | None = None,
    input_data: bytes | None = None, fsync: bool = False,
) -> bytes:
    """Fixed Git operations; no shell, hooks, or ambient Git environment/global config."""

    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0",
                # Git's documented empty protocol allowlist overrides local
                # remote policy too; missing partial-clone blobs must not fetch.
                "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1",
                "GIT_AUTHOR_DATE": "2026-01-01T00:00:00 +0000",
                "GIT_COMMITTER_DATE": "2026-01-01T00:00:00 +0000"})
    command = [
        "git", "--no-pager", *(["--literal-pathspecs"] if literal_paths else []),
        "-C", str(repository), "-c", f"core.hooksPath={os.devnull}",
        "-c", "commit.gpgsign=false", *(["-c", "core.fsync=all"] if fsync else []),
        *arguments,
    ]
    stdin = subprocess.DEVNULL if input_data is None else subprocess.PIPE
    if max_stdout is not None:
        # A tree diff can produce arbitrary output. Read at most one byte past
        # the limit, and keep the deadline active during both read and wait.
        with subprocess.Popen(
            command, env=env, stdin=stdin, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=False,
        ) as process:
            assert process.stdout is not None
            expired: list[bool] = []

            def deadline() -> None:
                # Only a child still running at expiry timed out. Record it
                # before the kill: wait() can return as soon as that lands.
                if process.poll() is None:
                    expired.append(True)
                    process.kill()

            timer = Timer(15, deadline)
            timer.start()
            try:
                if input_data is not None:
                    assert process.stdin is not None
                    # hash-object consumes its bounded input before emitting one ID.
                    # The same deadline bounds a stalled write or flush.
                    with suppress(BrokenPipeError), process.stdin:
                        process.stdin.write(input_data)
                output: bytes = process.stdout.read(max_stdout + 1)
                if len(output) > max_stdout:
                    raise ValueError("review_git_output_exceeded: bounded Git output exceeded")
                code = process.wait()
                if expired:
                    # Whatever status the kill left, the output may be a prefix.
                    raise ValueError(f"review_git_timeout: {arguments[0]} timed out")
                if code:
                    raise ValueError(f"review_git_failed: {arguments[0]} exited {code}")
                return output
            finally:
                timer.cancel()
                timer.join()
                if process.poll() is None:
                    process.kill()
    try:
        result = subprocess.run(command, env=env, capture_output=True, timeout=15, check=False,
                                text=False,
                                stdin=subprocess.DEVNULL if input_data is None else None,
                                input=input_data)
    except subprocess.TimeoutExpired:
        raise ValueError(f"review_git_timeout: {arguments[0]} timed out") from None
    if result.returncode:
        raise ValueError(f"review_git_failed: {arguments[0]} exited {result.returncode}")
    return result.stdout

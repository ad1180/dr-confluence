#!/usr/bin/env python3
"""Build terraform/lambda.zip for the weekly Step Functions job."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build" / "lambda"
ZIP_PATH = ROOT / "terraform" / "lambda.zip"


def main() -> int:
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)
    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--platform",
            "manylinux2014_x86_64",
            "--implementation",
            "cp",
            "--python-version",
            "3.12",
            "--only-binary=:all:",
            "--target",
            str(BUILD),
            "-r",
            str(ROOT / "requirements-lambda.txt"),
        ]
    )
    shutil.copy2(ROOT / "export_space.py", BUILD / "export_space.py")
    shutil.copy2(ROOT / "lambda_handler.py", BUILD / "lambda_handler.py")
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in BUILD.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(BUILD).as_posix())
    print(f"Wrote {ZIP_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

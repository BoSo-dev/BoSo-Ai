"""설치한 패키지가 외부 작업 디렉터리에서도 실행되는지 확인한다."""

import subprocess
import sys


def test_installed_package_runs_outside_repository(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "boso_ai"],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert b"BoSo AI" in result.stdout

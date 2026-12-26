"""Check the actual release checksum step as a downloaded-asset consumer."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

ROOT = Path(__file__).resolve().parents[1]


def test_release_checksums_work_beside_downloaded_assets(tmp_path: Path) -> None:
    workflow = (ROOT / '.github/workflows/published-release-assets.yml').read_text()
    start = workflow.index('      - name: Prepare evidence and immutable checksums\n')
    start = workflow.index('        run: |\n', start) + len('        run: |\n')
    end = workflow.index('      - name:', start)
    script = textwrap.dedent(workflow[start:end])
    staging = tmp_path / 'release-dist'
    staging.mkdir()
    (staging / 'base_cli_demo-0.3.0-py3-none-any.whl').write_bytes(b'wheel fixture')
    (staging / 'base_cli_demo-0.3.0.tar.gz').write_bytes(b'sdist fixture')
    evidence = staging / 'compatibility-evidence' / 'fixture'
    evidence.mkdir(parents=True)
    (evidence / 'compatibility.txt').write_text('fixture compatibility evidence\n')

    # Keep the workflow executable on macOS without requiring GNU coreutils.
    # This boundary adapter preserves sha256sum's filenames and digest format.
    tool_dir = tmp_path / 'tools'
    tool_dir.mkdir()
    checksum = tool_dir / 'sha256sum'
    checksum.write_text('#!' + sys.executable + '\n' + textwrap.dedent('''\
        import hashlib, pathlib, sys
        for filename in sys.argv[1:]:
            if filename == "--":
                continue
            print(hashlib.sha256(pathlib.Path(filename).read_bytes()).hexdigest() + '  ' + filename)
        '''))
    checksum.chmod(0o755)
    result = subprocess.run(['bash', '-c', script], cwd=tmp_path, text=True,
                            capture_output=True, check=False,
                            env=dict(os.environ, RELEASE_TAG='v0.3.0',
                                     PATH=str(tool_dir) + os.pathsep + os.environ['PATH']))
    assert result.returncode == 0, result.stderr
    download = tmp_path / 'download'
    download.mkdir()
    for asset in staging.iterdir():
        if asset.is_file():
            shutil.copyfile(asset, download / asset.name)
    entries = [line.split(maxsplit=1) for line in (download / 'SHA256SUMS.txt').read_text().splitlines()]
    assert {name for _, name in entries} == {
        'base_cli_demo-0.3.0-py3-none-any.whl', 'base_cli_demo-0.3.0.tar.gz', 'COMPATIBILITY.txt'}
    for digest, name in entries:
        assert hashlib.sha256((download / name).read_bytes()).hexdigest() == digest

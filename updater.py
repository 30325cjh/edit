import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QThread, Signal

APP_VERSION = "dev"
REPOSITORY = "30325cjh/edit"
RELEASE_TAG = "latest"
ASSET_NAME = "GeminiVideoStudio-Windows.zip"


class ReleaseChecker(QThread):
    completed_check = Signal(dict)
    failed = Signal(str)

    def __init__(self, current_version, parent=None):
        super().__init__(parent)
        self.current_version = current_version

    def run(self):
        try:
            url = f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{RELEASE_TAG}"
            request = urllib.request.Request(
                url,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "GeminiVideoStudio-Updater",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                release = json.loads(response.read().decode("utf-8"))

            version = str(release.get("name") or release.get("tag_name") or "")
            asset = next(
                (item for item in release.get("assets", []) if item.get("name") == ASSET_NAME),
                None,
            )
            if not asset:
                raise RuntimeError("최신 배포 파일을 찾지 못했습니다.")

            download_url = asset.get("browser_download_url", "")
            parsed = urlparse(download_url)
            if parsed.scheme != "https" or not parsed.hostname or not (
                parsed.hostname == "github.com"
                or parsed.hostname.endswith(".github.com")
                or parsed.hostname.endswith(".githubusercontent.com")
            ):
                raise RuntimeError("GitHub 배포 파일 주소가 올바르지 않습니다.")

            self.completed_check.emit(
                {
                    "version": version,
                    "download_url": download_url,
                    "update": version != self.current_version,
                }
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDownloader(QThread):
    progress = Signal(int)
    ready = Signal(str, str)
    failed = Signal(str)

    def __init__(self, download_url, parent=None):
        super().__init__(parent)
        self.download_url = download_url

    def run(self):
        work_dir = None
        try:
            work_dir = tempfile.mkdtemp(prefix="GeminiVideoStudio-update-")
            work_path = Path(work_dir)
            archive_path = work_path / ASSET_NAME
            request = urllib.request.Request(
                self.download_url,
                headers={"User-Agent": "GeminiVideoStudio-Updater"},
            )

            with urllib.request.urlopen(request, timeout=60) as response:
                total = int(response.headers.get("Content-Length", "0") or 0)
                received = 0
                with archive_path.open("wb") as output:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        received += len(chunk)
                        if total > 0:
                            self.progress.emit(min(100, int(received * 100 / total)))

            stage_dir = work_path / "new-version"
            stage_dir.mkdir()
            root = stage_dir.resolve()

            with zipfile.ZipFile(archive_path, "r") as archive:
                members = archive.infolist()
                if len(members) > 5000:
                    raise RuntimeError("업데이트 파일의 항목 수가 너무 많습니다.")
                expanded_size = sum(item.file_size for item in members)
                if expanded_size > 2 * 1024 * 1024 * 1024:
                    raise RuntimeError("업데이트 파일 크기가 허용 범위를 초과합니다.")

                for item in members:
                    destination = (stage_dir / item.filename).resolve()
                    try:
                        destination.relative_to(root)
                    except ValueError:
                        raise RuntimeError("안전하지 않은 파일 경로가 포함된 업데이트입니다.")
                archive.extractall(stage_dir)

            executable = stage_dir / "GeminiVideoStudio.exe"
            if not executable.is_file() or not (stage_dir / "_internal").is_dir():
                raise RuntimeError("업데이트 압축 파일의 구조가 올바르지 않습니다.")

            self.progress.emit(100)
            self.ready.emit(str(stage_dir), str(work_path))
        except Exception as exc:
            if work_dir:
                shutil.rmtree(work_dir, ignore_errors=True)
            self.failed.emit(str(exc))


def launch_replacement(stage_dir, work_dir, install_dir, parent_pid):
    """Start a detached PowerShell helper that replaces app files after this process exits."""
    script = r"""
param(
    [int]$ParentPid,
    [string]$InstallDir,
    [string]$StageDir,
    [string]$WorkDir
)
$ErrorActionPreference = 'Stop'
$backupDir = Join-Path $WorkDir 'backup'
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
$names = @((Get-ChildItem -LiteralPath $StageDir -Force | ForEach-Object { $_.Name }))
try {
    while (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue) {
        Start-Sleep -Milliseconds 400
    }

    foreach ($name in $names) {
        $target = Join-Path $InstallDir $name
        if (Test-Path -LiteralPath $target) {
            Move-Item -LiteralPath $target -Destination (Join-Path $backupDir $name) -Force
        }
    }
    foreach ($name in $names) {
        Move-Item -LiteralPath (Join-Path $StageDir $name) -Destination (Join-Path $InstallDir $name) -Force
    }

    Start-Process -FilePath (Join-Path $InstallDir 'GeminiVideoStudio.exe') -WorkingDirectory $InstallDir
    Start-Sleep -Seconds 3
    Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
}
catch {
    foreach ($name in $names) {
        $target = Join-Path $InstallDir $name
        if (Test-Path -LiteralPath $target) {
            Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction SilentlyContinue
        }
        $backup = Join-Path $backupDir $name
        if (Test-Path -LiteralPath $backup) {
            Move-Item -LiteralPath $backup -Destination $target -Force -ErrorAction SilentlyContinue
        }
    }
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show(
        ("업데이트를 적용하지 못했습니다. 기존 파일은 가능한 범위에서 복구했습니다." + [Environment]::NewLine + $_.Exception.Message),
        "Gemini Video Studio 업데이트"
    ) | Out-Null
}
"""
    temp_script = Path(tempfile.gettempdir()) / "gvs_update_apply.ps1"
    temp_script.write_text(script, encoding="utf-8-sig")

    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(temp_script),
            "-ParentPid",
            str(parent_pid),
            "-InstallDir",
            str(install_dir),
            "-StageDir",
            str(stage_dir),
            "-WorkDir",
            str(work_dir),
        ],
        cwd=tempfile.gettempdir(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startupinfo=startup,
        creationflags=flags,
        close_fds=True,
    )

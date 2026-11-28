"""Forward Steam's launch command and open a separate Scout overlay session."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import ctypes
import logging
import os
from pathlib import Path
import subprocess
import sys


SILENT_START = "--silent-if-running"

# Obtain the shell owned by the desktop Explorer process. Using a shell object
# created in this process can leave Scout in Steam's tracked game process tree.
_DESKTOP_LAUNCH = """
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject Shell.Application
$hwnd = 0
$desktop = $shell.Windows().FindWindowSW(0, $null, 8, [ref]$hwnd, 1)
if ($null -eq $desktop) { throw 'Desktop shell unavailable' }
$desktop.Document.Application.ShellExecute(
    $env:BA_SCOUT_DESKTOP_FILE,
    $env:BA_SCOUT_DESKTOP_ARGUMENTS,
    $env:BA_SCOUT_DESKTOP_DIRECTORY,
    'open',
    1)
"""


def steam_launch_options(executable: Path) -> str:
    return f'"{executable.resolve()}" --steam-launch -- %command%'


def _game_environment() -> dict[str, str]:
    # Steam's command receives its own variables, without this bootloader's
    # private state. Normal app startup changes are applied after dispatch.
    return {
        name: value for name, value in os.environ.items()
        if not name.upper().startswith("_PYI_") and name.upper() != "PYINSTALLER_RESET_ENVIRONMENT"
    }


@contextmanager
def _external_dll_search():
    """Undo PyInstaller's inherited DLL directory while starting external programs."""
    if not getattr(sys, "frozen", False):
        yield
        return
    set_directory = ctypes.WinDLL("kernel32", use_last_error=True).SetDllDirectoryW
    set_directory.argtypes = (ctypes.c_wchar_p,)
    set_directory.restype = ctypes.c_int
    if not set_directory(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        set_directory(sys._MEIPASS)


def _powershell() -> Path:
    return Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def _powershell_command(script: str) -> list[str]:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return ["-NoLogo", "-NoProfile", "-NonInteractive", "-Sta", "-EncodedCommand", encoded]


def _run_from_desktop(executable: Path, arguments: str, directory: Path) -> None:
    temp = directory / "tmp"
    temp.mkdir(exist_ok=True)
    environment = _game_environment()
    environment.update(
        BA_SCOUT_DESKTOP_FILE=str(executable),
        BA_SCOUT_DESKTOP_ARGUMENTS=arguments,
        BA_SCOUT_DESKTOP_DIRECTORY=str(directory),
        TEMP=str(temp),
        TMP=str(temp),
        PSModuleAnalysisCachePath=str(temp / "powershell-module-cache"),
    )
    subprocess.run(
        [str(_powershell()), *_powershell_command(_DESKTOP_LAUNCH)],
        env=environment, cwd=directory, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=8,
    )


def launch_steam_game(arguments: list[str], executable: Path) -> int:
    """Launch the exact game selected by Steam and return its exit status."""
    if len(arguments) < 2 or arguments[0] != "--" or not arguments[1]:
        raise ValueError("Steam launch options must pass the game's command after --.")
    game = arguments[1:]
    executable = executable.resolve()
    if Path(game[0]).resolve() == executable:
        raise ValueError("Steam supplied Scout itself as the game command.")

    with _external_dll_search(), subprocess.Popen(game, env=_game_environment()) as process:
        try:
            _run_from_desktop(executable, SILENT_START, executable.parent)
        except (OSError, subprocess.SubprocessError):
            logging.getLogger(__name__).warning("Could not open the Scout overlay", exc_info=True)
        return process.wait()

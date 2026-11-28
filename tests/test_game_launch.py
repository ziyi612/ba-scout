from pathlib import Path
import os
import subprocess
import unittest
from unittest.mock import MagicMock, Mock, patch

from ba_scout import game_launch


class SteamLaunchTests(unittest.TestCase):
    def test_options_keep_command_placeholder_outside_quotes(self):
        executable = Path("F:/BA Scout/BA-Scout.exe")
        self.assertEqual(
            game_launch.steam_launch_options(executable),
            f'"{executable.resolve()}" --steam-launch -- %command%',
        )

    def test_game_starts_first_preserves_arguments_and_environment_and_returns_exit_code(self):
        executable = Path("F:/BA Scout/BA-Scout.exe").resolve()
        original = [r"F:\Game Library\EACLauncher.exe", "--play-online", "argument with spaces", ""]
        process = Mock()
        process.wait.return_value = 23
        calls = MagicMock()
        calls.popen.return_value.__enter__.return_value = process
        calls.attach_mock(process.wait, "wait")
        with patch.dict(os.environ, {"SteamAppId": "1604270", "_PYI_ARCHIVE_FILE": "scout",
                                    "PYINSTALLER_RESET_ENVIRONMENT": "1"}, clear=True), \
                patch.object(game_launch.subprocess, "Popen", calls.popen), \
                patch.object(game_launch, "_run_from_desktop", calls.scout):
            self.assertEqual(game_launch.launch_steam_game(["--", *original], executable), 23)
        order = [entry[0] for entry in calls.mock_calls]
        self.assertLess(order.index("popen"), order.index("scout"))
        self.assertLess(order.index("scout"), order.index("wait"))
        calls.popen.assert_called_once_with(original, env={("STEAMAPPID" if os.name == "nt" else "SteamAppId"): "1604270"})
        calls.scout.assert_called_once_with(executable, game_launch.SILENT_START, executable.parent)
        process.wait.assert_called_once_with()

    def test_scout_failure_does_not_change_game_exit_code(self):
        process = Mock()
        process.wait.return_value = 4
        process_manager = Mock()
        process_manager.__enter__ = Mock(return_value=process)
        process_manager.__exit__ = Mock(return_value=False)
        timeout = subprocess.TimeoutExpired("powershell", 8)
        with patch.object(game_launch.subprocess, "Popen", return_value=process_manager), \
                patch.object(game_launch, "_run_from_desktop", side_effect=timeout), \
                self.assertLogs(game_launch.__name__, level="WARNING"):
            self.assertEqual(
                game_launch.launch_steam_game(["--", "game.exe"], Path("F:/BA-Scout.exe")),
                4,
            )
        process.wait.assert_called_once_with()

    def test_missing_game_and_loop_are_rejected_without_starting_process(self):
        executable = Path("F:/BA-Scout.exe")
        with patch.object(game_launch.subprocess, "Popen") as launch:
            for arguments in ([], ["game.exe"], ["--"], ["--", ""], ["--", str(executable)]):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    game_launch.launch_steam_game(arguments, executable)
        launch.assert_not_called()

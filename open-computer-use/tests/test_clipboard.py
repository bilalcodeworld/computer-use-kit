from __future__ import annotations

from unittest.mock import MagicMock, patch

from open_computer_use.backends.input_utils import preserve_clipboard, restore_clipboard


class TestPreserveClipboard:
    def test_returns_none_when_pyperclip_unavailable(self):
        with patch.dict("sys.modules", {"pyperclip": None}):
            result = preserve_clipboard()
            assert result is None

    def test_returns_text_when_pyperclip_available(self):
        mock_pc = MagicMock()
        mock_pc.paste.return_value = "saved text"
        with patch.dict("sys.modules", {"pyperclip": mock_pc}):
            result = preserve_clipboard()
            assert result == "saved text"

    def test_returns_none_on_pyperclip_exception(self):
        mock_pc = MagicMock()
        mock_pc.paste.side_effect = Exception("no clipboard")
        with patch.dict("sys.modules", {"pyperclip": mock_pc}):
            result = preserve_clipboard()
            assert result is None


class TestRestoreClipboard:
    def test_handles_none_gracefully(self):
        restore_clipboard(None)  # should not crash

    def test_restores_text(self):
        mock_pc = MagicMock()
        with patch.dict("sys.modules", {"pyperclip": mock_pc}):
            restore_clipboard("saved")
            mock_pc.copy.assert_called_once_with("saved")

    def test_handles_exception_on_restore(self):
        mock_pc = MagicMock()
        mock_pc.copy.side_effect = Exception("fail")
        with patch.dict("sys.modules", {"pyperclip": mock_pc}):
            restore_clipboard("saved")  # should not crash


class TestClipboardPasteIntegration:
    def _run(self, text, clipboard_ok=True):
        from unittest.mock import MagicMock, patch

        from open_computer_use.backends import input_utils

        mock_pc = MagicMock()
        mock_pc.paste.return_value = "original"
        mock_pc.copy.return_value = clipboard_ok
        mock_pyautogui = MagicMock()
        with patch.dict("sys.modules", {"pyperclip": mock_pc}), \
                patch.object(input_utils, "require_pyautogui", return_value=mock_pyautogui):
            input_utils.run_clipboard_paste(text)
        return mock_pc, mock_pyautogui

    def test_type_text_preserves_clipboard(self):
        mock_pc, pyautogui = self._run("hello")
        mock_pc.copy.assert_any_call("hello")
        assert mock_pc.copy.call_args_list[-1].args == ("original",)
        pyautogui.hotkey.assert_called_once_with("command", "v")

    def test_type_text_restores_unicode_clipboard(self):
        mock_pc, pyautogui = self._run("h\u00e9llo \U0001f600\nsecond line")
        assert mock_pc.copy.call_args_list[-1].args == ("original",)
        pyautogui.write.assert_not_called()

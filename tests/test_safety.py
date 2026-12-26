import unittest

from deskagent.config import SafetyConfig
from deskagent.platform.base import WindowInfo
from deskagent.safety.policy import ActionBlocked, ConfirmationRequired, SafetyPolicy
from deskagent.schema import ClickAction, DoneAction, HotkeyAction, TypeAction


class SafetyTests(unittest.TestCase):
    def test_blocked_and_allowlist(self) -> None:
        policy = SafetyPolicy(SafetyConfig(blocked_apps=["1Password", "KeePass"]))
        self.assertTrue(policy.is_blocked_app(WindowInfo("Vault", "1Password")))
        self.assertFalse(policy.is_blocked_app(WindowInfo("Editor", "Notepad")))
        with self.assertRaises(ActionBlocked):
            policy.check(ClickAction(type="click", x=10, y=10), WindowInfo("Vault", "1Password"))
        allow = SafetyPolicy(SafetyConfig(allow_only_apps=["Notepad"]))
        self.assertTrue(allow.is_blocked_app(WindowInfo("Browser", "Chrome")))
        self.assertFalse(allow.is_blocked_app(WindowInfo("Untitled", "Notepad")))

    def test_confirm_rules(self) -> None:
        policy = SafetyPolicy(
            SafetyConfig(
                confirm_before_action=True,
                confirm_patterns=[r"(?i)rm\s+-rf"],
                require_confirm_on_hotkeys=["enter", "ctrl+enter"],
            )
        )
        self.assertIsNotNone(policy.requires_confirmation(TypeAction(type="type", text="rm -rf /tmp/x")))
        self.assertIsNone(policy.requires_confirmation(TypeAction(type="type", text="hello")))
        self.assertIsNotNone(policy.requires_confirmation(HotkeyAction(type="hotkey", keys=["ctrl", "enter"])))
        self.assertIsNone(policy.requires_confirmation(DoneAction(type="done")))
        self.assertIsNotNone(
            policy.requires_confirmation(
                ClickAction(type="click", x=10, y=10), WindowInfo("PowerShell", "WindowsTerminal")
            )
        )
        with self.assertRaises(ConfirmationRequired):
            policy.check(TypeAction(type="type", text="sudo rm -rf /"))
        rules = SafetyConfig(confirm_before_action=True, confirm_patterns=[r"(?i)sudo"])
        approved = SafetyPolicy(rules, confirm_callback=lambda _: True)
        approved.check(TypeAction(type="type", text="sudo rm -rf /"))
        denied = SafetyPolicy(rules, confirm_callback=lambda _: False)
        with self.assertRaises(ActionBlocked):
            denied.check(TypeAction(type="type", text="sudo rm -rf /"))


if __name__ == "__main__":
    unittest.main()

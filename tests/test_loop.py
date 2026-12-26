import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from deskagent.capture.base import Frame, ScreenCapture
from deskagent.config import ProviderConfig, load_config
from deskagent.core.loop import AgentLoop
from deskagent.geometry import CaptureRegion
from deskagent.platform.base import PlatformBackend, WindowInfo
from deskagent.providers.base import AgentRequest, LLMProvider
from deskagent.safety.killswitch import KillSwitch
from deskagent.safety.policy import SafetyPolicy
from deskagent.schema import AgentTurn, ClickAction, DoneAction

ROOT = Path(__file__).resolve().parents[1]


class FakeCapture(ScreenCapture):
    def __init__(self) -> None:
        self.n = 0
        self.region = CaptureRegion(0, 0, 160, 90)
        self.grabs = 0

    def virtual_region(self) -> CaptureRegion:
        return self.region

    def monitors(self):
        return [(1, self.region, True)]

    def target_region(self, config):
        return self.region

    def grab(self, region: CaptureRegion) -> Frame:
        self.grabs += 1
        img = Image.new("RGB", (region.width, region.height), (10, 10, 10))
        offset = (self.n * 10) % 60
        ImageDraw.Draw(img).rectangle((offset, 10, offset + 50, 50), fill=(255, 0, 0))
        self.n += 1
        return Frame(image=img, region=region)


class FakeBackend(PlatformBackend):
    name = "fake"

    def __init__(self) -> None:
        self.events: list[tuple] = []

    def virtual_desktop(self) -> CaptureRegion:
        return CaptureRegion(0, 0, 160, 90)

    def foreground_window(self) -> WindowInfo | None:
        return None

    def find_window(self, title_contains: str) -> WindowInfo | None:
        return None

    def move_mouse(self, x: int, y: int) -> None:
        self.events.append(("move", x, y))

    def mouse_button(self, button: str, down: bool, x=None, y=None) -> None:
        self.events.append(("button", button, down, x, y))

    def scroll(self, direction, amount, unit, x=None, y=None) -> None:
        self.events.append(("scroll", direction, amount))

    def key_down(self, key: str) -> None:
        self.events.append(("key_down", key))

    def key_up(self, key: str) -> None:
        self.events.append(("key_up", key))

    def type_text(self, text: str, interval_ms: int = 0) -> None:
        self.events.append(("type", text))


class FakeProvider(LLMProvider):
    name = "fake"

    def __init__(self) -> None:
        super().__init__(ProviderConfig(base_url="http://x", model="fake"))
        self.calls = 0

    async def decide(self, request: AgentRequest) -> AgentTurn:
        self.calls += 1
        if self.calls == 1:
            return AgentTurn(actions=[ClickAction(type="click", x=500, y=500)])
        return AgentTurn(actions=[DoneAction(type="done", summary="All done")])


class FakeKillSwitch(KillSwitch):
    def arm(self) -> None:
        pass

    def stop(self) -> None:
        pass


class LoopTests(unittest.TestCase):
    def test_loop_executes_actions_and_stops_on_done(self) -> None:
        cfg = load_config(ROOT / "config.example.yaml", load_env=False)
        cfg.capture.fps = 50.0
        cfg.capture.min_send_interval_ms = 0
        cfg.capture.max_quiet_s = 0.5
        cfg.capture.scale = 0.5
        cfg.agent.pre_action_delay_ms = 0
        cfg.agent.action_delay_ms = 0
        cfg.agent.post_action_settle_ms = 0
        cfg.agent.max_steps = 5
        cfg.overlay.enabled = False

        capture = FakeCapture()
        backend = FakeBackend()
        provider = FakeProvider()
        loop = AgentLoop(
            cfg,
            provider=provider,
            capture=capture,
            backend=backend,
            killswitch=FakeKillSwitch(),
            policy=SafetyPolicy(cfg.safety),
        )
        result = loop.run()
        self.assertEqual(result.reason, "done")
        self.assertEqual(result.steps, 2)
        self.assertEqual(result.summary, "All done")
        self.assertIn(("button", "left", True, 80, 45), backend.events)
        self.assertIn(("button", "left", False, None, None), backend.events)
        self.assertEqual(provider.calls, 2)


if __name__ == "__main__":
    unittest.main()

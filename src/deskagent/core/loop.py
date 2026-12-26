"""Real-time capture → decide → act loop with cancellation and step budgets."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from ..capture.base import Frame, ScreenCapture
from ..capture.diff import FrameDiffer
from ..capture.encode import EncodedFrame, encode_frame
from ..config import AppConfig
from ..control.executor import ActionExecutor
from ..debug.recorder import DebugRecorder
from ..overlay.overlay import OverlayController
from ..platform.base import PlatformBackend
from ..providers.base import AgentRequest, LLMProvider, ProviderError
from ..safety.killswitch import KillSwitch
from ..safety.policy import SafetyPolicy
from ..schema import AgentTurn, DoneAction
from .state import AgentState, StateMachine, StatusSnapshot

log = logging.getLogger("deskagent.loop")


@dataclass(frozen=True)
class LoopResult:
    steps: int
    reason: str  # "done" | "kill_switch" | "max_steps" | "error"
    summary: str = ""


class _KillSwitchTriggered(Exception):
    pass


class AgentLoop:
    """Orchestrates screen streaming, model decisions, and safe execution."""

    def __init__(
        self,
        config: AppConfig,
        *,
        provider: LLMProvider,
        capture: ScreenCapture,
        backend: PlatformBackend,
        killswitch: KillSwitch,
        policy: SafetyPolicy,
        overlay: OverlayController | None = None,
        recorder: DebugRecorder | None = None,
        on_status: Callable[[StatusSnapshot], None] | None = None,
        goal: str | None = None,
    ) -> None:
        self.config = config
        self.provider = provider
        self.capture = capture
        self.backend = backend
        self.killswitch = killswitch
        self.policy = policy
        self.overlay = overlay
        self.recorder = recorder
        self.on_status = on_status
        self.goal = goal if goal is not None else config.agent.goal
        self.state = StateMachine(provider.name)
        self.history: deque[EncodedFrame] = deque(maxlen=config.capture.max_frame_history)

    def run(self) -> LoopResult:
        return asyncio.run(self.run_async())

    def _set_state(self, state: AgentState, detail: str = "", **kwargs: object) -> None:
        snap = self.state.transition(state, detail, **kwargs)
        log.info("[%s] %s", snap.state.value.upper(), detail or "-")
        if self.on_status:
            try:
                self.on_status(snap)
            except Exception:
                log.exception("Status callback failed")
        if self.overlay is not None:
            self.overlay.set_status(snap.state, detail)

    async def _await_or_kill(self, coro: object, label: str) -> object:
        task = asyncio.ensure_future(coro)  # type: ignore[arg-type]
        while not task.done():
            if self.killswitch.triggered:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                raise _KillSwitchTriggered(label)
            await asyncio.sleep(0.05)
        return task.result()

    def _encode(self, frame: Frame) -> EncodedFrame:
        return encode_frame(
            frame,
            scale=self.config.capture.scale,
            max_width=self.config.capture.max_width,
            image_format=self.config.capture.format,
            quality=self.config.capture.quality,
        )

    async def run_async(self) -> LoopResult:
        agent_cfg = self.config.agent
        capture_cfg = self.config.capture
        region = self.capture.target_region(capture_cfg)
        differ = FrameDiffer(
            threshold=capture_cfg.diff_threshold,
            changed_ratio=capture_cfg.diff_changed_ratio,
            min_interval_ms=capture_cfg.min_send_interval_ms,
        )
        executor = ActionExecutor(
            backend=self.backend,
            region=region,
            config=agent_cfg,
            policy=self.policy,
            killswitch=self.killswitch,
            overlay=self.overlay,
            recorder=self.recorder,
            reticle_ms=self.config.overlay.reticle_ms,
        )
        frame_interval = 1.0 / capture_cfg.fps
        action_history: list[dict[str, object]] = []
        steps = 0

        self.killswitch.arm()
        self._set_state(AgentState.WATCHING, "Streaming screen (diff-gated)", turn=0)
        try:
            while not self.killswitch.triggered and steps < agent_cfg.max_steps:
                # Capture loop: only changed frames proceed to the model. A quiet
                # heartbeat ensures a static screen never stalls the agent forever.
                frame: Frame | None = None
                diff_score = 0.0
                poll_start = time.monotonic()
                quiet_deadline = poll_start + capture_cfg.max_quiet_s
                while not self.killswitch.triggered:
                    candidate = self.capture.grab(region)
                    changed, score = differ.is_changed(candidate)
                    diff_score = score.mad
                    if changed or time.monotonic() >= quiet_deadline:
                        frame = candidate
                        break
                    await asyncio.sleep(frame_interval)
                if frame is None or self.killswitch.triggered:
                    break

                encoded = self._encode(frame)
                if encoded.data:
                    self.history.append(encoded)
                if self.recorder:
                    self.recorder.record_frame(encoded, label=f"turn-{steps:03d}")
                self._set_state(
                    AgentState.THINKING,
                    f"Analyzing frame ({encoded.width}x{encoded.height}, ~{encoded.approx_tokens} tokens)",
                    diff=diff_score,
                    fps=1.0 / max(1e-6, time.monotonic() - poll_start),
                    turn=steps,
                )

                request = AgentRequest(
                    frame=encoded,
                    system_prompt=agent_cfg.system_prompt,
                    goal=self.goal,
                    history=list(self.history)[:-1],
                    action_history=action_history,
                    turn=steps,
                    status=self.state.status.detail,
                )
                try:
                    turn = await asyncio.wait_for(
                        self._await_or_kill(self.provider.decide(request), "provider"),
                        timeout=agent_cfg.step_timeout_s,
                    )
                except _KillSwitchTriggered:
                    break
                except asyncio.TimeoutError:
                    log.warning("Provider step %s timed out", steps)
                    turn = AgentTurn(
                        thinking="Provider timed out", status="Retrying next frame", actions=[]
                    )
                except ProviderError as exc:
                    log.error("Provider error: %s", exc)
                    self._set_state(AgentState.WATCHING, f"Provider error: {str(exc)[:80]}")
                    await asyncio.sleep(min(2.0, frame_interval * 2))
                    continue

                if self.recorder:
                    self.recorder.record_event({"turn": steps, "response": turn.model_dump()})
                self._set_state(AgentState.ACTING, turn.status or turn.thinking[:80] or "Executing actions")

                for action in turn.actions[: agent_cfg.max_actions_per_turn]:
                    if self.killswitch.triggered:
                        break
                    result = executor.execute(action)
                    action_history.append(
                        {"type": action.type, "ok": result.ok, "detail": result.detail}
                    )
                    if isinstance(action, DoneAction):
                        self._set_state(AgentState.STOPPED, action.summary or "Goal completed")
                        return LoopResult(steps=steps + 1, reason="done", summary=action.summary)
                    if result.skipped and result.detail.startswith("Stopped"):
                        break

                if self.killswitch.triggered:
                    break
                steps += 1
                try:
                    await self._await_or_kill(
                        asyncio.sleep(agent_cfg.post_action_settle_ms / 1000.0), "settle"
                    )
                except _KillSwitchTriggered:
                    break

            reason = "kill_switch" if self.killswitch.triggered else "max_steps"
            self._set_state(AgentState.STOPPED, f"Stopped ({reason}) after {steps} step(s)")
            return LoopResult(steps=steps, reason=reason)
        finally:
            self.killswitch.stop()
            if self.overlay is not None:
                self.overlay.clear()
            self.capture.close()
            await self.provider.close()

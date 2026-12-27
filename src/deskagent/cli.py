"""Command-line entry point for deskagent."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import json
import logging
import sys
import threading
from pathlib import Path

from .capture.diff import frame_signature
from .capture.screen import MSSScreenCapture
from .config import AppConfig, load_config
from .core.loop import AgentLoop, LoopResult
from .debug.recorder import DebugRecorder
from .logging import configure_logging
from .overlay.overlay import OverlayController
from .platform import get_platform_backend
from .providers.base import ProviderError
from .providers.registry import create_provider
from .safety.killswitch import KillSwitch
from .safety.policy import SafetyPolicy
from .schema import tool_parameters

log = logging.getLogger("deskagent.cli")


def _load(args: argparse.Namespace) -> AppConfig:
    try:
        cfg = load_config(args.config)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(f"Configuration error: {exc}\nCopy config.example.yaml to config.yaml first.")
    if args.debug:
        cfg.debug.enabled = True
    if args.confirm:
        cfg.safety.confirm_before_action = True
    if args.no_overlay:
        cfg.overlay.enabled = False
    return cfg


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, default=None, help="Path to config.yaml")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging (and configured debug writes)")
    parser.add_argument("--confirm", action="store_true", help="Require confirmation for sensitive actions")
    parser.add_argument("--no-overlay", action="store_true", help="Disable the interactive overlay")


def _build_loop(cfg: AppConfig, overlay: OverlayController, goal: str | None = None) -> AgentLoop:
    backend = get_platform_backend()
    provider = create_provider(cfg)
    capture = MSSScreenCapture()
    recorder = DebugRecorder(cfg.debug)
    killswitch = KillSwitch(cfg.safety.esc_double_window_ms)
    policy = SafetyPolicy(
        cfg.safety,
        confirm_callback=(overlay.confirm if cfg.safety.confirm_before_action else None),
    )
    return AgentLoop(
        cfg,
        provider=provider,
        capture=capture,
        backend=backend,
        killswitch=killswitch,
        policy=policy,
        overlay=overlay if cfg.overlay.enabled else None,
        recorder=recorder,
        goal=goal,
    )


def cmd_run(args: argparse.Namespace) -> int:
    cfg = _load(args)
    configure_logging(cfg.debug)
    overlay = OverlayController(cfg.overlay)
    overlay_ready = overlay.start()  # Must be on the main thread for macOS Qt.
    loop = _build_loop(cfg, overlay, goal=args.goal)
    outcome: dict[str, object] = {}

    def worker() -> None:
        try:
            outcome["result"] = loop.run()
        except Exception as exc:
            outcome["error"] = exc
            log.exception("Agent loop crashed")
        finally:
            overlay.quit()
            loop.killswitch.trigger("Run finished")

    thread = threading.Thread(target=worker, name="deskagent-loop", daemon=True)
    try:
        thread.start()
        if overlay_ready:
            overlay.run_event_loop()
        else:
            while thread.is_alive():
                thread.join(timeout=0.2)
    except KeyboardInterrupt:
        log.warning("Ctrl+C received; triggering kill-switch")
        loop.killswitch.trigger("Ctrl+C")
        thread.join(timeout=5)

    thread.join(timeout=10)
    if "error" in outcome:
        print(f"Error: {outcome['error']}", file=sys.stderr)
        return 1
    result: LoopResult | None = outcome.get("result")  # type: ignore[assignment]
    if result:
        print(f"Finished: {result.reason} after {result.steps} step(s)" + (f" — {result.summary}" if result.summary else ""))
    return 0


def cmd_once(args: argparse.Namespace) -> int:
    """Capture one frame; optionally ask the provider for actions without executing them."""
    cfg = _load(args)
    configure_logging(cfg.debug)
    capture = MSSScreenCapture()
    backend = get_platform_backend()
    backend.set_dpi_awareness()
    region = capture.target_region(cfg.capture)
    frame = capture.grab(region)
    from .capture.encode import encode_frame

    encoded = encode_frame(
        frame,
        scale=cfg.capture.scale,
        max_width=cfg.capture.max_width,
        image_format=cfg.capture.format,
        quality=cfg.capture.quality,
    )
    signature = frame_signature(frame.image)
    window = backend.foreground_window()
    print(
        json.dumps(
            {
                "region": vars(region),
                "source": [frame.width, frame.height],
                "encoded": [encoded.width, encoded.height],
                "format": encoded.mime,
                "bytes": len(encoded.data),
                "approx_tokens": encoded.approx_tokens,
                "signature_mean": round(float(signature.mean()), 4),
                "foreground_window": (asdict(window) if window else None),
                "kill_switch": "Esc twice",
                "frames_written_to_disk": False,
            },
            indent=2,
            default=str,
        )
    )
    capture.close()
    if not args.decide:
        return 0

    provider = create_provider(cfg)
    from .providers.base import AgentRequest

    request = AgentRequest(
        frame=encoded,
        system_prompt=cfg.agent.system_prompt,
        goal=args.goal or cfg.agent.goal,
        turn=0,
    )
    async def _decide_and_close():
        try:
            return await provider.decide(request)
        finally:
            await provider.close()

    try:
        turn = asyncio.run(_decide_and_close())
    except ProviderError as exc:
        print(f"Provider error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(turn.model_dump(), indent=2, ensure_ascii=False))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    cfg = _load(args)
    configure_logging(cfg.debug)
    backend = get_platform_backend()
    backend.set_dpi_awareness()
    perms = backend.check_permissions()
    capture = MSSScreenCapture()
    monitors = [
        {"index": idx, "region": vars(region), "primary": primary}
        for idx, region, primary in capture.monitors()
    ]
    capture.close()
    cfg_provider = cfg.provider_config()
    report = {
        "config": str(cfg.source_path),
        "provider": cfg.provider,
        "model": cfg_provider.model,
        "api_key_env": cfg_provider.api_key_env,
        "api_key_present": bool(cfg.api_key()) if cfg_provider.api_key_env else "not_required",
        "platform": backend.name,
        "permissions": perms,
        "monitors": monitors,
        "capture_target": cfg.capture.target,
        "coordinate_space": cfg.agent.coordinate_space,
        "overlay_enabled": cfg.overlay.enabled,
        "debug_writes_frames": cfg.debug.enabled and cfg.debug.save_frames,
    }
    print(json.dumps(report, indent=2, default=str))
    ok = perms.get("screen", False) and perms.get("input", False)
    if cfg_provider.api_key_env and not cfg.api_key():
        ok = False
    return 0 if ok else 1


def cmd_schema(args: argparse.Namespace) -> int:
    print(json.dumps(tool_parameters(), indent=2))
    return 0


def cmd_video(args: argparse.Namespace) -> int:
    """Local video-editing skills (ffmpeg + Whisper) and GUI editor handoff."""
    cfg = _load(args)
    configure_logging(cfg.debug)
    from .video import (
        VIDEO_SKILLS,
        VideoToolError,
        desktop_goal_for_video_editor,
        export_clip,
        find_tool,
        get_skill,
        launch_editor,
        probe_video,
        render_plan,
    )

    try:
        if args.video_command == "skills":
            tools: dict[str, str | None] = {}
            for name in ("ffmpeg", "ffprobe"):
                try:
                    tools[name] = find_tool(name, getattr(cfg.video, name))
                except VideoToolError:
                    tools[name] = None
            print(json.dumps({
                "skills": {name: skill.description for name, skill in VIDEO_SKILLS.items()},
                "tools": tools,
            }, indent=2))
            return 0

        if args.video_command == "info":
            print(json.dumps(probe_video(args.file, cfg.video).to_dict(), indent=2))
            return 0

        if args.video_command == "open":
            proc = launch_editor(args.file, cfg.video)
            print(json.dumps({"launched": True, "pid": proc.pid, "file": str(args.file or "")}, indent=2))
            return 0

        if args.video_command == "clip":
            output = args.output or (cfg.video.output_dir / f"{Path(args.file).stem}_clip.mp4")
            result = export_clip(args.file, args.start, args.end, output, cfg.video)
            print(json.dumps({"output": str(result), "start": args.start, "end": args.end}, indent=2))
            return 0

        if args.video_command == "edit":
            skill = get_skill(args.skill)
            plan = skill.plan(args.file, cfg.video, args.output, title=args.title)
            if args.dry_run:
                print(json.dumps(plan.to_dict(), indent=2))
                return 0
            result = render_plan(plan, cfg.video)
            report: dict[str, object] = {
                "skill": skill.name,
                "source": str(plan.source),
                "output": str(result),
                "srt": str(result.with_suffix(".srt")) if plan.captions else None,
                **plan.to_dict(),
            }
            if args.open_gui:
                try:
                    launch_editor(result, cfg.video)
                    report["gui_launched"] = True
                    report["suggested_desktop_goal"] = desktop_goal_for_video_editor(result, args.title)
                except VideoToolError as exc:
                    report["gui_launch_error"] = str(exc)
            print(json.dumps(report, indent=2))
            return 0
    except VideoToolError as exc:
        print(f"Video error: {exc}", file=sys.stderr)
        return 1
    return 1



def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deskagent",
        description="Model-agnostic real-time desktop computer-use assistant",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Start the real-time agent loop")
    _add_common(p_run)
    p_run.add_argument("--goal", default=None, help="Initial instruction for the assistant")

    p_once = sub.add_parser("once", help="Capture and encode one frame (no actions executed)")
    _add_common(p_once)
    p_once.add_argument("--goal", default=None, help="Goal text used with --decide")
    p_once.add_argument("--decide", action="store_true", help="Ask the provider for actions without executing")

    p_check = sub.add_parser("check", help="Check config, provider key, OS permissions, and monitors")
    _add_common(p_check)

    p_schema = sub.add_parser("schema", help="Print the strict action JSON Schema")
    _add_common(p_schema)

    p_video = sub.add_parser("video", help="Local ffmpeg + Whisper video-editing skills")
    vsub = p_video.add_subparsers(dest="video_command", required=True)

    v_skills = vsub.add_parser("skills", help="List video skills and available local tools")
    _add_common(v_skills)
    v_info = vsub.add_parser("info", help="Probe a video's duration, resolution, and audio")
    _add_common(v_info)
    v_info.add_argument("file", type=Path)
    v_open = vsub.add_parser("open", help="Launch the configured GUI video editor")
    _add_common(v_open)
    v_open.add_argument("file", type=Path, nargs="?")
    v_clip = vsub.add_parser("clip", help="Extract an exact time range")
    _add_common(v_clip)
    v_clip.add_argument("file", type=Path)
    v_clip.add_argument("--start", type=float, required=True)
    v_clip.add_argument("--end", type=float, required=True)
    v_clip.add_argument("--output", type=Path)
    v_edit = vsub.add_parser("edit", help="Run a video-editing skill")
    _add_common(v_edit)
    from .video import VIDEO_SKILLS

    v_edit.add_argument("skill", choices=sorted(VIDEO_SKILLS))
    v_edit.add_argument("file", type=Path)
    v_edit.add_argument("--output", type=Path, default=None)
    v_edit.add_argument("--title", default=None, help="Title text for the 'polish' skill")
    v_edit.add_argument("--dry-run", action="store_true", help="Print the edit plan without rendering")
    v_edit.add_argument("--open-gui", action="store_true", help="Open the result in the configured GUI editor")

    args = parser.parse_args(argv)
    return {
        "run": cmd_run,
        "once": cmd_once,
        "check": cmd_check,
        "schema": cmd_schema,
        "video": cmd_video,
    }[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())

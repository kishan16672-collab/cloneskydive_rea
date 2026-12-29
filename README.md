# deskagent — Model-Agnostic Real-Time Desktop Computer-Use Assistant

A clean-room, open-source desktop agent that watches your screen in real time, sends **only changed frames** to **any** vision-capable LLM provider, and executes strictly validated desktop actions with a transparent interactive overlay and an instant kill-switch.

- **Bring your own model** — OpenAI-compatible endpoints (OpenAI, Groq, OpenRouter, vLLM, LM Studio, OmniRoute), Anthropic Claude, Google Gemini, and local Ollama models.
- **Low latency, low token usage** — configurable FPS, resolution scaling, JPEG/WebP compression, and diff/change gating. Unchanged frames never hit the API.
- **Strict JSON action schema** — `click`, `double_click`, `right_click`, `type`, `hotkey`, `scroll`, `drag`, `wait`, `draw_overlay`, `done`, with normalized 0–1000 coordinates.
- **DPI-aware OS control** — Win32 `SendInput` with per-monitor DPI awareness and virtual-desktop mapping, macOS Quartz `CGEvent` with Retina point conversion, Linux X11 XTest.
- **Transparent click-through overlay** — click reticles, bounding boxes/circles/arrows/labels, and a minimal status pill.
- **Safety first** — global `Esc` × 2 emergency stop, opt-in confirmation for sensitive actions, foreground-app blocklist, and **no screen content written to disk** unless debug recording is explicitly enabled.

---

## Architecture

```
mss capture @ FPS
   → FrameDiffer (downscaled grayscale MAD + changed-pixel ratio)
   → Resize + JPEG/WebP in memory (bytes ring buffer, never disk by default)
   → AgentRequest (current frame + recent thumbnails + action history + goal)
   → LLMProvider.decide()  [OpenAI-compatible | Anthropic | Gemini | Ollama]
   → Pydantic strict validation (Action discriminated union, coordinate clamp)
   → SafetyPolicy (blocklist, confirmation rules) + KillSwitch (Esc×2)
   → ActionExecutor (overlay reticle → OS input → post-action settle)
   → Status/HUD update → repeat until `done`, kill-switch, or max_steps
```

```
src/deskagent/
├── cli.py               # run / once / check / schema
├── config.py            # YAML + ${ENV} + .env via pydantic
├── geometry.py          # 0-1000 ↔ physical pixels, virtual desktop, DPI helpers
├── schema.py            # strict Action union + provider-neutral JSON Schema
├── capture/             # mss backend, diff gate, in-memory encoder
├── platform/            # windows.py, macos.py, linux.py input & window backends
├── control/             # executor.py action dispatcher
├── overlay/             # PySide6 click-through overlay, shapes, status HUD
├── providers/           # base.py + 4 adapters + registry.py
├── safety/              # killswitch.py (Esc×2), policy.py (confirmations/blocklists)
├── debug/               # opt-in frame/trace recorder
├── video/               # local ffmpeg + Whisper video-editing skills and GUI handoff
└── core/                # state machine, event bus, real-time AgentLoop
```

---

## Quickstart

Requires **Python 3.11+** and a vision-capable model.

```bash
cd desktop-agent
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -e ".[gui]"      # add ".[gui,macos]" on macOS, ".[gui,linux]" on Linux X11
cp config.example.yaml config.yaml
cp .env.example .env
```

Edit `.env` with your API key, then set `provider` and `model` in `config.yaml`:

```bash
deskagent check           # verify config, key presence, permissions, monitors
deskagent once            # capture/encode one frame and print metadata (no actions)
deskagent run --goal "Open Notepad and type hello world, then finish"
```

Press **Esc twice quickly** at any time to stop immediately.

---

## Provider Configuration

Switch providers by changing `provider:` at the top of `config.yaml` (override `model:` at top level to bypass the provider default).

### OpenAI-compatible (OpenAI, Groq, OpenRouter, vLLM, LM Studio, OmniRoute)

```yaml
provider: openai_compat
model: gpt-4o
providers:
  openai_compat:
    base_url: https://api.openai.com/v1
    api_key_env: OPENAI_API_KEY
```
Examples:
| Service | `base_url` | `api_key_env` | Example `model` |
|---|---|---|---|
| Groq | `https://api.groq.com/openai/v1` | `GROQ_API_KEY` | `llama-3.2-90b-vision-preview` |
| OpenRouter | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `openai/gpt-4o` |
| OmniRoute | `http://localhost:20128/v1` | `OMNIROUTE_API_KEY` | `auto` |
| LM Studio | `http://127.0.0.1:1234/v1` | *(none)* | your loaded vision model |
| vLLM | `http://127.0.0.1:8000/v1` | *(none)* | served vision model |

Set `use_json_schema_fallback: true` for OpenAI-compatible servers that do not implement function/tool calling but do support `response_format: json_schema`.

### Anthropic Claude

```yaml
provider: anthropic
model: claude-sonnet-4-5
providers:
  anthropic:
    base_url: https://api.anthropic.com
    api_key_env: ANTHROPIC_API_KEY
```

### Google Gemini

```yaml
provider: gemini
model: gemini-2.5-flash
providers:
  gemini:
    base_url: https://generativelanguage.googleapis.com/v1beta
    api_key_env: GEMINI_API_KEY
```

### Ollama (local, no API key)

```bash
ollama pull qwen2.5vl:3b   # ~3.2 GB; strong UI/screen grounding, runs on CPU with ~8 GB RAM
```
```yaml
provider: ollama
model: qwen2.5vl:3b
providers:
  ollama:
    base_url: http://127.0.0.1:11434
    timeout_s: 180
    use_json_schema_fallback: true   # small models follow JSON-schema output more reliably than tool calls
```
Other Ollama vision options: `gemma3:4b`, `llava:7b`, `qwen2.5vl:7b`, `llama3.2-vision:11b`. For CPU-only machines, prefer 3B–4B models and `capture.scale: 0.4`.

More ready-to-use files are in `examples/`.

---

## Local Video-Editing Skills (Hybrid Engine + Desktop GUI)

**Main idea:** give the AI access to your desktop and it can edit a video for you - either by running exact local ffmpeg/Whisper edits, or by driving your video editor's GUI (clicking/typing/hotkeys) like a person.

`deskagent` combines **exact local video processing** with **real desktop GUI control**, so you can describe an edit and have it done on your own machine - no cloud upload required.

- **Exact cuts, not guessed drags:** `ffmpeg` probe/silencedetect + filter_complex `trim`/`concat` cut at frame accuracy.
- **Local transcription:** `faster-whisper` (word-level timestamps) detects retakes/false starts (`"sorry"`, `"let me start over"`, `"um"`) and burns in SRT captions.
- **Titles:** drawn with `drawtext` using a local system font.
- **GUI handoff:** open the rendered result in your configured video editor and let the desktop loop review/finish it via screenshots + mouse/keyboard.

Install the video extra (ffmpeg must be on PATH or set `video.ffmpeg` / `video.ffprobe` to full paths):

```bash
pip install -e ".[gui,video]"
```

Skills:

| Skill | What it does |
|---|---|
| `cut_silence` | Removes dead air using ffmpeg `silencedetect` |
| `remove_retakes` | Finds false starts with local Whisper and removes them + silences |
| `captions` | Transcribes locally and burns in SRT subtitles |
| `polish` | Full edit: silences + retakes + captions + optional `--title` |

```bash
deskagent video skills                              # skills + detected ffmpeg/ffprobe paths
deskagent video info my_video.mp4                   # duration, resolution, fps, audio
deskagent video edit polish my_video.mp4 --title "My Video" --open-gui
deskagent video edit cut_silence my_video.mp4 --dry-run   # inspect the edit plan first
deskagent video clip my_video.mp4 --start 3.5 --end 12.0
```

Set `video.editor_command` in `config.yaml` to your GUI editor executable (e.g. CapCut, DaVinci Resolve, Shotcut) to enable `deskagent video open` and `--open-gui`. `--open-gui` also prints a ready-to-paste `--goal` for `deskagent run` so the desktop agent can drive the editor's UI.

---

## OS Permissions & Platform Notes

### Windows
- No special Screen Recording permission is required (`mss` uses GDI `BitBlt`).
- The process enables **Per-Monitor DPI Awareness V2** before capture so coordinates stay accurate across mixed-DPI monitors.
- Input uses `SendInput` with `MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK` mapped across the full virtual desktop, supporting monitors positioned left/above the primary.
- The overlay uses a layered, transparent, non-activating, click-through window.

### macOS
Grant both permissions in **System Settings → Privacy & Security**:
1. **Screen Recording** — required for `mss` / `CGDisplayCreateImage` (restart the terminal after granting).
2. **Accessibility** — required for `CGEventPost` input injection and the global Esc-twice listener.

Run `deskagent check` to verify both. Retina displays are handled by capturing physical pixels and converting to Quartz global points for events. Start the Qt overlay on the main thread (`deskagent run` does this automatically).

### Linux
- **X11** is fully supported via `mss` + `python-xlib` XTest (or `xdotool` fallback).
- **Wayland** restricts global input injection and screen capture: use an X11 session or XWayland, or provide compositor ScreenCast + `ydotool`/`wtype` outside this backend.
- `capture.target: window` relies on `xdotool` on Linux.

---

## Action Schema & Coordinates

All positions use a **0–1000 normalized grid** relative to the *captured frame* (`0,0` = top-left, `1000,1000` = bottom-right). As a convenience, if both `x` and `y` are in `0.0..1.0`, they are interpreted as a unit interval and scaled to 0–1000. Unknown fields and action types are rejected, coordinates are clamped to the frame, and at most `max_actions_per_turn` actions execute per model response.

```json
{
  "thinking": "The Notepad window is focused; clicking the text area.",
  "status": "Typing greeting",
  "actions": [
    {"type": "click", "x": 420, "y": 310, "reason": "Focus editor"},
    {"type": "type", "text": "Hello from deskagent"},
    {"type": "hotkey", "keys": ["ctrl", "s"]},
    {"type": "done", "success": true, "summary": "Saved the file"}
  ]
}
```

Run `deskagent schema` to print the complete JSON Schema passed to providers.

---

## Safety & Privacy

| Control | Behavior |
|---|---|
| **Esc × 2** | Global hotkey (within `safety.esc_double_window_ms`) sets a stop flag checked before/after every action and during every wait; cancels in-flight provider calls. |
| **Confirm mode** | `safety.confirm_before_action: true` or `--confirm` prompts before `type` matching `confirm_patterns`, `require_confirm_on_hotkeys` (e.g. Enter), and clicks inside terminals. |
| **Blocked apps** | `safety.blocked_apps` prevents capture/action while password managers are foreground; `allow_only_apps` restricts to an allowlist. |
| **Privacy** | Frames live only in memory by default. `debug.save_frames` / `debug.save_trace` require `debug.enabled: true` and write under `debug/`. |

> Computer-use agents can make real changes to your desktop. Keep the kill-switch in reach, start with `--confirm`, and review `--decide` (dry-run) before live execution.

---

## CLI Reference

```bash
deskagent run [--config PATH] [--goal TEXT] [--confirm] [--debug] [--no-overlay]
deskagent once [--config PATH] [--goal TEXT] [--decide]   # no actions executed
deskagent check [--config PATH]                            # diagnostics
deskagent schema                                           # print JSON Schema
```

### Adding a provider
Subclass `LLMProvider` in `src/deskagent/providers/base.py` and implement `async def decide(self, request: AgentRequest) -> AgentTurn`, then register it in `providers/registry.py`. All providers share the same strict `AgentTurn` validation and the same `tool_parameters()` JSON Schema.

### Keeping the GitHub repo updated
```bash
python scripts/sync.py "Describe your change"   # git add -A, commit, push to origin
python scripts/sync.py --status
```
The repository is `https://github.com/kishan16672-collab/cloneskydive_rea`.

---

## Development

```bash
pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).

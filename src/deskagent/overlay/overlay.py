"""PySide6 transparent, always-on-top, click-through overlay.

Qt objects live on exactly one thread (the main thread by default). The agent
loop submits commands through a thread-safe queue consumed by a QTimer, so
cross-thread GUI calls never occur.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from typing import Any

from ..config import OverlayConfig
from ..core.state import AgentState
from ..geometry import CaptureRegion, normalized_box_to_pixels, normalized_to_pixels, NormalizedBox, NormalizedPoint
from ..platform import get_platform_backend
from .hud import STATUS_COLORS
from .shapes import OverlayPrimitive

log = logging.getLogger("deskagent.overlay")


class OverlayController:
    """Thread-safe façade for the overlay window; no-op if PySide6 is absent."""

    def __init__(self, config: OverlayConfig) -> None:
        self.config = config
        self._commands: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self._app: Any = None
        self._window: Any = None
        self._started = False
        self._missing_reported = False

    @property
    def available(self) -> bool:
        return self._started and self._window is not None

    def start(self) -> bool:
        """Create QApplication + overlay window on the calling (main) thread."""
        if not self.config.enabled:
            return False
        if self._started:
            return True
        try:
            from PySide6 import QtCore, QtWidgets
        except ImportError:
            if not self._missing_reported:
                log.warning("PySide6 not installed; overlay disabled (pip install '.[gui]')")
                self._missing_reported = True
            return False

        self._app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        window = _OverlayWindow(self.config, self._commands)
        window.show()
        self._window = window
        self._started = True
        log.info("Interactive overlay started (click-through, always-on-top)")
        return True

    def start_threaded(self) -> bool:
        """Run Qt in a daemon thread (Windows/Linux; macOS requires main-thread Qt)."""
        if sys.platform == "darwin":
            log.warning("On macOS call start() on the main thread instead of start_threaded()")
        if not self.start():
            return False

        def _exec() -> None:
            self._app.exec()
            self._started = False

        threading.Thread(target=_exec, name="deskagent-overlay", daemon=True).start()
        return True

    def run_event_loop(self) -> int:
        """Block on the Qt event loop (call on the main thread)."""
        if self._app is None:
            return 0
        code = self._app.exec()
        self._started = False
        return code

    def quit(self) -> None:
        if self._app is not None:
            self._commands.put(("quit",))
        self.stop()

    def stop(self) -> None:
        self._started = False

    def set_status(self, state: AgentState, detail: str = "") -> None:
        self._commands.put(("status", state, detail))

    def show_reticle(
        self,
        x: float,
        y: float,
        region: CaptureRegion,
        coordinate_space: int = 1000,
        duration_ms: int | None = None,
    ) -> None:
        self.show_shapes(
            [OverlayPrimitive.reticle(x, y)],
            region,
            coordinate_space,
            duration_ms,
        )

    def show_shapes(
        self,
        primitives: list[OverlayPrimitive],
        region: CaptureRegion,
        coordinate_space: int = 1000,
        duration_ms: int | None = None,
        status: str | None = None,
    ) -> None:
        ttl = duration_ms if duration_ms is not None else self.config.shape_ttl_ms
        self._commands.put(("shapes", list(primitives), region, coordinate_space, ttl, status))

    def clear(self) -> None:
        self._commands.put(("clear",))

    def confirm(self, prompt: str, timeout_s: float = 120.0) -> bool:
        """Ask the user for confirmation; falls back to stdin without Qt."""
        if not self.available:
            try:
                answer = input(f"[confirm] {prompt} [y/N]: ").strip().lower()
            except EOFError:
                return False
            return answer in ("y", "yes")
        done = threading.Event()
        result: dict[str, bool] = {"ok": False}
        self._commands.put(("confirm", prompt, done, result))
        if not done.wait(timeout=timeout_s):
            return False
        return result["ok"]


class _OverlayWindow:
    """Dynamically creates the QWidget on the Qt thread to avoid import-time GUI deps."""

    def __new__(cls, config: OverlayConfig, commands: queue.Queue[tuple[Any, ...]]) -> Any:
        from PySide6 import QtCore, QtGui, QtWidgets

        class Window(QtWidgets.QWidget):
            def __init__(self) -> None:
                super().__init__(None)
                self._config = config
                self._commands = commands
                self._region = get_platform_backend().virtual_desktop()
                self._space = 1000
                self._dpr = 1.0
                self._primitives: list[tuple[OverlayPrimitive, float]] = []
                self._status_text = "deskagent  |  IDLE"
                self._status_color = STATUS_COLORS[AgentState.IDLE]

                self.setWindowFlags(
                    QtCore.Qt.WindowType.FramelessWindowHint
                    | QtCore.Qt.WindowType.WindowStaysOnTopHint
                    | QtCore.Qt.WindowType.Tool
                )
                self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
                self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
                self.setWindowOpacity(config.opacity)
                self._apply_geometry()

                self._poll = QtCore.QTimer(self)
                self._poll.setInterval(16)
                self._poll.timeout.connect(self._drain_commands)
                self._poll.start()

                self._repaint = QtCore.QTimer(self)
                self._repaint.setInterval(40)
                self._repaint.timeout.connect(self.update)
                self._repaint.start()

            def _apply_geometry(self) -> None:
                screen = QtWidgets.QApplication.primaryScreen()
                self._dpr = screen.devicePixelRatio() if screen else 1.0
                dpr = max(1.0, self._dpr)
                region = self._region
                self.setGeometry(
                    round(region.left / dpr),
                    round(region.top / dpr),
                    max(1, round(region.width / dpr)),
                    max(1, round(region.height / dpr)),
                )

            def showEvent(self, event: Any) -> None:  # noqa: N802
                super().showEvent(event)
                if sys.platform == "win32":
                    self._enable_win32_click_through()

            def _enable_win32_click_through(self) -> None:
                import ctypes

                user32 = ctypes.WinDLL("user32", use_last_error=True)
                hwnd = int(self.winId())
                gwl_exstyle = -20
                ws_ex_transparent = 0x00000020
                ws_ex_noactivate = 0x08000000
                try:
                    style = user32.GetWindowLongPtrW(hwnd, gwl_exstyle)
                    user32.SetWindowLongPtrW(
                        hwnd, gwl_exstyle, style | ws_ex_transparent | ws_ex_noactivate
                    )
                except Exception as exc:
                    log.debug("Could not set Win32 click-through style: %s", exc)

            def _to_widget(self, x: float, y: float, region: CaptureRegion, space: int) -> tuple[float, float]:
                px, py = normalized_to_pixels(NormalizedPoint(x, y), region, space)
                return (px - region.left) / self._dpr, (py - region.top) / self._dpr

            def _drain_commands(self) -> None:
                while True:
                    try:
                        cmd = self._commands.get_nowait()
                    except queue.Empty:
                        break
                    kind = cmd[0]
                    if kind == "quit":
                        self.close()
                        QtWidgets.QApplication.quit()
                    elif kind == "status":
                        _, state, detail = cmd
                        self._status_color = STATUS_COLORS.get(state, "#94A3B8")
                        self._status_text = f"deskagent  |  {state.value.upper()}" + (f"  ·  {detail}" if detail else "")
                        self.update()
                    elif kind == "shapes":
                        _, primitives, region, space, ttl_ms, status = cmd
                        self._region = region
                        self._space = space
                        self._apply_geometry()
                        if status:
                            self._status_text = f"deskagent  |  {status}"
                        expires = time.monotonic() + ttl_ms / 1000.0
                        self._primitives.extend((p, expires) for p in primitives)
                        self.update()
                    elif kind == "clear":
                        self._primitives.clear()
                        self.update()
                    elif kind == "confirm":
                        _, prompt, done, result = cmd
                        reply = QtWidgets.QMessageBox.question(
                            self, "Confirm desktop action", prompt,
                            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                        )
                        result["ok"] = reply == QtWidgets.QMessageBox.StandardButton.Yes
                        done.set()

            def paintEvent(self, event: Any) -> None:  # noqa: N802
                now = time.monotonic()
                self._primitives = [(p, exp) for p, exp in self._primitives if exp > now]
                painter = QtGui.QPainter(self)
                painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                region = self._region
                space = self._space
                for primitive, _ in self._primitives:
                    color = QtGui.QColor(primitive.color)
                    pen = QtGui.QPen(color, max(1, primitive.stroke_width))
                    painter.setPen(pen)
                    x, y = self._to_widget(primitive.x, primitive.y, region, space)
                    if primitive.kind == "reticle":
                        radius = max(10.0, (primitive.radius / 1000.0) * region.height / self._dpr)
                        painter.drawEllipse(QtCore.QPointF(x, y), radius, radius)
                        painter.drawEllipse(QtCore.QPointF(x, y), radius * 1.35, radius * 1.35)
                        painter.drawLine(x - radius * 1.6, y, x - radius * 0.5, y)
                        painter.drawLine(x + radius * 0.5, y, x + radius * 1.6, y)
                        painter.drawLine(x, y - radius * 1.6, x, y - radius * 0.5)
                        painter.drawLine(x, y + radius * 0.5, x, y + radius * 1.6)
                    elif primitive.kind == "box":
                        l1, t1, r1, b1 = normalized_box_to_pixels(
                            NormalizedBox(primitive.x, primitive.y, primitive.width, primitive.height),
                            region, space,
                        )
                        painter.drawRect(
                            QtCore.QRectF(
                                (l1 - region.left) / self._dpr,
                                (t1 - region.top) / self._dpr,
                                (r1 - l1) / self._dpr,
                                (b1 - t1) / self._dpr,
                            )
                        )
                        if primitive.text:
                            painter.drawText(QtCore.QPointF(x, y - 6), primitive.text)
                    elif primitive.kind == "circle":
                        radius = max(4.0, (primitive.radius / 1000.0) * region.height / self._dpr)
                        painter.drawEllipse(QtCore.QPointF(x, y), radius, radius)
                    elif primitive.kind == "arrow" and primitive.to_x is not None and primitive.to_y is not None:
                        tx, ty = self._to_widget(primitive.to_x, primitive.to_y, region, space)
                        painter.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(tx, ty))
                        import math

                        angle = math.atan2(ty - y, tx - x)
                        head = 10.0
                        for offset in (2.6, -2.6):
                            painter.drawLine(
                                tx, ty,
                                tx - head * math.cos(angle + offset),
                                ty - head * math.sin(angle + offset),
                            )
                    elif primitive.kind == "label" and primitive.text:
                        metrics = painter.fontMetrics()
                        rect = metrics.boundingRect(primitive.text)
                        rect.moveTopLeft(QtCore.QPointF(x, y).toPoint())
                        painter.fillRect(rect.adjusted(-6, -3, 6, 3), QtGui.QColor(15, 23, 42, 200))
                        painter.drawText(rect, primitive.text)
                painter.end()

                if self._config.status_pill:
                    painter2 = QtGui.QPainter(self)
                    painter2.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
                    metrics = painter2.fontMetrics()
                    text_rect = metrics.boundingRect(self._status_text)
                    pill = QtCore.QRectF(14, 14, text_rect.width() + 34, 30)
                    painter2.setPen(QtGui.QPen(QtGui.QColor(30, 41, 59, 220), 1))
                    painter2.setBrush(QtGui.QBrush(QtGui.QColor(15, 23, 42, 210)))
                    painter2.drawRoundedRect(pill, 8, 8)
                    painter2.setBrush(QtGui.QBrush(QtGui.QColor(self._status_color)))
                    painter2.setPen(QtCore.Qt.PenStyle.NoPen)
                    painter2.drawEllipse(QtCore.QPointF(27, 29), 4.5, 4.5)
                    painter2.setPen(QtGui.QPen(QtGui.QColor("#E2E8F0")))
                    painter2.drawText(QtCore.QPointF(38, 34), self._status_text)
                    painter2.end()

        return Window()

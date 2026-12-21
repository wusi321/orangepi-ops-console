"""Live CAMERA1 video for the local dashboard.

The board exposes the IMX219 through the vendor HiISP/VI API rather than V4L2.
A small vendor-derived C program (`vi_stream`) runs on the board via the
existing SSH connection, captures the CAMERA1 pipe and pipes NV21 frames to
ffmpeg, which writes an MJPEG stream to SSH fd 3.  This module parses that
stream into JPEG frames and keeps the latest frame for the browser MJPEG feed.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
from collections import deque
from typing import Callable

import paramiko

log = logging.getLogger("camera-stream")

BINARY = "/opt/camera-stream/src/build/vi_stream"
PIPE = 2
DEFAULT_FPS = 15
LD_LIBRARY_PATH = (
    "/usr/local/Ascend/ascend-toolkit/latest/aarch64-linux/lib64:"
    "/usr/local/Ascend/driver/lib64:"
    "/usr/local/Ascend/ascend-toolkit/latest/runtime/lib64"
)
KILL_COMMAND = (
    "pkill -x vi_stream || true; "
    "pkill -f '[f]fmpeg.*rawvideo.*nv21' || true"
)


class CameraStreamManager:
    """Manage one on-demand MJPEG camera stream over the dashboard SSH link."""

    def __init__(self, ssh_manager, emit: Callable | None = None):
        self.ssh_manager = ssh_manager
        self._emit = emit or (lambda *args, **kwargs: None)
        self._cond = threading.Condition()
        self._state = "idle"  # idle / starting / streaming / error
        self._thread: threading.Thread | None = None
        self._channel = None
        self._stop_event = threading.Event()
        self._generation = 0
        self._last_error: str | None = None
        self._started_at: float | None = None
        self._fps_target = DEFAULT_FPS
        self._frame: bytes | None = None
        self._frame_seq = 0
        self._frame_count = 0
        self._last_frame_at: float | None = None
        self._frame_times: deque[float] = deque(maxlen=120)
        self._width = 960
        self._height = 540
        self._announced = False

    # ------------------------------------------------------------------ events
    def _event(self, kind: str, text: str) -> None:
        try:
            self._emit(kind, text)
        except Exception:
            pass

    # ------------------------------------------------------------------ status
    def active(self) -> bool:
        with self._cond:
            return self._state in ("starting", "streaming")

    def status(self) -> dict:
        with self._cond:
            times = list(self._frame_times)
            if len(times) >= 2 and times[-1] > times[0]:
                fps = round((len(times) - 1) / (times[-1] - times[0]), 1)
            else:
                fps = 0.0
            age = (
                round((time.time() - self._last_frame_at) * 1000)
                if self._last_frame_at
                else None
            )
            return {
                "state": self._state,
                "active": self._state in ("starting", "streaming"),
                "streaming": self._state == "streaming",
                "width": self._width,
                "height": self._height,
                "fps": fps,
                "target_fps": self._fps_target,
                "frame_count": self._frame_count,
                "frame_seq": self._frame_seq,
                "last_frame_age_ms": age,
                "started_at": self._started_at,
                "last_error": self._last_error,
                "camera": "CAMERA1",
                "sensor": "IMX219",
                "transport": "ssh -> vi_stream -> ffmpeg mjpeg",
                "binary": BINARY,
            }

    def latest_frame(self) -> tuple[bytes | None, int, str]:
        with self._cond:
            return self._frame, self._frame_seq, self._state

    def wait_frame(self, after_seq: int, timeout: float = 5.0) -> tuple[bytes | None, int, str, str | None]:
        with self._cond:
            if self._frame_seq == after_seq and self._state in ("starting", "streaming"):
                self._cond.wait(timeout)
            return self._frame, self._frame_seq, self._state, self._last_error

    # ------------------------------------------------------------------ control
    def start(self, fps: int | None = None) -> dict:
        if not self.ssh_manager.connected():
            raise RuntimeError("请先在左侧「SSH 登录」中连接板卡，再启动摄像头")
        try:
            fps = int(fps or DEFAULT_FPS)
        except (TypeError, ValueError):
            fps = DEFAULT_FPS
        fps = max(1, min(fps, 30))
        with self._cond:
            if self._state in ("starting", "streaming") and self._thread and self._thread.is_alive():
                return self.status()
        self.stop()
        check = self.ssh_manager.run(
            f"test -x {BINARY} && command -v ffmpeg >/dev/null && echo STREAM_READY || echo STREAM_MISSING",
            timeout=10,
        )
        if "STREAM_READY" not in str(check.get("output", "")):
            raise RuntimeError("板端摄像头流程序尚未部署或 ffmpeg 不可用")
        with self._cond:
            self._generation += 1
            generation = self._generation
            self._stop_event = threading.Event()
            self._last_error = None
            self._started_at = time.time()
            self._frame = None
            self._frame_seq = 0
            self._frame_count = 0
            self._last_frame_at = None
            self._frame_times.clear()
            self._announced = False
            self._fps_target = fps
            self._state = "starting"
            self._thread = threading.Thread(
                target=self._run,
                args=(generation, fps),
                name=f"camera-stream-{generation}",
                daemon=True,
            )
            self._thread.start()
        with self._cond:
            self._cond.wait_for(
                lambda: self._frame_seq > 0 or self._state in ("idle", "error"),
                timeout=8,
            )
            snapshot = self.status()
        if snapshot["state"] == "error":
            raise RuntimeError(snapshot.get("last_error") or "摄像头视频流启动失败")
        return snapshot

    def stop(self) -> dict:
        with self._cond:
            thread = self._thread
            channel = self._channel
            was_active = self._state in ("starting", "streaming")
            self._stop_event.set()
            self._generation += 1
        if self.ssh_manager.connected() and (was_active or thread is not None):
            try:
                self.ssh_manager.run(KILL_COMMAND, timeout=12)
            except Exception:
                pass
        try:
            if channel is not None:
                channel.close()
        except Exception:
            pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=4)
        with self._cond:
            self._thread = None
            self._channel = None
            self._state = "idle"
            self._last_error = None
            self._cond.notify_all()
        if was_active:
            self._event("info", "摄像头实时流已停止")
        return self.status()

    # -------------------------------------------------------------------- thread
    def _remote_command(self, fps: int) -> str:
        return (
            "exec 3>&1; "
            f"cd {BINARY.rsplit('/', 1)[0]}; "
            f"export LD_LIBRARY_PATH={LD_LIBRARY_PATH}; "
            f"export VI_STREAM=1 VI_STREAM_PIPE={PIPE} VI_STREAM_FPS={fps}; "
            "exec ./vi_stream 1 2 1 >>/tmp/vi_stream.log 2>&1"
        )

    def _run(self, generation: int, fps: int) -> None:
        channel = None
        stop_event = self._stop_event
        try:
            # Remove a stale board process before opening the new channel.
            self.ssh_manager.run(KILL_COMMAND, timeout=10)
            if stop_event.is_set():
                return
            channel = self.ssh_manager.open_exec_stream(self._remote_command(fps))
            channel.settimeout(0.5)
            with self._cond:
                if generation != self._generation or stop_event.is_set():
                    return
                self._channel = channel
            buf = bytearray()
            while not stop_event.is_set():
                try:
                    data = channel.recv(65536)
                except (socket.timeout, TimeoutError):
                    continue
                except Exception as exc:
                    if stop_event.is_set():
                        break
                    raise RuntimeError(f"SSH 视频流接收失败：{exc}") from exc
                if not data:
                    if stop_event.is_set():
                        break
                    raise RuntimeError("板端视频流已结束，请检查 /tmp/vi_stream.log")
                buf.extend(data)
                while True:
                    start = buf.find(b"\xff\xd8")
                    end = buf.find(b"\xff\xd9", start + 2 if start >= 0 else 0)
                    if start < 0 or end < 0:
                        if start > 0:
                            del buf[:start]
                        if len(buf) > 2 * 1024 * 1024:
                            del buf[: len(buf) - 1024 * 1024]
                        break
                    frame = bytes(buf[start:end + 2])
                    del buf[:end + 2]
                    self._on_frame(generation, frame)
            if not stop_event.is_set():
                with self._cond:
                    if generation == self._generation and self._state == "streaming":
                        self._state = "error"
                        self._last_error = "板端视频流已结束"
                        self._cond.notify_all()
        except Exception as exc:
            if not stop_event.is_set():
                with self._cond:
                    if generation == self._generation:
                        self._state = "error"
                        self._last_error = str(exc)
                        self._cond.notify_all()
                self._event("warning", f"摄像头实时流中断：{exc}")
                log.warning("camera stream failed: %s", exc)
        finally:
            try:
                if channel is not None:
                    channel.close()
            except Exception:
                pass
            with self._cond:
                if generation == self._generation:
                    self._channel = None
                    self._cond.notify_all()

    def _on_frame(self, generation: int, frame: bytes) -> None:
        now = time.time()
        first = False
        with self._cond:
            if generation != self._generation:
                return
            first = not self._announced
            self._state = "streaming"
            self._frame = frame
            self._frame_seq += 1
            self._frame_count += 1
            self._last_frame_at = now
            self._frame_times.append(now)
            self._announced = True
            self._cond.notify_all()
        if first:
            self._event("info", "摄像头实时流已启动（CAMERA1 · IMX219 · MJPEG）")

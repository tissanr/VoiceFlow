"""
Mikrofon-Aufnahme.

Strategie:
  1. Via Socket → C-Launcher (VoiceFlow.app hat Mikrofon-Berechtigung)
  2. Direkt via sounddevice (Terminal-Start, python erbt Mikrofon-Berechtigung)
"""

import struct
import threading
import time
from typing import Optional

import numpy as np

SAMPLE_RATE = 16_000
CHANNELS = 1
DTYPE = "float32"
_SOCKET_PATH = "/tmp/.voiceflow_inject.sock"


def _recv_exact(sock, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            break
        data += chunk
    return data


def list_input_devices() -> list[dict]:
    import sounddevice as sd  # type: ignore

    devices = sd.query_devices()
    default_idx = sd.default.device[0]
    result = []
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            result.append({"index": i, "name": d["name"], "default": i == default_idx})
    return result


def find_device_index(name: str) -> Optional[int]:
    if not name:
        return None
    for d in list_input_devices():
        if d["name"] == name:
            return d["index"]
    return None


class AudioRecorder:
    def __init__(self) -> None:
        self._frames: list[np.ndarray] = []
        self._recording = False
        self._stream = None
        self._lock = threading.Lock()
        self._stream_lock = threading.Lock()
        self._device: Optional[int] = None
        self._device_name = ""
        self._socket_mode = False
        self._backend = "none"
        self.last_error: Optional[str] = None
        self._frame_count = 0
        self._last_callback_time: Optional[float] = None
        self._callback_status = ""
        self._latest_rms = 0.0
        self._rms_poll_stop = threading.Event()
        self._rms_poll_thread: Optional[threading.Thread] = None
        self._stream_watch_stop = threading.Event()
        self._stream_watch_thread: Optional[threading.Thread] = None

    # ---------------------------------------------------------------- public

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def backend(self) -> str:
        return self._backend

    def set_device(self, name: str) -> None:
        self._device_name = name
        self._device = find_device_index(name)

    def start(self) -> bool:
        self._frames = []
        self._recording = True
        self._socket_mode = False
        self._backend = "none"
        self.last_error = None
        self._frame_count = 0
        self._last_callback_time = None
        self._callback_status = ""
        self._latest_rms = 0.0
        self._stop_rms_polling()
        self._stop_stream_watchdog()

        # Primär: C-Launcher via Socket (VoiceFlow.app hat Mikrofon-Berechtigung)
        try:
            import socket as _socket

            with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                s.connect(_SOCKET_PATH)
                payload = b"START_RECORDING"
                if self._device_name:
                    payload += b":" + self._device_name.encode("utf-8")
                s.sendall(payload)
                s.shutdown(_socket.SHUT_WR)
                resp = s.recv(8)
            if resp == b"ok":
                self._socket_mode = True
                self._backend = "socket"
                self._start_rms_polling()
                print("[AudioRecorder] Backend: socket")
                return True
            self.last_error = f"socket_start_failed:{resp!r}"
            print(f"[AudioRecorder] Socket-Start fehlgeschlagen: {resp!r}")
        except Exception as e:
            self.last_error = f"socket_unavailable:{e}"
            print(f"[AudioRecorder] Socket nicht verfügbar: {e}")

        # Fallback: sounddevice (Terminal-Start)
        try:
            import sounddevice as sd  # type: ignore

            with self._stream_lock:
                self._stream = self._make_stream(sd)
                self._stream.start()
                self._last_callback_time = time.monotonic()
            self._backend = "sounddevice"
            self._start_stream_watchdog()
            print("[AudioRecorder] Backend: sounddevice")
            return True
        except Exception as e:
            self._recording = False
            self._backend = "failed"
            self.last_error = f"sounddevice_start_failed:{e}"
            print(f"[AudioRecorder] sounddevice-Start fehlgeschlagen: {e}")
            return False

    def stop(self) -> np.ndarray:
        self._recording = False
        self._stop_rms_polling()
        self._stop_stream_watchdog()

        if self._socket_mode:
            self._socket_mode = False
            return self._stop_via_socket()

        with self._stream_lock:
            if self._stream:
                self._stream.stop()
                self._stream.close()
                self._stream = None

        with self._lock:
            if self._frames:
                return np.concatenate(self._frames, axis=0).flatten()
            return np.array([], dtype=DTYPE)

    def get_rms(self) -> float:
        if self._socket_mode:
            return self._latest_rms
        with self._lock:
            if not self._frames:
                return 0.0
            last = self._frames[-1]
            return float(np.sqrt(np.mean(last**2)))

    def diagnostics(self) -> dict[str, object]:
        with self._lock:
            frames = len(self._frames)
            samples = self._frame_count
            last_callback = self._last_callback_time
            status = self._callback_status
        since_callback = (
            time.monotonic() - last_callback if last_callback is not None else None
        )
        return {
            "backend": self._backend,
            "chunks": frames,
            "samples": samples,
            "seconds_since_callback": since_callback,
            "callback_status": status,
            "last_error": self.last_error,
        }

    # --------------------------------------------------------------- private

    def _stop_via_socket(self) -> np.ndarray:
        try:
            import socket as _socket

            last_exc = None
            for _ in range(4):
                try:
                    with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as s:
                        s.settimeout(5.0)
                        s.connect(_SOCKET_PATH)
                        s.sendall(b"STOP_RECORDING")
                        s.shutdown(_socket.SHUT_WR)
                        count_bytes = _recv_exact(s, 4)
                        if len(count_bytes) < 4:
                            self.last_error = "socket_stop_short_header"
                            return np.array([], dtype=DTYPE)
                        n = struct.unpack("<I", count_bytes)[0]
                        if n == 0:
                            return np.array([], dtype=DTYPE)
                        pcm_bytes = _recv_exact(s, n * 2)
                    break
                except Exception as e:
                    last_exc = e
                    time.sleep(0.08)
            else:
                raise last_exc or RuntimeError("STOP_RECORDING failed")
            pcm = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            print(f"[AudioRecorder] Socket: {n} Samples ({n / SAMPLE_RATE:.2f}s)")
            return pcm
        except Exception as e:
            self.last_error = f"socket_stop_failed:{e}"
            print(f"[AudioRecorder] Socket-Fehler: {e}")
            return np.array([], dtype=DTYPE)

    def _start_rms_polling(self) -> None:
        self._rms_poll_stop.clear()
        self._rms_poll_thread = threading.Thread(
            target=self._poll_socket_rms,
            name="VoiceFlowRMSPoll",
            daemon=True,
        )
        self._rms_poll_thread.start()

    def _stop_rms_polling(self) -> None:
        self._rms_poll_stop.set()
        thread = self._rms_poll_thread
        if thread and thread.is_alive():
            thread.join(timeout=0.12)
        self._rms_poll_thread = None

    def _poll_socket_rms(self) -> None:
        while not self._rms_poll_stop.wait(1 / 30):
            try:
                import socket as _socket

                with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as s:
                    s.settimeout(0.08)
                    s.connect(_SOCKET_PATH)
                    s.sendall(b"GET_RMS")
                    s.shutdown(_socket.SHUT_WR)
                    data = s.recv(4)
                if len(data) == 4:
                    self._latest_rms = max(0.0, struct.unpack("<f", data)[0] * 10.0)
            except Exception:
                self._latest_rms = 0.0

    def _make_stream(self, sd):
        return sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype=DTYPE,
            device=self._device,
            callback=self._callback,
        )

    def _start_stream_watchdog(self) -> None:
        self._stream_watch_stop.clear()
        self._stream_watch_thread = threading.Thread(
            target=self._watch_sounddevice_stream,
            name="VoiceFlowAudioWatchdog",
            daemon=True,
        )
        self._stream_watch_thread.start()

    def _stop_stream_watchdog(self) -> None:
        self._stream_watch_stop.set()
        thread = self._stream_watch_thread
        if thread and thread.is_alive():
            thread.join(timeout=0.2)
        self._stream_watch_thread = None

    def _watch_sounddevice_stream(self) -> None:
        while not self._stream_watch_stop.wait(0.5):
            if not self._recording or self._backend != "sounddevice":
                continue
            last = self._last_callback_time
            if last is None:
                continue
            stale_for = time.monotonic() - last
            if stale_for < 1.5:
                continue
            print(
                "[AudioRecorder] sounddevice-Callback steht "
                f"seit {stale_for:.2f}s → Stream-Neustart"
            )
            self._restart_sounddevice_stream()

    def _restart_sounddevice_stream(self) -> None:
        try:
            import sounddevice as sd  # type: ignore

            with self._stream_lock:
                if not self._recording or self._backend != "sounddevice":
                    return
                if self._stream:
                    try:
                        self._stream.stop()
                    except Exception:
                        pass
                    try:
                        self._stream.close()
                    except Exception:
                        pass
                self._stream = self._make_stream(sd)
                self._stream.start()
                self._last_callback_time = time.monotonic()
            print("[AudioRecorder] sounddevice-Stream neu gestartet")
        except Exception as e:
            self.last_error = f"sounddevice_restart_failed:{e}"
            print(f"[AudioRecorder] sounddevice-Neustart fehlgeschlagen: {e}")

    def _callback(
        self,
        indata: np.ndarray,
        frames: int,
        time_info,
        status,
    ) -> None:
        if self._recording:
            with self._lock:
                self._frames.append(indata.copy())
                self._frame_count += int(frames)
                self._last_callback_time = time.monotonic()
                if status:
                    self._callback_status = str(status)
                    print(f"[AudioRecorder] Callback-Status: {status}")

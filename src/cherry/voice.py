import tempfile
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import (
    QAudioInput,
    QMediaCaptureSession,
    QMediaDevices,
    QMediaFormat,
    QMediaRecorder,
)


class VoiceRecorder(QObject):
    recording_started = Signal()
    recording_finished = Signal(str)
    error = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.audio_input: QAudioInput | None = None
        self.capture_session: QMediaCaptureSession | None = None
        self.recorder: QMediaRecorder | None = None
        self.output_path: Path | None = None
        self.was_recording = False

    @property
    def is_recording(self) -> bool:
        return bool(
            self.recorder
            and self.recorder.recorderState() is QMediaRecorder.RecorderState.RecordingState
        )

    def start(self) -> None:
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.error.emit("No microphone was detected by Windows.")
            return

        output_directory = Path(tempfile.gettempdir()) / "CHERRY" / "voice"
        output_directory.mkdir(parents=True, exist_ok=True)
        self.output_path = output_directory / f"request-{uuid.uuid4().hex}.wav"

        self.audio_input = QAudioInput(device, self)
        self.capture_session = QMediaCaptureSession(self)
        self.recorder = QMediaRecorder(self)
        self.capture_session.setAudioInput(self.audio_input)
        self.capture_session.setRecorder(self.recorder)

        media_format = QMediaFormat()
        media_format.setFileFormat(QMediaFormat.FileFormat.Wave)
        media_format.setAudioCodec(QMediaFormat.AudioCodec.Wave)
        self.recorder.setMediaFormat(media_format)
        self.recorder.setOutputLocation(QUrl.fromLocalFile(str(self.output_path)))
        self.recorder.errorOccurred.connect(
            lambda _error, message: self.error.emit(message or "Audio recording failed.")
        )
        self.recorder.recorderStateChanged.connect(self._state_changed)
        self.was_recording = True
        self.recorder.record()
        self.recording_started.emit()

    def stop(self) -> None:
        if self.recorder and self.is_recording:
            self.recorder.stop()

    def cancel(self) -> None:
        """Stop and throw the recording away."""

        self.was_recording = False
        if self.recorder:
            self.recorder.stop()
        if self.output_path:
            try:
                self.output_path.unlink(missing_ok=True)
            except OSError:
                pass  # The recorder may still be closing it.

    def _state_changed(self, state: QMediaRecorder.RecorderState) -> None:
        if (
            state is QMediaRecorder.RecorderState.StoppedState
            and self.was_recording
            and self.output_path
        ):
            self.was_recording = False
            self.recording_finished.emit(str(self.output_path))

"""OmniVoice TTS wrapper — load once, generate many.

Handles model lifecycle, voice registry (voices.yaml), and generation.
All audio output is 24 kHz WAV.
"""

import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import torch
import torchaudio
import yaml

logger = logging.getLogger(__name__)

VOICES_DIR = Path(__file__).parent / "voices"
VOICES_YAML = Path(__file__).parent / "voices.yaml"

DEFAULT_NUM_STEP = int(os.getenv("OMNIVOICE_NUM_STEP", "8"))
DEFAULT_DEVICE = os.getenv("OMNIVOICE_DEVICE", "cpu")
DEFAULT_MODEL = os.getenv("OMNIVOICE_MODEL", "k2-fsa/OmniVoice")

# Rough seconds-per-step benchmarks on CPU (used for time-based progress)
_SECS_PER_STEP_AUTO = 0.4   # auto voice
_SECS_PER_STEP_CLONE = 2.5  # voice cloning


def _update_benchmark(is_clone: bool, secs_per_step: float):
    global _SECS_PER_STEP_CLONE, _SECS_PER_STEP_AUTO
    if is_clone:
        _SECS_PER_STEP_CLONE = secs_per_step
    else:
        _SECS_PER_STEP_AUTO = secs_per_step


class VoiceRegistry:
    """Manage saved voice profiles (name -> audio file + optional ref_text)."""

    def __init__(self, yaml_path: Path = VOICES_YAML, voices_dir: Path = VOICES_DIR):
        self.yaml_path = yaml_path
        self.voices_dir = voices_dir
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self._data: dict = {}
        self._load()

    def _load(self):
        if self.yaml_path.exists():
            with open(self.yaml_path, "r", encoding="utf-8") as f:
                self._data = yaml.safe_load(f) or {}
        else:
            self._data = {}

    def _save(self):
        with open(self.yaml_path, "w", encoding="utf-8") as f:
            yaml.dump(self._data, f, allow_unicode=True, default_flow_style=False)

    def register(self, name: str, audio_path: Path, ref_text: Optional[str] = None):
        """Register a voice profile. Copies audio into voices/ dir."""
        dest = self.voices_dir / f"{name}{audio_path.suffix}"
        if audio_path != dest:
            import shutil
            shutil.copy2(audio_path, dest)
        self._data[name] = {
            "audio": str(dest.relative_to(Path(__file__).parent)),
            "ref_text": ref_text,
        }
        self._save()
        logger.info("Registered voice '%s' -> %s", name, dest)

    def get(self, name: str) -> Optional[dict]:
        self._load()
        return self._data.get(name)

    def list_names(self) -> list[str]:
        self._load()
        return list(self._data.keys())

    def remove(self, name: str) -> bool:
        self._load()
        if name not in self._data:
            return False
        entry = self._data.pop(name)
        audio_file = Path(__file__).parent / entry["audio"]
        if audio_file.exists():
            audio_file.unlink()
        self._save()
        return True


class CancelledError(Exception):
    """Raised when generation is cancelled."""
    pass


class TTSEngine:
    """Lazy-loading OmniVoice engine."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        device: str = DEFAULT_DEVICE,
    ):
        self.model_name = model_name
        self.device = device
        self._model = None
        self._cancel_event = threading.Event()
        self._generating = False
        self._gen_start_time: float = 0
        self._gen_estimated_secs: float = 0
        self.registry = VoiceRegistry()

    @property
    def is_generating(self) -> bool:
        return self._generating

    @property
    def progress_pct(self) -> int:
        """Estimated progress 0-99 based on elapsed time."""
        if not self._generating or self._gen_estimated_secs <= 0:
            return 0
        elapsed = time.time() - self._gen_start_time
        pct = int(elapsed / self._gen_estimated_secs * 100)
        return min(pct, 99)  # never show 100 until truly done

    def cancel(self):
        """Signal the current generation to stop."""
        self._cancel_event.set()

    def _ensure_model(self):
        if self._model is not None:
            return
        from omnivoice import OmniVoice

        logger.info("Loading OmniVoice model %s on %s ...", self.model_name, self.device)
        t0 = time.time()
        self._model = OmniVoice.from_pretrained(
            self.model_name,
            device_map=self.device,
            dtype=torch.float32,
        )
        logger.info("Model loaded in %.1fs", time.time() - t0)

    def generate(
        self,
        text: str,
        voice_name: Optional[str] = None,
        ref_audio: Optional[str] = None,
        ref_text: Optional[str] = None,
        num_step: int = DEFAULT_NUM_STEP,
        speed: float = 1.0,
    ) -> Path:
        """Generate speech, return path to WAV file.

        Raises:
            CancelledError: If cancel() was called during generation.
        """
        self._ensure_model()
        self._cancel_event.clear()
        self._generating = True

        try:
            # Resolve voice from registry
            is_clone = False
            if voice_name and not ref_audio:
                entry = self.registry.get(voice_name)
                if entry is None:
                    raise ValueError(
                        f"Voice '{voice_name}' not found. "
                        f"Available: {', '.join(self.registry.list_names())}"
                    )
                ref_audio = str(Path(__file__).parent / entry["audio"])
                ref_text = ref_text or entry.get("ref_text")
                is_clone = True

            if ref_audio:
                is_clone = True

            kwargs = dict(text=text, num_step=num_step)
            if speed != 1.0:
                kwargs["speed"] = speed
            if ref_audio:
                kwargs["ref_audio"] = ref_audio
                if ref_text:
                    kwargs["ref_text"] = ref_text

            # Estimate total time for progress tracking
            secs_per_step = _SECS_PER_STEP_CLONE if is_clone else _SECS_PER_STEP_AUTO
            self._gen_estimated_secs = num_step * secs_per_step
            # Add Whisper time if cloning without ref_text
            if is_clone and not ref_text:
                self._gen_estimated_secs += 15  # Whisper transcription overhead

            logger.info(
                "Generating: text=%r, voice=%s, steps=%d, est=%.0fs",
                text[:50],
                voice_name or "(auto)",
                num_step,
                self._gen_estimated_secs,
            )

            self._gen_start_time = time.time()
            audio = self._model.generate(**kwargs)

            # Check cancel after generation (in case it wasn't checked during)
            if self._cancel_event.is_set():
                raise CancelledError("Generation cancelled by user")

            elapsed = time.time() - self._gen_start_time
            duration = audio[0].shape[1] / self._model.sampling_rate
            logger.info("Generated %.1fs audio in %.1fs", duration, elapsed)

            # Update benchmark for next estimate
            actual_secs_per_step = elapsed / num_step
            _update_benchmark(is_clone, actual_secs_per_step)

            out_path = Path(tempfile.mktemp(suffix=".wav"))
            torchaudio.save(str(out_path), audio[0], self._model.sampling_rate)
            return out_path
        finally:
            self._generating = False

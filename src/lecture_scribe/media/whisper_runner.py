"""Hardware-adaptive local OpenAI-Whisper transcription engine (Windows / macOS / Linux)."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from lecture_scribe.media.srt import SrtCue, write_srt_file
from lecture_scribe.utils import read_text_utf8


@dataclass(frozen=True)
class HardwareProfile:
    os_name: str
    device: str          # "cuda", "mps", "cpu"
    vram_gb: float       # 0.0 if unknown / CPU
    system_ram_gb: float
    gpu_name: str = ""


@dataclass(frozen=True)
class WhisperPlan:
    model: str
    device: str
    fp16: bool
    reason: str


def _detect_system_ram_gb() -> float:
    try:
        if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names and "SC_PHYS_PAGES" in os.sysconf_names:
            return (os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")) / (1024**3)
    except Exception:
        pass
    return 16.0


def detect_hardware() -> HardwareProfile:
    """Probe local CUDA VRAM, Apple Silicon MPS, or CPU RAM cleanly without crashing if torch is absent."""
    os_name = platform.system()
    ram_gb = _detect_system_ram_gb()
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            vram_gb = props.total_memory / (1024**3)
            return HardwareProfile(
                os_name=os_name,
                device="cuda",
                vram_gb=round(vram_gb, 2),
                system_ram_gb=round(ram_gb, 1),
                gpu_name=str(props.name),
            )
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return HardwareProfile(
                os_name=os_name,
                device="mps",
                vram_gb=0.0,
                system_ram_gb=round(ram_gb, 1),
                gpu_name="Apple Silicon MPS",
            )
    except Exception:
        pass
    return HardwareProfile(os_name=os_name, device="cpu", vram_gb=0.0, system_ram_gb=round(ram_gb, 1))


def select_whisper_plan(
    hw: HardwareProfile,
    *,
    source_lang: str = "en",
    model_override: str = "auto",
    device_override: str = "auto",
) -> WhisperPlan:
    """Choose the highest-quality OpenAI-Whisper model that fits comfortably on local hardware."""
    device = hw.device if device_override == "auto" else device_override
    # OpenAI-Whisper fp16 is reliable on CUDA; on CPU/MPS use fp32 for stability
    fp16 = device == "cuda"

    if model_override != "auto":
        return WhisperPlan(
            model=model_override,
            device=device,
            fp16=fp16,
            reason=f"Explicit user override (--whisper-model {model_override}) on {device}",
        )

    if device == "cuda":
        if hw.vram_gb >= 10.0:
            return WhisperPlan(
                model="large-v3",
                device="cuda",
                fp16=True,
                reason=f"Tier 1 CUDA GPU ({hw.gpu_name}, {hw.vram_gb:.1f} GB VRAM >= 10 GB)",
            )
        if hw.vram_gb >= 6.0:
            return WhisperPlan(
                model="large-v3-turbo",
                device="cuda",
                fp16=True,
                reason=f"Tier 2 CUDA GPU ({hw.gpu_name}, {hw.vram_gb:.1f} GB VRAM)",
            )
        if hw.vram_gb >= 4.0:
            model = "medium.en" if source_lang == "en" else "medium"
            return WhisperPlan(
                model=model,
                device="cuda",
                fp16=True,
                reason=f"Tier 3 CUDA GPU ({hw.gpu_name}, {hw.vram_gb:.1f} GB VRAM)",
            )

    if device == "mps":
        # OpenAI-Whisper has known sparse-tensor edge cases on older torch MPS builds;
        # we pick medium on Apple Silicon and safely fall back to CPU during load if MPS rejects an op.
        model = "medium.en" if source_lang == "en" else "medium"
        return WhisperPlan(
            model=model,
            device="mps",
            fp16=False,
            reason=f"Tier 3 Apple Silicon ({hw.system_ram_gb:.0f} GB unified RAM); safe CPU fallback enabled",
        )

    # Pure CPU tiers
    if hw.system_ram_gb >= 16.0:
        model = "medium.en" if source_lang == "en" else "medium"
        return WhisperPlan(
            model=model,
            device="cpu",
            fp16=False,
            reason=f"Tier 3 CPU ({hw.system_ram_gb:.0f} GB RAM)",
        )
    model = "small.en" if source_lang == "en" else "small"
    return WhisperPlan(
        model=model,
        device="cpu",
        fp16=False,
        reason=f"Tier 4 low-memory CPU ({hw.system_ram_gb:.0f} GB RAM)",
    )


def transcribe_audio_whisper(
    audio_path: Path,
    output_srt: Path,
    *,
    source_lang: str = "en",
    model: str = "auto",
    device: str = "auto",
    prompt_path: Path | None = None,
    initial_prompt: str = "",
) -> WhisperPlan:
    """Transcribe local audio to SRT using OpenAI-Whisper with automatic hardware tiering."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required by OpenAI-Whisper to decode audio. See docs/setup/ for install instructions.")

    hw = detect_hardware()
    plan = select_whisper_plan(hw, source_lang=source_lang, model_override=model, device_override=device)
    prompt_text = initial_prompt.strip()
    if not prompt_text and prompt_path and prompt_path.exists():
        prompt_text = read_text_utf8(prompt_path).strip()

    lang_arg = None if source_lang in ("auto", "mixed", "") else source_lang

    try:
        import whisper  # type: ignore
    except ImportError:
        # Fallback to `whisper` CLI if installed in another PATH tool
        if not shutil.which("whisper"):
            raise RuntimeError(
                'openai-whisper is not installed. Run: pip install "Lecture-Scribe[media]"'
            )
        cmd = [
            "whisper",
            str(audio_path.resolve()),
            "--model",
            plan.model,
            "--device",
            plan.device,
            "--output_format",
            "srt",
            "--output_dir",
            str(output_srt.parent.resolve()),
            "--fp16",
            "True" if plan.fp16 else "False",
        ]
        if lang_arg:
            cmd.extend(["--language", lang_arg])
        if prompt_text:
            cmd.extend(["--initial_prompt", prompt_text])
        subprocess.run(cmd, check=True)
        generated = output_srt.parent / (audio_path.stem + ".srt")
        if generated.exists() and generated.resolve() != output_srt.resolve():
            generated.replace(output_srt)
        return plan

    run_device = plan.device
    try:
        model_obj = whisper.load_model(plan.model, device=run_device)
        result = model_obj.transcribe(
            str(audio_path.resolve()),
            language=lang_arg,
            initial_prompt=prompt_text or None,
            fp16=plan.fp16,
            condition_on_previous_text=True,
        )
    except Exception:
        if run_device == "mps":
            # Graceful fallback for Apple Silicon MPS ops not yet supported by PyTorch
            run_device = "cpu"
            model_obj = whisper.load_model(plan.model, device="cpu")
            result = model_obj.transcribe(
                str(audio_path.resolve()),
                language=lang_arg,
                initial_prompt=prompt_text or None,
                fp16=False,
                condition_on_previous_text=True,
            )
            plan = WhisperPlan(plan.model, "cpu", False, plan.reason + " -> fell back to CPU")
        else:
            raise

    cues: list[SrtCue] = []
    for idx, seg in enumerate(result.get("segments", []), start=1):
        text = str(seg.get("text", "")).strip()
        start_ms = int(round(float(seg["start"]) * 1000))
        end_ms = int(round(float(seg["end"]) * 1000))
        if text and end_ms > start_ms:
            cues.append(SrtCue(index=idx, start_ms=start_ms, end_ms=end_ms, text=text))
    write_srt_file(output_srt, cues, reindex=True)
    return plan

"""
Hybrid Neural TTS Engine for Cactus Live Phone Calls & Vishing Simulations.
- Tier 1: Google AI Studio `gemini-2.5-flash-preview-tts` (24kHz WAV) when GEMINI_API_KEY is active & within quota.
- Tier 2: Microsoft Neural `edge-tts` (`uz-UZ-SardorNeural`, `ru-RU-DmitryNeural`, `en-US-AndrewMultilingualNeural`) —
  instantaneous MP3 synthesis, 100% free, native Uzbek/Russian/English pronunciation.
- Disk SHA-256 Audio Cache (`media/tts_cache/`) for 0ms repeat playback.
"""
import asyncio
import hashlib
import os
import threading
import wave
from pathlib import Path

from django.conf import settings

EDGE_VOICES = {
    "uz_male": "uz-UZ-SardorNeural",
    "uz_female": "uz-UZ-MadinaNeural",
    "ru_male": "ru-RU-DmitryNeural",
    "ru_female": "ru-RU-SvetlanaNeural",
    "en_male": "en-US-AndrewMultilingualNeural",
    "en_female": "en-US-AvaMultilingualNeural",
}


def _run_coro_sync(coro):
    """Safely run an async coroutine even if called inside an active ASGI thread/loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result_box = {"err": None}

    def _runner():
        try:
            asyncio.run(coro)
        except Exception as exc:
            result_box["err"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=12.0)
    if result_box["err"]:
        raise result_box["err"]


def synthesize_call_audio(
    text: str,
    *,
    lang: str = "uz",
    gender: str = "male",
    urgent: bool = True,
) -> str | None:
    """Returns relative URL `/media/tts_cache/<hash>.mp3|.wav` or None if offline."""
    clean_text = (text or "").strip()
    if not clean_text:
        return None

    cache_dir = Path(settings.MEDIA_ROOT) / "tts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256(f"{lang}:{gender}:{int(urgent)}:{clean_text}".encode("utf-8")).hexdigest()[:24]
    mp3_path = cache_dir / f"{digest}.mp3"
    wav_path = cache_dir / f"{digest}.wav"

    if wav_path.exists() and wav_path.stat().st_size > 800:
        return f"{settings.MEDIA_URL}tts_cache/{wav_path.name}"
    if mp3_path.exists() and mp3_path.stat().st_size > 800:
        return f"{settings.MEDIA_URL}tts_cache/{mp3_path.name}"

    # 1. Optional Gemini 2.5 Flash Native TTS when explicitly enabled & key configured
    gemini_key = (os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", "")).strip()
    use_gemini_tts = os.getenv("USE_GEMINI_TTS", "false").lower() in ("1", "true", "yes")
    if gemini_key and use_gemini_tts and not gemini_key.startswith("demo_"):
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=gemini_key)
            voice_name = "Kore" if gender == "female" else "Puck"
            tone_prefix = "Speak urgently like a stressed executive on a phone call: " if urgent else "Speak calmly: "
            resp = client.models.generate_content(
                model="gemini-2.5-flash-preview-tts",
                contents=f"{tone_prefix}{clean_text}",
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
                        )
                    ),
                ),
            )
            part = resp.candidates[0].content.parts[0]
            pcm_bytes = getattr(getattr(part, "inline_data", None), "data", None)
            if pcm_bytes and len(pcm_bytes) > 1000:
                with wave.open(str(wav_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(24000)
                    wf.writeframes(pcm_bytes)
                return f"{settings.MEDIA_URL}tts_cache/{wav_path.name}"
        except Exception:
            pass

    # 2. Primary Fast Neural TTS: Microsoft Edge Neural Voices (Uzbek / Russian / English MP3)
    try:
        import edge_tts

        voice_key = f"{lang if lang in ('uz', 'ru', 'en') else 'uz'}_{gender if gender in ('male', 'female') else 'male'}"
        voice = EDGE_VOICES.get(voice_key, "uz-UZ-SardorNeural")
        rate = "+9%" if urgent else "+2%"
        pitch = "-2Hz" if gender == "male" else "+0Hz"

        async def _save_mp3():
            comm = edge_tts.Communicate(clean_text, voice=voice, rate=rate, pitch=pitch)
            await comm.save(str(mp3_path))

        _run_coro_sync(_save_mp3())
        if mp3_path.exists() and mp3_path.stat().st_size > 500:
            return f"{settings.MEDIA_URL}tts_cache/{mp3_path.name}"
    except Exception:
        pass

    return None

"""Decode an untrusted audio file without letting its length decide the memory used."""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 16000


class AudioTooLongError(ValueError):
    pass


class UnreadableAudioError(ValueError):
    pass


def decode_bounded(path: str, max_seconds: float) -> np.ndarray:
    import av

    try:
        return _decode(path, max_seconds)
    except av.error.FFmpegError as exc:
        raise UnreadableAudioError("Unsupported or unreadable audio file") from exc


def _decode(path: str, max_seconds: float) -> np.ndarray:
    """16 kHz mono float32. Stops at the limit: a few MB of FLAC can hold ten hours of silence.

    Seconds are counted from decoded frames, before resampling: the header is a claim, and a
    tiny sample rate would make the resampled output huge.
    """
    import av

    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    chunks: list[np.ndarray] = []
    seconds = 0.0
    with av.open(path, mode="r", metadata_errors="ignore") as container:
        if not container.streams.audio:
            raise UnreadableAudioError("No audio stream")
        frames = iter(container.decode(audio=0))
        while True:
            try:
                frame = next(frames)
            except StopIteration:
                break
            except av.error.InvalidDataError:
                continue
            if not frame.sample_rate:
                raise UnreadableAudioError("Unsupported or unreadable audio file")
            seconds += frame.samples / frame.sample_rate
            if seconds > max_seconds:
                raise AudioTooLongError("Audio clip is too long")
            frame.pts = None
            chunks.extend(out.to_ndarray().reshape(-1) for out in resampler.resample(frame))
        if chunks:
            chunks.extend(out.to_ndarray().reshape(-1) for out in resampler.resample(None))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0

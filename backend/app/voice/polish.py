"""Light studio finishing for the voiceover.

Plain text-to-speech sounds thin and harsh, and the gaps are dead silence, which no real
recording has. This warms the low end, takes the edge off the hiss, evens out loud and soft
words, and lays a very quiet room tone underneath. Length and timing are not changed, so
caption timings measured on the unpolished audio stay correct.
"""

import subprocess

import numpy as np

FILTERS = (
    "highpass=f=70,"
    "equalizer=f=180:t=q:w=0.8:g=1.5,"
    "equalizer=f=3200:t=q:w=1.0:g=1.0,"
    "equalizer=f=7500:t=q:w=1.2:g=-2.5,"
    "lowpass=f=10500,"
    "acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120:makeup=2"
)
ROOM_TONE = 0.0008  # amplitude of the pink noise: far below the voice, but not digital zero
CEILING = 0.95  # nothing louder than this, so the filters can't cause clipping


def polish(samples: np.ndarray, rate: int) -> np.ndarray:
    """Return the finished audio, exactly as long as the input."""
    from ..video.render import find_ffmpeg  # imported here: the video package imports this one's models

    if not len(samples):
        return samples
    seconds = len(samples) / rate + 1
    graph = (
        f"[0:a]{FILTERS}[v];"
        f"[v][1:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit={CEILING}:level=disabled[o]"
    )
    done = subprocess.run(
        [
            find_ffmpeg(), "-hide_banner", "-loglevel", "error",
            "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0",
            "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude={ROOM_TONE}:sample_rate={rate}:duration={seconds:.2f}",
            "-filter_complex", graph, "-map", "[o]", "-f", "f32le", "-ar", str(rate), "-ac", "1", "pipe:1",
        ],
        input=samples.astype("<f4").tobytes(), capture_output=True,
    )
    if done.returncode:
        raise RuntimeError("could not polish the voiceover: " + done.stderr.decode(errors="replace")[-300:])
    out = np.frombuffer(done.stdout, dtype="<f4").astype(np.float32)
    if len(out) < len(samples):  # the filters may drop or add a few samples at the edges
        out = np.pad(out, (0, len(samples) - len(out)))
    return out[: len(samples)]

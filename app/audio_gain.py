"""Conservative per-call PCM normalization; never modify an already published WAV."""
import logging
import math
import os
from pathlib import Path
import wave

import numpy as np

DEFAULT_GAINS = {"dmr": 12.0, "p25": 6.0, "p25p2": 6.0, "nxdn": 12.0, "tetra": 6.0}
TARGET_RMS_DBFS = -18.0
PEAK_DBFS = -1.0
MIN_RMS_DBFS = -55.0
CHUNK = 32768
FULL_SCALE = 32768.0
LOG = logging.getLogger("scanner")


def validate_audio_gain(cfg):
    """Populate defaults for older configurations, validating every supplied value."""
    values = cfg.get("digital_audio_gain_db", DEFAULT_GAINS)
    if not isinstance(values, dict) or set(values) - set(DEFAULT_GAINS):
        raise ValueError("Ganho de áudio: protocolos inválidos")
    result = dict(DEFAULT_GAINS, **values)
    for p, value in result.items():
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 18:
            raise ValueError(f"Ganho de áudio {p}: limite entre 0 e 18 dB")
    cfg["digital_audio_gain_db"] = result
    return result


def normalize_wav(path, max_gain_db):
    """Return applied gain in dB. Two streaming passes, atomic swap on success.

    Only called on a closed, unpublished temporary WAV. A single constant
    gain preserves the original dynamics, durations and slot separation.
    """
    if not max_gain_db:
        return 0.0
    path = Path(path)
    tmp = path.with_name(path.name + ".gain.part")
    try:
        peak = 0.0
        total = 0.0
        count = 0
        with wave.open(str(path), "rb") as src:
            params = src.getparams()
            if params.nchannels != 1 or params.sampwidth != 2 or params.comptype != "NONE":
                return 0.0
            while raw := src.readframes(CHUNK):
                samples = np.frombuffer(raw, dtype="<i2").astype(np.float64)
                peak = max(peak, float(np.max(np.abs(samples))))
                total += float(np.sum(samples * samples))
                count += samples.size
        if not count or not peak:
            return 0.0
        rms = math.sqrt(total / count)
        if rms < FULL_SCALE * 10 ** (MIN_RMS_DBFS / 20):
            return 0.0
        ceiling = math.floor(FULL_SCALE * 10 ** (PEAK_DBFS / 20))
        factor = min(10 ** (max_gain_db / 20), FULL_SCALE * 10 ** (TARGET_RMS_DBFS / 20) / rms, ceiling / peak)
        # Already loud or near clipping: don't attenuate or amplify it.
        if factor <= 1.0001:
            return 0.0
        with wave.open(str(path), "rb") as src, wave.open(str(tmp), "wb") as dst:
            dst.setparams(params)
            while raw := src.readframes(CHUNK):
                x = np.frombuffer(raw, dtype="<i2").astype(np.float64)
                dst.writeframesraw(np.clip(np.rint(x * factor), -ceiling, ceiling).astype("<i2").tobytes())
        os.replace(tmp, path)
        return round(20 * math.log10(factor), 2)
    except (OSError, ValueError, wave.Error, EOFError):
        LOG.exception("Falha na normalização de áudio; mantendo WAV original: %s", path.name)
        return 0.0
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            LOG.warning("Não foi possível remover temporário de áudio: %s", tmp.name)

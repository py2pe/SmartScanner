"""Select an isolated decoder prefix; the legacy decoder remains untouched."""
from pathlib import Path

def decoder_bin(base):
    base = Path(base)
    current = base / 'decoder-current'
    # A broken explicit selection is an error, not a silent fallback.
    return (current if current.is_symlink() or current.exists() else base / 'decoder') / 'bin'

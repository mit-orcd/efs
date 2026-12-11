"""The bytes effects.py's writer process writes, shared with the script that checks them."""
import hashlib

R = 128 * 1024


def blob(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))

"""Repair a zip that got one wrong byte on its way: a memory or transfer fault, which is what most damaged
downloads have. When the zip lies in a .rar or .7z, two checksums cover the fault: that of the whole zip says
which byte must be how, and that of the file inside the zip proves it."""
from __future__ import annotations

import struct
import zipfile
import zlib

_POLY = 0xEDB88320
_TABLE = []
for _i in range(256):
    for _k in range(8):
        _i = (_i >> 1) ^ (_POLY if _i & 1 else 0)
    _TABLE.append(_i)
_INVERSE = [0] * 256                 # highest byte of a table entry -> its number
for _i, _v in enumerate(_TABLE):
    _INVERSE[_v >> 24] = _i
MOST = 200 * 1024 * 1024             # a bigger file inside the zip would take minutes


def _back(state: int) -> int:
    """The checksum difference one byte earlier."""
    i = _INVERSE[state >> 24]
    return ((state ^ _TABLE[i]) << 8) & 0xFFFFFFFF | i


def _apply(matrix: list[int], state: int) -> int:
    out = 0
    for k in range(32):
        if state >> k & 1:
            out ^= matrix[k]
    return out


def _jump(state: int, count: int) -> int:
    """``_back`` many times over, without going through every byte."""
    matrix = [_back(1 << k) for k in range(32)]
    while count:
        if count & 1:
            state = _apply(matrix, state)
        matrix = [_apply(matrix, m) for m in matrix]
        count >>= 1
    return state


def suspects(difference: int, size: int, start: int, end: int):
    """(place, what to XOR it with) for every byte in start..end that alone explains the difference between the
    checksum of a file of ``size`` bytes and the right one."""
    state = _jump(difference, size - end)
    inverse, table = _INVERSE, _TABLE
    for place in range(end - 1, start - 1, -1):
        i = inverse[state >> 24]
        state = ((state ^ table[i]) << 8) & 0xFFFFFFFF | i
        if state < 256:
            yield place, state


def checksum(path: str) -> int:
    crc = 0
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            crc = zlib.crc32(block, crc)
    return crc


def _damaged(path: str) -> zipfile.ZipInfo | None:
    """The first file in a zip that can't be read as it was packed."""
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            try:
                with z.open(info) as f:
                    while f.read(1 << 20):
                        pass
            except (zipfile.BadZipFile, zlib.error, EOFError):
                return info
    return None


def _is_whole(data: bytes, info: zipfile.ZipInfo) -> bool:
    if info.compress_type == zipfile.ZIP_DEFLATED:
        try:
            data = zlib.decompressobj(-15).decompress(data, info.file_size + 1)
        except zlib.error:
            return False
    return len(data) == info.file_size and zlib.crc32(data) == info.CRC


def mend(path: str, right: int) -> str:
    """Repair the zip at ``path``, whose checksum should be ``right``. Returns the name of the file inside it
    that was damaged, or '' when it can't be repaired; the zip is as it was then."""
    try:
        wrong = checksum(path)
        if wrong == right:
            return ""
        info = _damaged(path)
        if info is None or info.compress_size > MOST or info.flag_bits & 1 \
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            return ""
        with open(path, "r+b") as f:
            size = f.seek(0, 2)
            f.seek(info.header_offset)
            head = f.read(30)
            start = info.header_offset + 30 + sum(struct.unpack("<HH", head[26:30]))
            f.seek(start)
            data = bytearray(f.read(info.compress_size))
            for place, change in suspects(wrong ^ right, size, start, start + len(data)):
                data[place - start] ^= change
                if _is_whole(bytes(data), info):
                    f.seek(place)
                    f.write(bytes([data[place - start]]))
                    return info.filename
                data[place - start] ^= change
    except (OSError, RuntimeError, zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError, struct.error):
        pass
    return ""

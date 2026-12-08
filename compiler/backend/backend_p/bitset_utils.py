from __future__ import annotations

import re
from dataclasses import dataclass


_STOI_PATTERN = re.compile(r"^[+-]?\d+")


def cpp_stoi(text: str) -> int:
    matched = _STOI_PATTERN.match(text.strip())
    if matched is None:
        raise ValueError(f"Invalid integer: {text}")
    return int(matched.group(0))


@dataclass
class FixedBitSet:
    width: int
    value: int = 0

    def __post_init__(self) -> None:
        if self.width <= 0:
            raise ValueError("width must be positive")
        self.mask = (1 << self.width) - 1
        self.value &= self.mask

    def reset(self) -> None:
        self.value = 0

    def copy(self) -> "FixedBitSet":
        return FixedBitSet(self.width, self.value)

    def to_ulong(self) -> int:
        return self.value & self.mask

    def to_string(self) -> str:
        return format(self.to_ulong(), f"0{self.width}b")

    @classmethod
    def from_signed(cls, width: int, signed_value: int) -> "FixedBitSet":
        return cls(width, signed_value)

    def __int__(self) -> int:
        return self.to_ulong()

    def __ior__(self, other: int | "FixedBitSet") -> "FixedBitSet":
        self.value = (self.value | _as_int(other)) & self.mask
        return self

    def __iand__(self, other: int | "FixedBitSet") -> "FixedBitSet":
        self.value = (self.value & _as_int(other)) & self.mask
        return self

    def __or__(self, other: int | "FixedBitSet") -> "FixedBitSet":
        return FixedBitSet(self.width, self.value | _as_int(other))

    def __and__(self, other: int | "FixedBitSet") -> "FixedBitSet":
        return FixedBitSet(self.width, self.value & _as_int(other))

    def __getitem__(self, index: int) -> int:
        if index < 0 or index >= self.width:
            raise IndexError("bit index out of range")
        return (self.value >> index) & 1

    def __setitem__(self, index: int, bit: int) -> None:
        if index < 0 or index >= self.width:
            raise IndexError("bit index out of range")
        if bit:
            self.value |= 1 << index
        else:
            self.value &= ~(1 << index)
        self.value &= self.mask


def _as_int(value: int | FixedBitSet) -> int:
    if isinstance(value, FixedBitSet):
        return value.to_ulong()
    return int(value)


class CppMT19937:
    _W = 32
    _N = 624
    _M = 397
    _R = 31
    _A = 0x9908B0DF
    _U = 11
    _D = 0xFFFFFFFF
    _S = 7
    _B = 0x9D2C5680
    _T = 15
    _C = 0xEFC60000
    _L = 18
    _F = 1812433253

    _LOWER_MASK = (1 << _R) - 1
    _UPPER_MASK = ((1 << _W) - 1) & (~_LOWER_MASK)

    def __init__(self, seed: int) -> None:
        self.mt = [0] * self._N
        self.index = self._N
        self.mt[0] = seed & 0xFFFFFFFF
        for i in range(1, self._N):
            prev = self.mt[i - 1]
            self.mt[i] = (self._F * (prev ^ (prev >> (self._W - 2))) + i) & 0xFFFFFFFF

    def _twist(self) -> None:
        for i in range(self._N):
            x = (self.mt[i] & self._UPPER_MASK) + (self.mt[(i + 1) % self._N] & self._LOWER_MASK)
            x_a = x >> 1
            if x & 1:
                x_a ^= self._A
            self.mt[i] = self.mt[(i + self._M) % self._N] ^ x_a
        self.index = 0

    def next_uint32(self) -> int:
        if self.index >= self._N:
            self._twist()
        y = self.mt[self.index]
        self.index += 1

        y ^= (y >> self._U) & self._D
        y ^= (y << self._S) & self._B
        y ^= (y << self._T) & self._C
        y ^= y >> self._L
        return y & 0xFFFFFFFF


def cpp_uniform_int_distribution(gen: CppMT19937, low: int, high: int) -> int:
    if high < low:
        raise ValueError("high must be >= low")
    urange = high - low

    uerange = urange + 1
    if uerange <= 0xFFFFFFFF:
        scaled = _s_nd_u32(gen, uerange)
        return low + scaled

    urngrange = 0xFFFFFFFF
    scaling = urngrange // uerange
    past = uerange * scaling
    while True:
        value = gen.next_uint32()
        if value < past:
            return low + (value // scaling)


def _s_nd_u32(gen: CppMT19937, range_u32: int) -> int:
    range_u32 &= 0xFFFFFFFF
    product = (gen.next_uint32() * range_u32) & 0xFFFFFFFFFFFFFFFF
    low = product & 0xFFFFFFFF
    if low < range_u32:
        threshold = ((-range_u32) & 0xFFFFFFFF) % range_u32
        while low < threshold:
            product = (gen.next_uint32() * range_u32) & 0xFFFFFFFFFFFFFFFF
            low = product & 0xFFFFFFFF
    return (product >> 32) & 0xFFFFFFFF

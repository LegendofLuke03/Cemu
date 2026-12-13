"""Numeric helpers adapted from the original toolkit; HD trig uses interleaved entries."""
import math

from . import memory
from .profile import require_supported


def clamp(value, low, high):
    return max(low, min(high, value))


def nfmod(value, modulus):
    return value % modulus


def hw_wrap(value):
    return int(value) & 0xFFFF


def to_s16(value):
    return ((int(value) + 0x8000) & 0xFFFF) - 0x8000


def halfword_to_deg(value):
    return hw_wrap(value) * 360 / 65536


def deg_to_halfword(value):
    return int((value % 360) * 65536 / 360) & 0xFFFF


def dist2d(x, z, other_x, other_z):
    return math.hypot(other_x - x, other_z - z)


def angle2d_hw(x, z, other_x, other_z):
    return deg_to_halfword(math.degrees(math.atan2(other_x - x, other_z - z)))


def trig_halfword(angle):
    p = require_supported()
    index = (int(angle) & 0xFFFF) >> 3
    address = p.trig_table + index * 8
    return memory.read_f32(address), memory.read_f32(address + 4)


def project2d(x, z, angle_deg, distance, lookup=False):
    if lookup:
        sine, cosine = trig_halfword(deg_to_halfword(angle_deg))
    else:
        angle = math.radians(angle_deg)
        sine, cosine = math.sin(angle), math.cos(angle)
    return x + distance * sine, z + distance * cosine


def cLib_addCalcAngleS(value, target, scale, max_step, min_step, *, wrap16=True):
    """Original helper's signed, truncation-toward-zero angle easing."""
    convert = to_s16 if wrap16 else int
    value, target = convert(value), convert(target)
    difference = convert(target - value)
    if value != target:
        step = int(difference / scale) if scale else difference
        if abs(step) > min_step:
            value += clamp(step, -max_step, max_step)
        else:
            value += min_step if difference >= 0 else -min_step
            remaining = convert(target - value)
            if (difference >= 0 and remaining <= 0) or (difference < 0 and remaining >= 0):
                value = target
    value = convert(value)
    return value, convert(target - value)

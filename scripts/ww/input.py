"""Wii U VPAD CSV input format. GameCube/GBA recordings are not interchangeable."""
import csv
import math

from cemu import controller

BUTTONS = dict(A=0x8000, B=0x4000, X=0x2000, Y=0x1000, L=0x20, R=0x10,
               ZL=0x80, ZR=0x40, Plus=0x8, Minus=0x4, Home=0x2,
               Up=0x200, Down=0x100, Left=0x800, Right=0x400,
               StickR=0x20000, StickL=0x40000)
AXES = ("left_x", "left_y", "right_x", "right_y")
HEADERS = ("format", "frame", "buttons") + AXES
FORMAT = "cemu-vpad-1"


def validate(state):
    buttons = int(state.get("buttons", 0))
    if not 0 <= buttons <= 0xFFFFFFFF:
        raise ValueError("VPAD buttons must fit in 32 bits.")
    result = {"buttons": buttons}
    for name in AXES:
        value = float(state.get(name, 0.0))
        if not math.isfinite(value) or not -1 <= value <= 1:
            raise ValueError(f"{name} must be finite and within [-1, 1].")
        result[name] = value
    return result


def load_csv(path):
    result = {}
    with open(path, newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != HEADERS:
            raise ValueError("Expected cemu-vpad-1 columns; GameCube/GBA CSVs require conversion.")
        for number, row in enumerate(reader, 2):
            if row["format"] != FORMAT:
                raise ValueError(f"Unsupported recording format on line {number}.")
            frame = int(row["frame"])
            if frame < 0 or frame in result:
                raise ValueError(f"Negative or duplicate recording frame on line {number}.")
            result[frame] = validate(row)
    return result


def read_state(port=0):
    return validate(controller.get_state(port))


def apply_state(state, port=0):
    controller.set_state(port, validate(state))


def release(port=0):
    controller.clear_state(port)

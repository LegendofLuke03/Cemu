"""Overlay helpers that use newer Cemu overlay options when the running build has them.

Bold text (overlay.text(..., bold=True)) and per-group mesh line thickness/opacity
(overlay.mesh(..., thickness=, opacity=)) arrived with a later Cemu build; on an older build the
scripts still run, with plain text and the camera's shared line thickness.
"""
import inspect

from cemu import overlay


def _accepts(function, name):
    try:
        return name in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False


BOLD = _accepts(overlay.text, "bold")
GROUP_STYLE = _accepts(overlay.mesh, "thickness")   # also means mesh groups 0-11 (older builds: 0-8)
BACKGROUND = _accepts(overlay.mesh_camera, "background")
POINTER = hasattr(overlay, "mouse") and hasattr(overlay, "capture_mouse")
OCCLUSION = hasattr(overlay, "mesh_occluder") and _accepts(overlay.mesh_camera, "occlude")


def mesh_camera(view, proj, background=0, occlude=False, **options):
    """overlay.mesh_camera, with a background colour over the game image and occlusion (hide what
    is behind the mesh_occluder triangles) when the running build supports them."""
    if BACKGROUND:
        options["background"] = background
    if OCCLUSION:
        options["occlude"] = occlude
    overlay.mesh_camera(view, proj, **options)


OUTLINE = ((-1, 0), (2, 0), (0, -1), (0, 1), (-1, -1), (2, 1), (-1, 1), (2, -1))


def text(pos, color, value, size=14, bold=True):
    """overlay.text, bold: natively when this Cemu build supports it, otherwise drawn the same way
    from plain text commands (a dark outline, then the text struck twice one pixel apart)."""
    if BOLD:
        overlay.text(pos, color, value, size, bold=bold)
        return
    if bold:
        x, y = pos
        outline = min(0xE6, color >> 24) << 24
        for dx, dy in OUTLINE:
            overlay.text((x + dx, y + dy), outline, value, size)
        overlay.text((x + 1, y), color, value, size)
    overlay.text(pos, color, value, size)


def scale_alpha(color, factor):
    """color with its alpha multiplied by factor (clamped to 0-1)."""
    factor = max(0.0, min(1.0, factor))
    return (int(round((color >> 24) * factor)) << 24) | (color & 0xFFFFFF)


def mesh(group, positions, colors, lines=False, on_top=False, thickness=0.0, opacity=-1.0):
    """overlay.mesh with this group's own line thickness/opacity when supported."""
    if GROUP_STYLE:
        overlay.mesh(group, positions, colors, lines=lines, on_top=on_top, thickness=thickness, opacity=opacity)
    else:
        overlay.mesh(group, positions, colors, lines=lines, on_top=on_top)

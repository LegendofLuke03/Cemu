"""Collision layers of BotW's physics (USA v208): what a Havok body's collision filter word says it is, and what it
collides with, for naming actor colliders in the world view.

Layer names: the game's own enum lists (the comma-separated strings at 0x102B2640, entity layers 0-31 then sensor
layers 32-55, and 0x102B2AD4 for the ground hit types). The two kinds of layer live in two Havok worlds; a body's
layer type picks its base (FUN_0332EC50: entity 0, sensor 32) and its filter word keeps the layer within it.

Filter word: hkpCollidable broadphase handle filter info, hkpRigidBody +0x2C (collidable +0x10, handle +0x24, info
+0x8 in it). Layout: KingSystem's EntityCollisionMask / SensorCollisionMask (Switch decomp, physDefines.h). Entity,
regular: layer bits 0-4, ground collision mode 5-6, water mode 7, group handler 16-25, its own ground hit type
26-29, ragdoll bit 30. Entity with bit 31 set: a ground hit mask instead: bits 8-23 one bit per ground hit type the
body stops (a wall that stops only Animal stops horses but not Link), layer bits 25-29. Sensor: layer bits 0-4
(plus 32). Entity or sensor: the ksys RigidBody (hkpRigidBody userData +0x0C) flags +0x50, bit 0 IsSensor (bit 0x8
IsAddedToWorld, as the Horse Slide notes found). The raw word is shown with each name.

What each layer collides with comes from the game's Physics/System/EntityLayerTable.bphyslayer and
SensorLayerTable.bphyslayer, decoded by decode.py into decode/physics_layers.json (not kept in the scripts).
"""
import json
import os

ENTITY_LAYERS = (
    "EntityObject", "EntitySmallObject", "EntityGroundObject", "EntityPlayer", "EntityNPC", "EntityRagdoll",
    "EntityWater", "EntityAirWall", "EntityGround", "EntityGroundSmooth", "EntityGroundRough", "EntityRope",
    "EntityTree", "EntityNPC_NoHitPlayer", "EntityHitOnlyWater", "EntityWallForClimb", "EntityHitOnlyGround",
    "EntityQueryCustomReceiver", "EntityForbidden18", "EntityNoHit", "EntityMeshVisualizer", "EntityForbidden21",
    "EntityForbidden22", "EntityForbidden23", "EntityForbidden24", "EntityForbidden25", "EntityForbidden26",
    "EntityForbidden27", "EntityForbidden28", "EntityForbidden29", "EntityForbidden30", "EntityEnd")
SENSOR_LAYERS = (
    "SensorObject", "SensorSmallObject", "SensorPlayer", "SensorEnemy", "SensorNPC", "SensorHorse", "SensorRope",
    "SensorAttackPlayer", "SensorAttackEnemy", "SensorChemical", "SensorTerror", "SensorHitOnlyInDoor",
    "SensorInDoor", "SensorReserve13", "SensorReserve14", "SensorChemicalElement", "SensorAttackCommon",
    "SensorQueryOnly", "SensorTree", "SensorCamera", "SensorMeshVisualizer", "SensorNoHit", "SensorReserve20",
    "SensorCustomReceiver", "SensorEnd")
GROUND_HIT = ("Player", "Animal", "NPC", "Camera", "AttackHitPlayer", "AttackHitEnemy", "Arrow", "Bomb", "Magnet",
              "CameraBody", "IK", "Grudge", "MovingTrolley", "LineOfSight", "Giant", "HitAll", "Ignore")
FILTER_INFO = 0x2C                       # hkpRigidBody -> collision filter word
USER, FLAGS, IS_SENSOR = 0x0C, 0x50, 0x1     # hkpRigidBody -> ksys RigidBody; its flags; IsSensor
SKIP = {"MeshVisualizer", "CustomReceiver", "QueryCustomReceiver"}    # debug / query layers: not worth a name
SHORT = {"Player": "Link"}

TABLES = {}                              # {"entity": {layer: [layers it collides with]}, "sensor": {...}}


def load(decode):
    """Read decode/physics_layers.json once (missing: names without what they collide with)."""
    if TABLES:
        return TABLES
    try:
        with open(os.path.join(decode, "physics_layers.json"), encoding="utf-8") as source:
            data = json.load(source)
        for kind in ("entity", "sensor"):
            if isinstance(data.get(kind), dict):
                TABLES[kind] = {k: list(v) for k, v in data[kind].items() if isinstance(v, list)}
    except (OSError, ValueError, AttributeError):
        pass
    return TABLES


def clear_cache():
    """Drop the layer tables so the next load() reads physics_layers.json again."""
    TABLES.clear()


def decode_word(word, sensor):
    """(layer name, ground hit types it stops or None, own ground hit type or None) of a filter word."""
    names = SENSOR_LAYERS if sensor else ENTITY_LAYERS
    if word & 0x80000000 and not sensor:
        index = (word >> 25) & 0x1F
        stops = [GROUND_HIT[i] for i in range(16) if word >> (8 + i) & 1]
        return (names[index] if index < len(names) else f"layer {index}"), stops, None
    index = word & 0x1F
    own = (word >> 26) & 0xF
    return (names[index] if index < len(names) else f"layer {index}"), None, \
        (GROUND_HIT[own] if not sensor and own < len(GROUND_HIT) and own not in (15, 16) else None)


def short(layer):
    name = layer[6:] if layer.startswith(("Entity", "Sensor")) else layer
    return SHORT.get(name, name)


def describe(word, sensor):
    """'EntityAirWall, only stops Animal' / 'EntityObject, stops Link, NPC, ...' / 'SensorEnemy, senses ...'."""
    layer, stops, _own = decode_word(word, sensor)
    if stops is not None:
        return f"{layer}, only stops {', '.join(stops) or 'nothing'} (ground hit)"
    hits = TABLES.get("sensor" if sensor else "entity", {}).get(layer)
    if hits is None:
        return layer
    shown = [short(h) for h in hits if short(h) not in SKIP]
    verb = "senses" if sensor else "hits"
    if not shown:
        return f"{layer}, {verb} nothing"
    return f"{layer}, {verb} {', '.join(shown[:7])}" + (f" +{len(shown) - 7}" if len(shown) > 7 else "")

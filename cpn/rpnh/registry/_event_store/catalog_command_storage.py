"""Physical encoding only for a newly selected Registry bootstrap catalog.

Normal commands remain the original JSON. No new authority, index, metadata
digest, transaction protocol, shared store or old-root migration. Old binaries
must not open the opt-in root; this reader handles both physical representations.
"""
from __future__ import annotations

import base64
import binascii
import json
import zlib

PLAIN = "plain"
STATIC_CATALOG_ZLIB = "static-catalog-zlib-v1"
CATALOG_KEY = "registry-type-catalog:rpnh-v1"
_PREFIX = "_rpnh_storage_catalog_command_"
_TAG = _PREFIX + "v1"
_FORMAT = "rpnh/static-catalog-command-metadata-zlib-json/v1"
_SLOT = {"$rpnh_storage_metadata_slot": "static_catalog_bundle"}
_KEYS = frozenset(("branch_id", "events", "expected_dependency_root_predecessor",
                   "expected_snapshot_predecessors", "net_instance_id",
                   "objects", "relations", "task_round_id"))


def require_fresh_catalog_storage_profile(profile):
    if type(profile) is not str or profile not in (PLAIN, STATIC_CATALOG_ZLIB):
        raise ValueError("unknown fresh Registry catalog command storage profile")
    return profile


def _canonical(value):
    # Exactly the existing command serializer; do not change logical material.
    return json.dumps(value, sort_keys=True)


def _exact_catalog_slots(material, *, encoded):
    if (type(material) is not dict or set(material) != _KEYS
            or material["task_round_id"] is not None
            or material["net_instance_id"] is not None
            or material["relations"] != []
            or material["expected_snapshot_predecessors"] != {}
            or material["expected_dependency_root_predecessor"] is not None
            or type(material["objects"]) is not list
            or type(material["events"]) is not list
            or len(material["objects"]) != 1 or len(material["events"]) != 2):
        raise ValueError("not the exact isolated static catalog command")
    obj = material["objects"][0]
    event, terminal = material["events"]
    if (type(obj) is not dict or type(event) is not dict
            or type(terminal) is not dict
            or obj["object_type"] != "registry_type_catalog/v1"
            or obj["producer_invocation_id"] is not None
            or event["event_type"] != "object_version_published/v1"
            or terminal["event_type"] != "transaction_committed/v1"
            or terminal["payload"] != {"fact_count":1,"object_count":1,"relation_count":0}):
        raise ValueError("not the original static catalog publication")
    payload = event["payload"]
    if (type(payload) is not dict
            or any(obj[k] != payload[k] for k in ("object_type","logical_id","version_id"))):
        raise ValueError("catalog object and original event differ")
    if encoded:
        if obj["metadata"] != _SLOT or payload["metadata"] != _SLOT:
            raise ValueError("encoded catalog metadata slots differ")
    elif type(obj["metadata"]) is not dict or obj["metadata"] != payload["metadata"]:
        raise ValueError("original catalog metadata slots are not equal")
    return obj, payload


def encode_fresh_catalog_command(raw, idempotency_key):
    """Called only at the original fresh opted-in transaction INSERT."""
    if idempotency_key != CATALOG_KEY:
        return raw
    material = json.loads(raw)
    if _canonical(material) != raw:
        return raw
    try:
        obj, payload = _exact_catalog_slots(material, encoded=False)
    except (ValueError, KeyError, TypeError):
        # Only the exact ordinary isolated catalog shape belongs to the codec.
        return raw
    metadata = _canonical(obj["metadata"]).encode("utf-8")
    compressed = zlib.compress(metadata)
    obj["metadata"] = dict(_SLOT)
    payload["metadata"] = dict(_SLOT)
    material[_TAG] = {"format":_FORMAT, "metadata_utf8_bytes":len(metadata),
                      "zlib_b64":base64.b64encode(compressed).decode("ascii")}
    stored = _canonical(material)
    return stored if len(stored.encode("utf-8")) < len(raw.encode("utf-8")) else raw


def _restore_metadata(marker):
    if (type(marker) is not dict
            or set(marker) != {"format","metadata_utf8_bytes","zlib_b64"}
            or marker["format"] != _FORMAT):
        raise ValueError("unknown catalog command storage encoding")
    n = marker["metadata_utf8_bytes"]
    if type(n) is not int or n < 1 or type(marker["zlib_b64"]) is not str:
        raise ValueError("invalid catalog command metadata byte count")
    packed = base64.b64decode(marker["zlib_b64"], validate=True)
    # Respect the supplied original length while avoiding one allocation
    # controlled by a corrupted on-disk length. There is no arbitrary limit
    # on legitimate extended catalog metadata.
    stream = zlib.decompressobj()
    pending = packed
    blocks = []
    total = 0
    while pending:
        part = stream.decompress(pending, min(1 << 20, n - total + 1))
        total += len(part)
        if total > n:
            raise ValueError("catalog command metadata exceeds its original count")
        if part:
            blocks.append(part)
        if stream.eof:
            break
        new_pending = stream.unconsumed_tail
        if new_pending == pending and not part:
            raise ValueError("catalog command compressed stream made no progress")
        pending = new_pending
    if total != n or not stream.eof or stream.unused_data or stream.unconsumed_tail:
        raise ValueError("not one complete exact catalog metadata stream")
    data = b"".join(blocks)
    metadata = json.loads(data)
    if type(metadata) is not dict or _canonical(metadata).encode("utf-8") != data:
        raise ValueError("original canonical catalog metadata cannot be restored")
    return metadata


def load_command_material(raw, idempotency_key):
    """Normal decoded original command; storage marker never escapes."""
    from ..event_store import RegistryCorruptError
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        # Preserve the original plain JSON error route. A malformed reserved
        # physical representation is an affected Registry corruption.
        if type(raw) is str and raw.lstrip().startswith('{"' + _PREFIX):
            raise RegistryCorruptError("malformed catalog command storage") from exc
        raise
    if type(value) is not dict:
        return value
    if _TAG not in value:
        if any(k.startswith(_PREFIX) for k in value):
            raise RegistryCorruptError("unknown catalog command storage marker")
        return value
    try:
        if idempotency_key != CATALOG_KEY or _canonical(value) != raw:
            raise ValueError("catalog storage marker crossed its exact command")
        marker = value.pop(_TAG)
        obj, payload = _exact_catalog_slots(value, encoded=True)
        metadata = _restore_metadata(marker)
        obj["metadata"] = metadata
        payload["metadata"] = metadata
        _exact_catalog_slots(value, encoded=False)
    except (ValueError, KeyError, TypeError, OverflowError, UnicodeError,
            binascii.Error, zlib.error) as exc:
        raise RegistryCorruptError("invalid exact catalog command storage") from exc
    return value


class _DecodedReplayRow(dict):
    """One original current replay row, decoded only once in that write cut."""
    __slots__ = ("material",)

    def __init__(self, row, material):
        super().__init__(row)
        self.material = material


def normalize_catalog_replay_row(row):
    if row is None or row["idempotency_key"] != CATALOG_KEY:
        return row
    raw = row["command_json"]
    # The writer's original sorted JSON places the reserved marker first.
    # Ordinary legacy rows keep their existing parse/validation order.
    if type(raw) is str and raw.startswith('{"' + _TAG + '":'):
        return _DecodedReplayRow(row, load_command_material(raw, CATALOG_KEY))
    return row


def load_command_row(row):
    if type(row) is _DecodedReplayRow:
        return row.material
    return load_command_material(row["command_json"], row["idempotency_key"])

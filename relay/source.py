from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pydicom
from PIL import Image

from .contract import Rejected, canonical, sha

ROOT = Path(__file__).resolve().parents[1]


def dataset(raw):
    if len(raw) > 2_000_000:
        raise Rejected("Object exceeds the selected source profile")
    try:
        ds = pydicom.dcmread(io.BytesIO(raw))
        if str(ds.file_meta.TransferSyntaxUID) != "1.2.840.10008.1.2.1":
            raise Rejected(
                "Only the pinned Explicit VR Little Endian profile is accepted"
            )
        if (
            int(ds.Rows),
            int(ds.Columns),
            int(ds.BitsAllocated),
            int(ds.BitsStored),
            int(ds.PixelRepresentation),
        ) != (512, 416, 16, 12, 0):
            raise Rejected("Pixel profile differs from the selected series")
        if (
            str(ds.PhotometricInterpretation) != "MONOCHROME2"
            or int(ds.SamplesPerPixel) != 1
        ):
            raise Rejected("Unsupported photometric profile")
        if len(ds.PixelData) != 512 * 416 * 2:
            raise Rejected("Unexpected Pixel Data length")
        return ds
    except (
        AttributeError,
        KeyError,
        ValueError,
        TypeError,
        EOFError,
        OSError,
        pydicom.errors.InvalidDicomError,
    ) as exc:
        if isinstance(exc, Rejected):
            raise
        raise Rejected("Malformed or unsupported DICOM object") from exc


def identity(raw):
    ds = dataset(raw)
    return {
        "sop_instance_uid": str(ds.SOPInstanceUID),
        "sop_class_uid": str(ds.SOPClassUID),
        "study_instance_uid": str(ds.StudyInstanceUID),
        "series_instance_uid": str(ds.SeriesInstanceUID),
        "instance_number": int(ds.InstanceNumber),
        "rows": int(ds.Rows),
        "columns": int(ds.Columns),
        "pixel_data_sha256": sha(ds.PixelData),
        "semantic_sha256": sha(canonical(ds.to_json_dict())),
        "sha256": sha(raw),
        "bytes": len(raw),
    }


class Catalog:
    def __init__(self, root=ROOT / "sources"):
        self.root = Path(root)
        manifest_bytes = (self.root / "manifest.json").read_bytes()
        self.manifest = json.loads(manifest_bytes)
        raw = (self.root / self.manifest["archive"]["file"]).read_bytes()
        if (
            sha(raw) != self.manifest["archive"]["sha256"]
            or len(raw) != self.manifest["archive"]["bytes"]
        ):
            raise Rejected("Pinned publisher archive mismatch")
        self.archive = raw
        self.raw = {}
        self.items = []
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for entry in self.manifest["instances"]:
                data = archive.read(entry["file"])
                if (
                    sha(data) != entry["sha256"]
                    or hashlib.md5(data).hexdigest() != entry["publisher_md5"]
                ):
                    raise Rejected("Pinned instance hash mismatch")
                item = identity(data)
                if any(
                    item[field] != entry[field]
                    for field in (
                        "sop_instance_uid",
                        "instance_number",
                        "pixel_data_sha256",
                    )
                ):
                    raise Rejected("Publisher metadata does not match object")
                if (
                    item["series_instance_uid"] != self.manifest["series_instance_uid"]
                    or item["study_instance_uid"] != self.manifest["study_instance_uid"]
                ):
                    raise Rejected("Study or series mismatch")
                item.update(
                    {
                        "file": entry["file"],
                        "position_mm": entry["position_mm"],
                        "window_center": entry["window_center"],
                        "window_width": entry["window_width"],
                    }
                )
                self.items.append(item)
                self.raw[item["sop_instance_uid"]] = data
        self.items.sort(key=lambda item: float(item["position_mm"][2]))
        if (
            len(self.items) != 12
            or len(self.raw) != 12
            or [item["instance_number"] for item in self.items] != list(range(1, 13))
        ):
            raise Rejected("Incomplete or ambiguous selected series")
        self.by_uid = {item["sop_instance_uid"]: item for item in self.items}
        self.source_id = sha(
            canonical({"manifest": sha(manifest_bytes), "archive": sha(raw)})
        )

    def classify(self, raw):
        try:
            item = identity(raw)
        except Rejected as exc:
            return {
                "sha256": sha(raw),
                "bytes": len(raw),
                "classification": "quarantined",
                "reason": str(exc),
                "sop_instance_uid": None,
            }
        expected = self.by_uid.get(item["sop_instance_uid"])
        if expected is None:
            reason = "SOP Instance UID is outside the pinned complete series"
        elif item["semantic_sha256"] != expected["semantic_sha256"]:
            reason = "Same SOP Instance UID has changed dataset content"
        else:
            reason = None
        return {
            **item,
            "classification": "valid" if reason is None else "quarantined",
            "reason": reason,
        }

    def image(self, number, center=None, width=None, thumbnail=False):
        item = self.items[number - 1]
        ds = dataset(self.raw[item["sop_instance_uid"]])
        center = float(item["window_center"]) if center is None else float(center)
        width = float(item["window_width"]) if width is None else float(width)
        if (
            not np.isfinite(center)
            or not np.isfinite(width)
            or not 1 <= width <= 8192
            or not -4096 <= center <= 8192
        ):
            raise Rejected("Window center/width outside the bounded display range")
        # DICOM PS3.3 C.11.2 LINEAR window: center-0.5 and width-1, including width=1.
        values = (
            np.frombuffer(ds.PixelData, dtype="<u2")
            .reshape(512, 416)
            .astype(np.float64)
        )
        if width == 1:
            rendered = np.where(values <= center - 0.5, 0, 255)
        else:
            rendered = np.clip(
                ((values - (center - 0.5)) / (width - 1) + 0.5) * 255, 0, 255
            )
        image = Image.fromarray(np.rint(rendered).astype(np.uint8))
        if thumbnail:
            image.thumbnail((70, 86), Image.Resampling.LANCZOS)
        result = io.BytesIO()
        image.save(result, format="PNG")
        return result.getvalue()

    def authored_conflict(self, uid):
        ds = dataset(self.raw[uid])
        pixels = bytearray(ds.PixelData)
        pixels[0] ^= 1
        ds.PixelData = bytes(pixels)
        out = io.BytesIO()
        ds.save_as(out, enforce_file_format=True)
        return out.getvalue()

    def sample(self, number, row, column):
        if not (
            type(row) is int
            and type(column) is int
            and 0 <= row < 512
            and 0 <= column < 416
        ):
            raise Rejected("Pixel coordinates are outside 512 × 416")
        ds = dataset(self.raw[self.items[number - 1]["sop_instance_uid"]])
        offset = (row * 416 + column) * 2
        word = ds.PixelData[offset : offset + 2]
        return {
            "row": row,
            "column": column,
            "stored_value": int.from_bytes(word, "little"),
            "little_endian_bytes": word.hex(" "),
            "units": "Arbitrary MR intensity; no physical or diagnostic interpretation",
        }

"""Reads GPX 1.0 / 1.1 files (tracks, or routes as fallback) into a ``Route``."""

import xml.etree.ElementTree as ET
from pathlib import Path

from openrolle.core.models import TrackPoint
from openrolle.core.route import Route

DEMO_GPX = Path(__file__).resolve().parent.parent / "data" / "demo.gpx"


class GpxError(ValueError):
    """The file is not a usable GPX file."""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name]


def _text(el: ET.Element, name: str) -> str | None:
    found = _children(el, name)
    return found[0].text.strip() if found and found[0].text else None


def _point(el: ET.Element) -> TrackPoint:
    try:
        lat, lon = float(el.attrib["lat"]), float(el.attrib["lon"])
        ele = _text(el, "ele")
        return TrackPoint(lat=lat, lon=lon, ele=float(ele) if ele is not None else None)
    except (KeyError, ValueError) as exc:
        raise GpxError(f"invalid point: {ET.tostring(el, encoding='unicode')[:80]}") from exc


def parse_gpx(text: str) -> tuple[str | None, list[TrackPoint]]:
    """Return (name, points). Uses all track segments; falls back to route points."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise GpxError(f"not a valid GPX/XML file: {exc}") from exc

    for kind, point_tag in (("trk", "trkpt"), ("rte", "rtept")):
        containers = _children(root, kind)
        points: list[TrackPoint] = []
        for container in containers:
            holders = _children(container, "trkseg") if kind == "trk" else [container]
            for holder in holders:
                points.extend(_point(p) for p in _children(holder, point_tag))
        if points:
            return _text(containers[0], "name") or _text(root, "name"), points

    raise GpxError("GPX file contains no track or route points")


def load_gpx(path: str | Path = DEMO_GPX) -> Route:
    path = Path(path)
    name, points = parse_gpx(path.read_text(encoding="utf-8"))
    try:
        return Route(points, name=name or path.stem)
    except ValueError as exc:
        raise GpxError(str(exc)) from exc

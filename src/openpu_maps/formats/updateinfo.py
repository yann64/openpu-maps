"""Generic parser for UpdateInfo.xml.

Its schema is not yet known (no real pack has been inspected from this project), so this only
flattens the generic XML structure into plain dicts rather than assuming any fields. Harden this
once real samples are available, and record what is learned in docs/findings/.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET


def parse(xml_bytes: bytes) -> dict:
    root = ET.fromstring(xml_bytes)  # noqa: S314 - local update-pack metadata, not untrusted web input
    return _flatten(root)


def _flatten(element: ET.Element) -> dict:
    result: dict = {"tag": element.tag}
    if element.attrib:
        result["attrib"] = dict(element.attrib)
    text = (element.text or "").strip()
    if text:
        result["text"] = text
    children = [_flatten(child) for child in element]
    if children:
        result["children"] = children
    return result

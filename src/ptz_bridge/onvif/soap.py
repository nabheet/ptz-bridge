from __future__ import annotations

import xml.etree.ElementTree as ET

NS_S = "http://www.w3.org/2003/05/soap-envelope"
NS_TDS = "http://www.onvif.org/ver10/device/wsdl"
NS_TRT = "http://www.onvif.org/ver10/media/wsdl"
NS_TPTZ = "http://www.onvif.org/ver20/ptz/wsdl"
NS_TT = "http://www.onvif.org/ver10/schema"

NAMESPACES = {
    "s": NS_S,
    "tds": NS_TDS,
    "trt": NS_TRT,
    "tptz": NS_TPTZ,
    "tt": NS_TT,
}


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def envelope(inner: str, header: str = "") -> bytes:
    ns = " ".join(f'xmlns:{prefix}="{uri}"' for prefix, uri in NAMESPACES.items())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<s:Envelope {ns}>{header}<s:Body>{inner}</s:Body></s:Envelope>"
    ).encode()


def parse(body: bytes) -> tuple[str, ET.Element]:
    root = ET.fromstring(body)
    body_el = root.find(f"{{{NS_S}}}Body")
    if body_el is None or not list(body_el):
        raise ValueError("SOAP body is empty")
    operation = list(body_el)[0]
    return local(operation.tag), operation


def child(element: ET.Element, name: str) -> ET.Element | None:
    for item in list(element):
        if local(item.tag) == name:
            return item
    return None


def child_text(element: ET.Element, name: str, default: str | None = None) -> str | None:
    item = child(element, name)
    if item is None or item.text is None:
        return default
    return item.text.strip()


def attr(element: ET.Element, name: str, default: str | None = None) -> str | None:
    for key, value in element.attrib.items():
        if local(key) == name:
            return value
    return default


def fault(message: str) -> bytes:
    return envelope(
        "<s:Fault><s:Code><s:Value>s:Receiver</s:Value></s:Code>"
        f"<s:Reason><s:Text xml:lang=\"en\">{message}</s:Text></s:Reason></s:Fault>"
    )

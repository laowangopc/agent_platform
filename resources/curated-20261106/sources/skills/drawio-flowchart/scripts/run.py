#!/usr/bin/env python3
"""Generate an editable flowchart using Graphviz, official libavoid, and label placement."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_RUNTIME = Path("D:/CodexRuntime/drawio-tools")
KINDS = {"task", "gateway", "event", "subprocess", "note"}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def validate_spec(value):
    if not isinstance(value, dict):
        raise ValueError("The spec must be a JSON object")
    if not isinstance(value.get("nodes"), list) or not value["nodes"]:
        raise ValueError("nodes must be a nonempty list")
    if len(value["nodes"]) > 400:
        raise ValueError("More than 400 nodes: split the process into linked views first")
    spec = json.loads(json.dumps(value, ensure_ascii=False))
    if "title" in spec and (not isinstance(spec["title"], str) or len(spec["title"]) > 500):
        raise ValueError("title must be text of at most 500 characters")
    if not spec.get("lanes"):
        spec["lanes"] = [{"id": "process", "label": "流程"}]
    if not isinstance(spec["lanes"], list):
        raise ValueError("lanes must be a list")
    spec.setdefault("edges", [])
    if not isinstance(spec["edges"], list):
        raise ValueError("edges must be a list")
    ids = {"0", "1"}

    def claim(item, kind):
        if not isinstance(item, dict):
            raise ValueError(f"Each {kind} must be an object")
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier.strip() or identifier in ids:
            raise ValueError(f"Invalid, duplicate, or reserved {kind} id: {identifier!r}")
        if identifier.startswith("__") or len(identifier) > 150:
            raise ValueError("IDs must be at most 150 characters and must not start with __")
        ids.add(identifier)
        label = item.get("label", identifier)
        if not isinstance(label, str) or len(label) > 2000:
            raise ValueError(f"Invalid label for {identifier}")
        if any(ord(c) < 32 and c not in "\n\r\t" for c in label):
            raise ValueError(f"Unsupported XML control character in label: {identifier}")
        item["label"] = label

    for lane in spec["lanes"]:
        claim(lane, "lane")
    lane_ids = {lane["id"] for lane in spec["lanes"]}
    for node in spec["nodes"]:
        claim(node, "node")
        if "lane" not in node and len(lane_ids) == 1:
            node["lane"] = next(iter(lane_ids))
        if node.get("lane") not in lane_ids:
            raise ValueError(f"Unknown lane for node {node['id']}: {node.get('lane')!r}")
        node.setdefault("type", "task")
        if node["type"] not in KINDS:
            raise ValueError(f"Unsupported node type {node['type']!r}")
        for field in ["width", "height", "order"]:
            if field in node:
                number = node[field]
                if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
                    raise ValueError(f"{node['id']}.{field} must be finite numeric data")
                if field != "order" and not 40 <= number <= 3000:
                    raise ValueError(f"{node['id']}.{field} must be between 40 and 3000")
    node_ids = {node["id"] for node in spec["nodes"]}
    for index, edge in enumerate(spec["edges"], 1):
        if not isinstance(edge, dict):
            raise ValueError("Each edge must be an object")
        edge.setdefault("id", f"edge-{index}")
        claim(edge, "edge")
        # Edge labels default to empty, not the generated identifier.
        edge["label"] = value["edges"][index - 1].get("label", "") if "edges" in value else ""
        if edge.get("from") not in node_ids or edge.get("to") not in node_ids:
            raise ValueError(f"Edge {edge['id']} has a missing endpoint")
        if not isinstance(edge["label"], str):
            raise ValueError(f"Edge {edge['id']} label must be text")
    return spec


def text_units(text):
    return max((sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)
                for line in text.splitlines()), default=1)


def dimensions(node):
    units = text_units(node["label"])
    kind = node["type"]
    if kind == "gateway":
        width = max(210, min(390, 145 + units * 4))
        height = max(150, 100 + math.ceil(units * 7 / (width * 0.52)) * 25)
    elif kind == "event":
        width = max(100, min(230, 60 + units * 7))
        height = max(100, 64 + math.ceil(units * 7 / (width * 0.6)) * 22)
    else:
        width = max(270, min(400, units * 7 + 40))
        lines = sum(max(1, math.ceil(text_units(line) * 7 / (width - 36))) for line in node["label"].splitlines())
        height = max(96, 36 + lines * 23)
    return float(node.get("width", width)), float(node.get("height", height))


def build_layout(spec, runtime):
    lane_nodes = {lane["id"]: [] for lane in spec["lanes"]}
    for index, node in enumerate(spec["nodes"]):
        lane_nodes[node["lane"]].append((node.get("order", index), index, node))
    for key in lane_nodes:
        lane_nodes[key] = [item[2] for item in sorted(lane_nodes[key], key=lambda item: item[:2])]
    sized = {node["id"]: dimensions(node) for node in spec["nodes"]}
    quote = lambda text: json.dumps(text, ensure_ascii=False)
    lines = ["digraph G { rankdir=TB; newrank=true; splines=ortho; compound=true; nodesep=0.70; ranksep=1.20; node [shape=box fixedsize=true];"]
    anchors = []
    for lane_index, lane in enumerate(spec["lanes"]):
        nodes = lane_nodes[lane["id"]]
        ids = [node["id"] for node in nodes]
        anchor = ids[0] if ids else f"__empty_lane_{lane_index}"
        anchors.append(anchor)
        member_ids = ids or [anchor]
        lines.append(f"subgraph cluster_{lane_index} {{ rank=same; color=none; margin=0; " + "; ".join(quote(i) for i in member_ids) + "; }")
        for left, right in zip(ids, ids[1:]):
            lines.append(f"{quote(left)} -> {quote(right)} [style=invis,weight=100,constraint=false];")
        for identifier in member_ids:
            w, h = sized.get(identifier, (1, 1))
            lines.append(f"{quote(identifier)} [width={w / 72:.5f} height={h / 72:.5f}];")
    for upper, lower in zip(anchors, anchors[1:]):
        lines.append(f"{quote(upper)} -> {quote(lower)} [style=invis,weight=100,constraint=true];")
    for edge in spec["edges"]:
        lines.append(f"{quote(edge['from'])} -> {quote(edge['to'])} [constraint=false,weight=8];")
    lines.append("}")
    dot = "\n".join(lines) + "\n"
    env = os.environ.copy()
    env["DRAWIO_RUNTIME"] = str(runtime)
    result = subprocess.run([shutil.which("node") or "node", str(SCRIPT_DIR / "graphviz.mjs"), "-Tplain"],
                            input=dot, capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    if result.returncode:
        raise RuntimeError("Graphviz layout failed: " + result.stderr[-2000:])
    positions = {}
    for line in result.stdout.splitlines():
        values = shlex.split(line)
        if values and values[0] == "node":
            positions[values[1]] = (float(values[2]) * 72, float(values[3]) * 72)
    if any(node["id"] not in positions for node in spec["nodes"]):
        raise RuntimeError("Graphviz omitted a semantic node")
    minimum = min(positions[n["id"]][0] - sized[n["id"]][0] / 2 for n in spec["nodes"])
    relative_x = {n["id"]: positions[n["id"]][0] - sized[n["id"]][0] / 2 - minimum + 170 for n in spec["nodes"]}
    lane_width = max(relative_x[n["id"]] + sized[n["id"]][0] + 55 for n in spec["nodes"])
    lane_y = 24
    lanes = []
    node_rects = {}
    for index, lane in enumerate(spec["lanes"]):
        members = lane_nodes[lane["id"]]
        height = max((sized[n["id"]][1] for n in members), default=96) + 100
        container = {"id": f"__lane_{index}", "source_id": lane["id"], "label": lane["label"],
                     "x": 24, "y": lane_y, "width": lane_width, "height": height}
        lanes.append(container)
        for node in members:
            w, h = sized[node["id"]]
            node_rects[node["id"]] = {"parent": container["id"], "x": relative_x[node["id"]],
                                        "y": (height - h) / 2, "width": w, "height": h}
        lane_y += height + 26
    return dot, lanes, node_rects


def to_xml(spec, lanes, rects):
    file = ET.Element("mxfile", {"host": "app.diagrams.net", "agent": "Codex drawio-flowchart"})
    page = ET.SubElement(file, "diagram", {"id": "flow", "name": spec.get("title", "流程图")})
    model = ET.SubElement(page, "mxGraphModel", {"grid": "1", "gridSize": "10", "page": "0", "math": "0"})
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})
    for lane in lanes:
        cell = ET.SubElement(root, "mxCell", {"id": lane["id"], "value": lane["label"], "vertex": "1", "parent": "1",
            "style": "swimlane;horizontal=0;startSize=130;collapsible=0;whiteSpace=wrap;html=0;fillColor=#ffffff;swimlaneFillColor=#ffffff;strokeColor=#d8e1eb;strokeWidth=1;fontFamily=Microsoft YaHei;fontSize=14;fontColor=#334b60;"})
        ET.SubElement(cell, "mxGeometry", {**{k: str(lane[k]) for k in ["x", "y", "width", "height"]}, "as": "geometry"})
    shapes = {"task": "rounded=1;arcSize=8;", "gateway": "rhombus;", "event": "ellipse;", "subprocess": "shape=process;rounded=1;", "note": "shape=note;"}
    colors = {"gateway": ("#fff4d6", "#b78522"), "event": ("#edf7ee", "#4e8056"), "note": ("#fffde9", "#989363")}
    for node in spec["nodes"]:
        fill, stroke = colors.get(node["type"], ("#eaf3ff", "#356d9a"))
        style = shapes[node["type"]] + f"whiteSpace=wrap;html=0;align=center;verticalAlign=middle;fontFamily=Microsoft YaHei;fontSize=14;spacing=12;fillColor={fill};strokeColor={stroke};fontColor=#243b53;"
        rect = rects[node["id"]]
        cell = ET.SubElement(root, "mxCell", {"id": node["id"], "value": node["label"], "style": style, "vertex": "1", "parent": rect["parent"]})
        ET.SubElement(cell, "mxGeometry", {**{key: str(rect[key]) for key in ["x", "y", "width", "height"]}, "as": "geometry"})
    for edge in spec["edges"]:
        style = "edgeStyle=orthogonalEdgeStyle;rounded=0;html=0;endArrow=block;endFill=1;strokeColor=#53687c;strokeWidth=1.4;fontFamily=Microsoft YaHei;fontSize=12;fontColor=#243b53;labelBackgroundColor=#ffffff;"
        if edge.get("dashed"):
            style += "dashed=1;"
        cell = ET.SubElement(root, "mxCell", {"id": edge["id"], "value": edge["label"], "edge": "1", "parent": "1", "source": edge["from"], "target": edge["to"], "style": style})
        ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
    return ET.tostring(file, encoding="unicode", xml_declaration=False)


def doctor(runtime):
    requirements = [runtime / "node_modules/@hpcc-js/wasm/dist/index.js",
                    runtime / "node_modules/playwright-core/index.mjs", runtime / "renderer.har",
                    runtime / "renderer-info.json"]
    missing = [str(p) for p in requirements if not p.is_file()]
    if not shutil.which("node"):
        missing.append("node on PATH")
    chrome = Path(os.environ.get("DRAWIO_CHROME", "C:/Program Files/Google/Chrome/Application/chrome.exe"))
    if not chrome.is_file():
        missing.append(str(chrome))
    if not missing:
        info = read_json(runtime / "renderer-info.json")
        digest = hashlib.sha256((runtime / "renderer.har").read_bytes()).hexdigest()
        if digest != info.get("harSha256"):
            missing.append("renderer HAR integrity mismatch")
    return {"ready": not missing, "missing": missing, "runtime": str(runtime), "network_required": False,
            "renderer": read_json(runtime / "renderer-info.json").get("version") if (runtime / "renderer-info.json").is_file() else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, nargs="?")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--name", default="flow")
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument("--doctor", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    if args.doctor:
        result = doctor(args.runtime)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["ready"] else 1
    if not args.spec:
        parser.error("Provide a spec JSON file or --doctor")
    spec = validate_spec(read_json(args.spec))
    if args.validate_only:
        print(json.dumps({"valid": True, "lanes": len(spec["lanes"]), "nodes": len(spec["nodes"]), "edges": len(spec["edges"])}, ensure_ascii=False))
        return 0
    if not args.out_dir:
        parser.error("--out-dir is required for generation")
    if not args.name or any(c in args.name for c in '/\\:<>"|?*') or args.name in {".", ".."}:
        parser.error("--name must be a plain filename stem")
    readiness = doctor(args.runtime)
    if not readiness["ready"]:
        raise RuntimeError(json.dumps(readiness, ensure_ascii=False))
    out = args.out_dir.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Use a new or empty --out-dir; previous outputs are never overwritten")
    out.mkdir(parents=True, exist_ok=True)
    spec_path = out / (args.name + ".spec.json")
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    dot, lanes, rects = build_layout(spec, args.runtime)
    (out / (args.name + ".dot")).write_text(dot, encoding="utf-8")
    (out / (args.name + ".layout.drawio")).write_text(to_xml(spec, lanes, rects), encoding="utf-8")
    command = [shutil.which("node") or "node", str(SCRIPT_DIR / "render.mjs"),
               "--spec", str(spec_path), "--input", str(out / (args.name + ".layout.drawio")),
               "--out-dir", str(out), "--name", args.name, "--runtime", str(args.runtime)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=180)
    if result.returncode:
        (out / "failure.json").write_text(json.dumps({"stage": "render", "stderr": result.stderr, "stdout": result.stdout}, ensure_ascii=False, indent=2), encoding="utf-8")
        raise RuntimeError(result.stderr[-4000:])
    from audit import audit
    rendered = read_json(out / (args.name + ".render.json"))
    metrics = audit(spec, rendered)
    (out / (args.name + ".metrics.json")).write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {"skill": "drawio-flowchart", "pipeline": ["Graphviz fixed lanes", "official draw.io libavoid", "edge-label placement"],
                "renderer": readiness["renderer"], "network_requests": rendered.get("liveNetworkRequests", []),
                "metrics": metrics, "files": []}
    for p in sorted(out.iterdir()):
        if p.is_file():
            manifest["files"].append({"name": p.name, "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out_dir": str(out), "drawio": str(out / (args.name + ".drawio")), "svg": str(out / (args.name + ".svg")),
                      "png": str(out / (args.name + ".png")), "quality": metrics["quality"], "metrics": metrics}, ensure_ascii=False))
    return 0 if metrics["quality"] == "passed" else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1)

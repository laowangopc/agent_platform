"""Measure rendered states and compare every label, role, and directed edge."""

from __future__ import annotations

from collections import Counter
import math


def overlap(a, b):
    return (a["x"] < b["x"] + b["width"] - .5 and b["x"] < a["x"] + a["width"] - .5
            and a["y"] < b["y"] + b["height"] - .5 and b["y"] < a["y"] + a["height"] - .5)


def rect_hit(a, b, box):
    x0, x1 = box["x"] + 1.2, box["x"] + box["width"] - 1.2
    y0, y1 = box["y"] + 1.2, box["y"] + box["height"] - 1.2
    low, high = 0., 1.
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    for p, q in [(-dx, a["x"] - x0), (dx, x1 - a["x"]), (-dy, a["y"] - y0), (dy, y1 - a["y"])]:
        if abs(p) < 1e-10:
            if q < 0:
                return False
        elif p < 0:
            low = max(low, q / p)
        else:
            high = min(high, q / p)
        if low >= high - 1e-9:
            return False
    return True


def shape_hit(a, b, box, kind):
    if not rect_hit(a, b, box):
        return False
    if kind not in {"gateway", "event"}:
        return True
    length = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
    steps = max(2, math.ceil(length / .75))
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    rx, ry = max(1, box["width"] / 2 - 1.2), max(1, box["height"] / 2 - 1.2)
    for i in range(steps + 1):
        t = i / steps
        x, y = (a["x"] + (b["x"] - a["x"]) * t - cx) / rx, (a["y"] + (b["y"] - a["y"]) * t - cy) / ry
        inside = abs(x) + abs(y) < 1 if kind == "gateway" else x * x + y * y < 1
        if inside:
            return True
    return False


def orientation(a, b, c):
    value = (b["x"] - a["x"]) * (c["y"] - a["y"]) - (b["y"] - a["y"]) * (c["x"] - a["x"])
    return 1 if value > 1e-6 else -1 if value < -1e-6 else 0


def crosses(a, b, c, d):
    return orientation(a, b, c) * orientation(a, b, d) < 0 and orientation(c, d, a) * orientation(c, d, b) < 0


def audit(spec, rendered):
    source_nodes = {n["id"]: n for n in spec["nodes"]}
    nodes = [n for n in rendered["nodes"] if n.get("rect") and n.get("visible")]
    edges = [e for e in rendered["edges"] if e.get("visible")]
    containers = {c["id"]: c for c in rendered["containers"]}
    outside, node_overlaps, text_overflows, through, crossings, label_overlaps = [], [], [], [], [], []
    for index, node in enumerate(nodes):
        r, text = node["rect"], node.get("text")
        p = containers.get(node["parent"], {}).get("rect")
        if p is None or (r["x"] < p["x"] - 1 or r["y"] < p["y"] - 1 or r["x"] + r["width"] > p["x"] + p["width"] + 1 or r["y"] + r["height"] > p["y"] + p["height"] + 1):
            outside.append(node["id"])
        if text and (text["x"] < r["x"] - 3 or text["y"] < r["y"] - 3 or text["x"] + text["width"] > r["x"] + r["width"] + 3 or text["y"] + text["height"] > r["y"] + r["height"] + 3):
            text_overflows.append(node["id"])
        for other in nodes[index + 1:]:
            if overlap(r, other["rect"]):
                node_overlaps.append([node["id"], other["id"]])
    for edge in edges:
        points = edge.get("points", [])
        for node in nodes:
            if node["id"] in {edge["source"], edge["target"]}:
                continue
            if any(shape_hit(a, b, node["rect"], source_nodes[node["id"]].get("type", "task")) for a, b in zip(points, points[1:])):
                through.append([edge["id"], node["id"]])
    for index, edge in enumerate(edges):
        p = edge.get("points", [])
        for other in edges[index + 1:]:
            q = other.get("points", [])
            if any(crosses(a, b, c, d) for a, b in zip(p, p[1:]) for c, d in zip(q, q[1:])):
                crossings.append([edge["id"], other["id"]])
    labels = [(x["id"], x["text"]) for x in nodes + edges if x.get("text")]
    for index, (identifier, a) in enumerate(labels):
        for other, b in labels[index + 1:]:
            if overlap(a, b):
                label_overlaps.append([identifier, other])
    expected_edges = Counter((e["id"], e["from"], e["to"], e.get("label", "")) for e in spec["edges"])
    actual_edges = Counter((e["id"], e["source"], e["target"], e.get("label", "")) for e in edges)
    expected_labels = {node["id"]: node["label"] for node in spec["nodes"]}
    actual_labels = {node["id"]: node["label"] for node in nodes}
    roles_correct = all(containers.get(n["parent"], {}).get("sourceId") == source_nodes[n["id"]]["lane"] for n in nodes)
    lane_boxes = [c["rect"] for c in rendered["containers"]]
    separated = all(a["y"] + a["height"] <= b["y"] + 1 for a, b in zip(lane_boxes, lane_boxes[1:]))
    semantics = expected_edges == actual_edges and expected_labels == actual_labels and roles_correct
    disconnected = [e["id"] for e in edges if len(e.get("points", [])) < 2]
    passed = semantics and separated and not any([outside, node_overlaps, text_overflows, through, label_overlaps, disconnected, rendered.get("changedNodeIds", [])])
    return {"quality": "passed" if passed else "review_required", "nodes": len(nodes), "edges": len(edges),
            "semantics_equal": semantics, "role_membership_correct": roles_correct,
            "horizontal_lanes_separated": separated, "outside_parent_nodes": len(outside),
            "node_overlap_pairs": len(node_overlaps), "text_exceeds_shape_bbox": len(text_overflows),
            "edge_shape_hits": len(through), "text_overlap_pairs": len(label_overlaps),
            "edge_crossing_pairs": len(crossings), "disconnected_edges": disconnected,
            "renderer_version": rendered["rendererVersion"], "offline": rendered.get("offline", False),
            "examples": {"outside": outside[:8], "node_overlap": node_overlaps[:8], "text_overflow": text_overflows[:8],
                         "through_node": through[:8], "label_overlap": label_overlaps[:8]}}

"""Generate a portable TEST_ONLY workbench instance from a small project config."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="新目录；已有目录一律拒绝覆盖")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict) or not re.fullmatch(r"[a-z][a-z0-9-]{1,47}", str(config.get("id", ""))):
        raise SystemExit("id 必须为 2–48 位小写字母、数字或连字符，且以字母开头。")
    if not isinstance(config.get("name"), str) or not 1 <= len(config["name"]) <= 80:
        raise SystemExit("name 必须是 1–80 字的项目名称。")
    if config.get("example", "npl") not in {"npl", "contract"}:
        raise SystemExit("example 只支持 npl 或 contract 合成示例。")
    if any(key not in {"id", "name", "example", "operator", "department", "tagline", "labels", "stages"} for key in config):
        raise SystemExit("配置包含未知字段；支持字段见 examples/project-config.json。")
    for key in ("operator", "department", "tagline"):
        if key in config and (not isinstance(config[key], str) or len(config[key]) > 120):
            raise SystemExit(f"{key} 必须是最多 120 字的字符串。")
    if "stages" in config and (not isinstance(config["stages"], list) or not 1 <= len(config["stages"]) <= 12 or any(not isinstance(x, str) or not 1 <= len(x) <= 24 for x in config["stages"])):
        raise SystemExit("stages 必须包含 1–12 个非空阶段名称，每项最多 24 字。")
    if "labels" in config and (not isinstance(config["labels"], dict) or any(k not in {"workbench", "list", "detail", "verify", "report", "capture"} or not isinstance(v, str) or not 1 <= len(v) <= 20 for k, v in config["labels"].items())):
        raise SystemExit("labels 只支持六类模板名称，每项最多 20 字。")
    out = args.out.absolute()
    for ancestor in (out, *out.parents):
        if ancestor.exists() and (ancestor.is_symlink() or getattr(ancestor.lstat(), "st_file_attributes", 0) & 1024):
            raise SystemExit(f"目标包含链接或 reparse point，停止生成：{ancestor}")
    if out.exists():
        raise SystemExit(f"目标目录已存在，未覆盖：{out}")
    out.mkdir(parents=True)
    shutil.copytree(ROOT / "assets", out / "assets")
    shutil.copyfile(ROOT / "examples" / "fixtures.js", out / "fixtures.js")
    serialized = json.dumps(config, ensure_ascii=False).replace("</", "<\\/")
    script = "const project = " + serialized + ";\n"
    script += "const example = QingjianExamples.create(project.example || 'npl');\n"
    script += "example.config = {...example.config, ...project, labels:{...example.config.labels,...project.labels}};\n"
    script += "example.data.records.forEach(record => {record.stageIndex = Math.min(record.stageIndex, example.config.stages.length - 1);});\n"
    script += "window.workbench = Qingjian.mount(document.getElementById('app'), {...example, avatar:'assets/assistant.svg', adapter:QingjianExamples.createDemoAdapter(project.id)});\n"
    (out / "app.js").write_text(script, encoding="utf-8")
    html = '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>业务工作台</title><link rel="icon" href="data:,"><link rel="stylesheet" href="assets/fonts.css"><link rel="stylesheet" href="assets/tokens.css"><link rel="stylesheet" href="assets/qingjian.css"><style>body{margin:0}</style></head><body><div id="app"></div><script src="assets/qingjian.js"></script><script src="fixtures.js"></script><script src="app.js"></script></body></html>'''
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "README.md").write_text("# " + config["name"] + "\n\n直接打开 index.html。当前为 TEST_ONLY 合成示例；数据、来源、识别、AI 和办理回执均非真实业务。\n\napp.js 中可以修改业务配置。接入实际系统时，替换 data 和 adapter；设计规范与适配器合同见原模板 README.md / INTEGRATION.md。\n", encoding="utf-8")
    files = {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.rglob("*")) if p.is_file()}
    (out / "manifest.json").write_text(json.dumps({"template": "qingjian-workbench", "version": "1.0.0", "testOnly": True, "config": config, "sha256": files}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out / "index.html")


if __name__ == "__main__":
    main()

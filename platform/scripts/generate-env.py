#!/usr/bin/env python3
"""Generate a local Compose secret file without printing credential values."""
import argparse
import base64
import os
from pathlib import Path
import re
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ed25519_stdlib  # noqa: E402  standard-library Ed25519, shipped next to this script


def verify_key(seed_value):
    """The Ed25519 public key (Base64) matching the strategy signing seed."""
    return base64.b64encode(ed25519_stdlib.public_key(base64.b64decode(seed_value, validate=True))).decode("ascii")


parser = argparse.ArgumentParser()
parser.add_argument("--output", required=True)
parser.add_argument("--project", default="uap-mock")
parser.add_argument("--environment-id", default="banking-mock")
parser.add_argument("--data-mode", choices=("mock", "live"), default="mock")
parser.add_argument("--production", action="store_true", help="Generate HTTPS public URLs; certificates remain externally supplied")
parser.add_argument("--studio-hostname")
parser.add_argument("--identity-hostname")
parser.add_argument("--https-port", type=int, default=443)
parser.add_argument("--add-missing", action="store_true",
                    help="Append keys that later releases added to the template (new credentials are generated); existing values stay")
parser.add_argument("--rotate-strategy-key", action="store_true",
                    help="Replace the strategy signing seed in the existing credential file; the old public key stays trusted in UAP_STRATEGY_RETIRED_VERIFY_KEYS until removed")
args = parser.parse_args()
if args.add_missing and args.rotate_strategy_key:
    raise SystemExit("Run --add-missing and --rotate-strategy-key separately")
if args.rotate_strategy_key:
    target = Path(args.output).expanduser().absolute()
    if target.is_symlink() or not target.is_file():
        raise SystemExit("--rotate-strategy-key needs the existing credential file as --output")
    lines = target.read_text(encoding="utf-8").splitlines()
    values = dict((line.split("=", 1)[0].strip(), line.split("=", 1)[1].strip()) for line in lines if "=" in line and not line.lstrip().startswith("#"))
    if "UAP_STRATEGY_SIGNING_KEY" not in values or "UAP_STRATEGY_VERIFY_KEY" not in values:
        raise SystemExit("Run --add-missing first: the file has no strategy signing key pair to rotate")
    old_public = verify_key(values["UAP_STRATEGY_SIGNING_KEY"])  # what Core actually signed with, whatever the file claims
    retired = [item.strip() for item in values.get("UAP_STRATEGY_RETIRED_VERIFY_KEYS", "").split(",") if item.strip()]
    retired = [item for item in retired if item != old_public] + [old_public]
    if len(retired) > 8:
        raise SystemExit("At most 8 retired strategy keys: remove keys whose transition has ended from UAP_STRATEGY_RETIRED_VERIFY_KEYS first")
    seed = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    replacements = {"UAP_STRATEGY_SIGNING_KEY": seed, "UAP_STRATEGY_VERIFY_KEY": verify_key(seed), "UAP_STRATEGY_RETIRED_VERIFY_KEYS": ",".join(retired)}
    out = [key + "=" + replacements[key] if "=" in line and not line.lstrip().startswith("#") and (key := line.split("=", 1)[0].strip()) in replacements else line for line in lines]
    if "UAP_STRATEGY_RETIRED_VERIFY_KEYS" not in values:
        out.append("UAP_STRATEGY_RETIRED_VERIFY_KEYS=" + replacements["UAP_STRATEGY_RETIRED_VERIFY_KEYS"])
    temporary = target.with_name("." + target.name + ".rotate")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(out) + "\n")
    os.replace(temporary, target)
    print("Strategy signing key rotated; " + str(len(retired)) + " retired public key(s) stay trusted until removed. Restart core, worker and temporal-worker. No values printed.")
    raise SystemExit(0)
if args.add_missing:
    target = Path(args.output).expanduser().absolute()
    if target.is_symlink() or not target.is_file():
        raise SystemExit("--add-missing needs the existing credential file as --output")
    current = dict((line.split("=", 1)[0].strip(), line.split("=", 1)[1].strip()) for line in target.read_text(encoding="utf-8").splitlines() if "=" in line and not line.lstrip().startswith("#"))
    existing = set(current)
    template = Path(__file__).resolve().parents[1] / "deploy" / ".env.example"
    added = []
    for line in template.read_text(encoding="utf-8").splitlines():
        if "=" not in line or line.lstrip().startswith("#") or line.split("=", 1)[0].strip() in existing:
            continue
        key, value = line.split("=", 1)
        value = value.replace("GENERATE_A_UNIQUE_SECRET", secrets.token_hex(32)).replace("GENERATE_BASE64_32_BYTE_KEY", base64.b64encode(secrets.token_bytes(32)).decode("ascii")).replace("GENERATE_32_CHARACTER_SECRET", secrets.token_hex(16))
        if "DERIVE_STRATEGY_VERIFY_KEY" in value:  # the existing (or just added) signing seed decides the public key
            value = value.replace("DERIVE_STRATEGY_VERIFY_KEY", verify_key(current["UAP_STRATEGY_SIGNING_KEY"]))
        current[key.strip()] = value
        added.append(key.strip() + "=" + value)
    if added:
        with target.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write("\n# Added by generate-env.py --add-missing\n" + "\n".join(added) + "\n")
    print("Added keys: " + (", ".join(item.split("=", 1)[0] for item in added) or "none") + ". No values printed.")
    raise SystemExit(0)
if not args.project or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in args.project):
    raise SystemExit("Project must contain lowercase letters, numbers, underscore or hyphen")
if not re.fullmatch(r'[a-z][a-z0-9_-]{1,95}', args.environment_id) or not all(re.search(r'(?:^|[-_])'+args.data_mode+r'(?:$|[-_])', value) for value in (args.environment_id, args.project)):
    raise SystemExit("Project and environment ID must each contain the selected mock/live mode as a complete segment")
if args.production:
    names = [args.studio_hostname or "", args.identity_hostname or ""]
    if any(len(name) > 253 or not re.fullmatch(r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", name) for name in names):
        raise SystemExit("Production requires valid --studio-hostname and --identity-hostname")
    if names[0].lower() == names[1].lower() or not 1 <= args.https_port <= 65535:
        raise SystemExit("Use distinct hostnames and an HTTPS port between 1 and 65535")
elif args.studio_hostname or args.identity_hostname or args.https_port != 443:
    raise SystemExit("Hostname/HTTPS options require --production")
target = Path(args.output).expanduser().absolute()
if target.exists() or target.is_symlink():
    raise SystemExit("Refusing to overwrite an existing credential file")
target.parent.mkdir(parents=True, exist_ok=True)
template = Path(__file__).resolve().parents[1] / "deploy" / ".env.example"
content = template.read_text(encoding="utf-8")
replacements = {"COMPOSE_PROJECT_NAME":args.project, "UAP_ENVIRONMENT_ID":args.environment_id, "UAP_DATA_MODE":args.data_mode,
                "UAP_CONNECTION_ALLOWED_HOSTS":"banking-mock" if args.data_mode == "mock" else "",
                "UAP_MCP_ALLOW_PRIVATE":"true" if args.data_mode == "mock" else "false"}
content = "\n".join(key + "=" + replacements[key] if "=" in line and (key := line.split("=", 1)[0]) in replacements else line for line in content.splitlines()) + "\n"
if args.production:
    suffix = (":" + str(args.https_port)) if args.https_port != 443 else ""
    replacements = {"UAP_PUBLIC_STUDIO_URL": "https://" + args.studio_hostname + suffix, "UAP_PUBLIC_IDENTITY_URL": "https://" + args.identity_hostname + suffix, "UAP_STUDIO_HOSTNAME": args.studio_hostname, "UAP_IDENTITY_HOSTNAME": args.identity_hostname, "UAP_HTTPS_PORT": str(args.https_port)}
    content = "\n".join(key + "=" + replacements[key] if "=" in line and (key := line.split("=", 1)[0]) in replacements else line for line in content.splitlines()) + "\n"
while "GENERATE_A_UNIQUE_SECRET" in content:
    content = content.replace("GENERATE_A_UNIQUE_SECRET", secrets.token_hex(32), 1)
content = content.replace("GENERATE_BASE64_32_BYTE_KEY", base64.b64encode(secrets.token_bytes(32)).decode("ascii"))
content = content.replace("GENERATE_32_CHARACTER_SECRET", secrets.token_hex(16))
seed = next(line.split("=", 1)[1].strip() for line in content.splitlines() if line.startswith("UAP_STRATEGY_SIGNING_KEY="))
content = content.replace("DERIVE_STRATEGY_VERIFY_KEY", verify_key(seed))
fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
    stream.write(content)
print("Credential file created; restrict Windows ACLs before shared use. No values printed.")

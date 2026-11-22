"""Version-bound material images; independent of risk decisions and gold answers."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import uuid

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader

from .common import digest, dumps, now

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
MEDIA = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "application/pdf": ".pdf"}
def inspect_file(body, media_type):
    """Inspect the actual file; never trust extension, SVG, or a browser MIME hint."""
    if not isinstance(media_type, str) or media_type not in MEDIA or not body or len(body) > MAX_FILE_BYTES:
        raise ValueError("仅支持PNG、JPEG、WebP或PDF，每份文件不超过8MiB")
    if media_type == "application/pdf":
        try:
            if not body.startswith(b"%PDF-"): raise ValueError()
            pdf = PdfReader(BytesIO(body), strict=True)
            if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 80: raise ValueError()
            return {"pageCount": len(pdf.pages), "width": None, "height": None}
        except Exception as exc:
            raise ValueError("PDF无效、已加密或超过80页") from exc
    try:
        with Image.open(BytesIO(body)) as img:
            if Image.MIME.get(img.format) != media_type: raise ValueError("文件格式与类型不一致")
            if img.width * img.height > MAX_IMAGE_PIXELS or getattr(img, "n_frames", 1) != 1:
                raise ValueError("影像超过2400万像素或为动画文件")
            info = {"pageCount": 1, "width": img.width, "height": img.height}
            img.verify()
            return info
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("影像文件损坏或格式不支持") from exc


class MaterialArchive:
    def __init__(self, runtime):
        self.root = Path(runtime) / "material-archive"
        self.path = self.root / "index.sqlite3"
        self._schema_ready = False

    @contextmanager
    def db(self):
        self.root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        if not self._schema_ready:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS images(
                id TEXT PRIMARY KEY,application_id TEXT NOT NULL,input_digest TEXT NOT NULL,
                revision INTEGER NOT NULL,material_id TEXT NOT NULL,record_id TEXT NOT NULL,
                file_name TEXT NOT NULL,media_type TEXT NOT NULL,sha256 TEXT NOT NULL,
                byte_count INTEGER NOT NULL,metadata TEXT NOT NULL,source_type TEXT NOT NULL,
                provenance TEXT NOT NULL,created_at TEXT NOT NULL,
                UNIQUE(application_id,input_digest,material_id,record_id,sha256));
            CREATE TRIGGER IF NOT EXISTS immutable_image_update BEFORE UPDATE ON images
                BEGIN SELECT RAISE(ABORT,'immutable material image'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_image_delete BEFORE DELETE ON images
                BEGIN SELECT RAISE(ABORT,'immutable material image'); END;
            CREATE TABLE IF NOT EXISTS rendered_pages(
                document_key TEXT NOT NULL,page INTEGER NOT NULL,image_id TEXT NOT NULL REFERENCES images(id),
                PRIMARY KEY(document_key,page));
            CREATE TRIGGER IF NOT EXISTS immutable_rendered_page_update BEFORE UPDATE ON rendered_pages
                BEGIN SELECT RAISE(ABORT,'immutable document page'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_rendered_page_delete BEFORE DELETE ON rendered_pages
                BEGIN SELECT RAISE(ABORT,'immutable document page'); END;
            """)
            self._schema_ready = True
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def rows(self, application_id):
        if not self.path.exists(): return []
        with self.db() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM images WHERE application_id=? ORDER BY created_at,id", (application_id,))]

    def public(self, row, current_digest):
        info = json.loads(row["metadata"])
        return {**{k: row[k] for k in ("id", "material_id", "record_id", "file_name", "media_type", "sha256", "byte_count", "revision", "source_type", "created_at")},
                **info, "currentVersion": row["input_digest"] == current_digest,
                "provenance": json.loads(row["provenance"]),
                "contentUrl": f"/api/applications/{row['application_id']}/material-images/{row['id']}/content"}

    def catalog(self, case):
        current = digest(case["data"])
        rows = self.rows(case["id"])
        items = []
        for material in case["data"]["materials"]:
            images = [self.public(row, current) for row in rows if row["material_id"] == material["id"]]
            present = [row for row in images if row["currentVersion"]]
            state = "AVAILABLE" if present else "NOT_APPLICABLE" if material.get("documentStatus") == "NOT_APPLICABLE" or material.get("structuredStatus") == "NOT_APPLICABLE" else "MISSING" if material.get("documentStatus") == "MISSING" else "PENDING"
            items.append({"materialId": material["id"], "kind": material["kind"], "name": material.get("name", material["kind"]),
                          "catalogEntryStatus": material.get("catalogEntryStatus", "SOURCE_DECLARED"),
                          "group": material["kind"],
                          "imageState": state, "files": present,
                          "historyFiles": [row for row in images if not row["currentVersion"]]})
        return {"applicationId": case["id"], "revision": case["revision"], "inputDigest": current, "items": items,
                "fileCount": sum(len(item["files"]) for item in items),
                "note": "材料影像与原件接收状态分别记录；合成图像不自动登记为客户已提供原件。"}

    def register(self, case, material_id, body, media_type, file_name, expected_digest, record_id="", source_type="UPLOADED_ORIGINAL", provenance=None):
        current = digest(case["data"])
        if expected_digest != current: raise ValueError("业务版本已变化，请刷新后关联影像")
        if not any(m["id"] == material_id for m in case["data"]["materials"]): raise ValueError("材料不属于本次业务")
        if source_type not in ("UPLOADED_ORIGINAL", "SYNTHETIC_GENERATED"): raise ValueError("影像来源无效")
        if source_type == "SYNTHETIC_GENERATED" and not (provenance or {}).get("generator"):
            raise ValueError("合成影像须记录生成工具及来源")
        if not isinstance(file_name,str) or not file_name or len(file_name) > 160 or any(x in file_name for x in ("/", "\\", "\r", "\n", "\x00")):
            raise ValueError("影像文件名无效")
        if len(record_id) > 200: raise ValueError("关联记录编号过长")
        info = inspect_file(body, media_type)
        file_digest = sha256(body).hexdigest()
        ident = str(uuid.uuid4())
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT * FROM images WHERE application_id=? AND input_digest=? AND material_id=? AND record_id=? AND sha256=?",
                               (case["id"], current, material_id, record_id, file_digest)).fetchone()
            if old: return self.public(dict(old), current), False
            blob = self.root / "blobs" / (file_digest + MEDIA[media_type])
            blob.parent.mkdir(parents=True, exist_ok=True)
            if blob.exists():
                if sha256(blob.read_bytes()).hexdigest() != file_digest: raise ValueError("已存影像摘要不一致")
            else:
                with blob.open("xb") as output: output.write(body)
            conn.execute("INSERT INTO images VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (ident, case["id"], current,
                         case["revision"], material_id, record_id, file_name, media_type, file_digest, len(body),
                         dumps(info), source_type, dumps(provenance or {}), now()))
            if source_type == "SYNTHETIC_GENERATED" and (provenance or {}).get("documentKey"):
                conn.execute("INSERT OR IGNORE INTO rendered_pages VALUES(?,?,?)",
                             (provenance["documentKey"], provenance["page"], ident))
            row = dict(conn.execute("SELECT * FROM images WHERE id=?", (ident,)).fetchone())
        return self.public(row, current), True

    def reference_document(self, case, material_id, record_id, document_key):
        """Bind complete, verified immutable pages to a new input; copy no files.

        Only the renderer's content identity can request reuse. Equal customer
        names, record numbers or directory names alone never establish identity.
        """
        if not self.path.exists():
            return None
        current = digest(case["data"])
        if not any(m["id"] == material_id for m in case["data"].get("materials", [])):
            raise ValueError("材料不属于本次业务")
        with self.db() as conn:
            rows = [dict(row) for row in conn.execute(
                "SELECT i.*,p.page FROM rendered_pages p JOIN images i ON i.id=p.image_id WHERE p.document_key=? ORDER BY p.page",
                (document_key,))]
        if not rows:
            return None
        total = json.loads(rows[0]["provenance"]).get("pageCount")
        if len(rows) != total or [row["page"] for row in rows] != list(range(1, total + 1)):
            return None
        for row in rows:
            provenance = json.loads(row["provenance"])
            if provenance.get("documentKey") != document_key or provenance.get("pageCount") != total:
                raise ValueError("引用材料的分页摘要不一致")
            # Reuse goes through the same byte/hash and path validation as reads.
            if not self.file(row["application_id"], row["id"]):
                raise ValueError("引用材料原文件不存在")
        result = []
        with self.db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for row in rows:
                old = conn.execute("SELECT * FROM images WHERE application_id=? AND input_digest=? AND material_id=? AND record_id=? AND sha256=?",
                    (case["id"], current, material_id, record_id, row["sha256"])).fetchone()
                if old:
                    result.append(self.public(dict(old), current))
                    continue
                ident = str(uuid.uuid4())
                provenance = {**json.loads(row["provenance"]), "referenceOf": row["id"], "referenceMode": "SAME_CONTENT_SHARED_BLOB"}
                conn.execute("INSERT INTO images VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (ident, case["id"], current,
                    case["revision"], material_id, record_id, row["file_name"], row["media_type"], row["sha256"],
                    row["byte_count"], row["metadata"], row["source_type"], dumps(provenance), now()))
                result.append(self.public(dict(conn.execute("SELECT * FROM images WHERE id=?", (ident,)).fetchone()), current))
        return result

    def file(self, application_id, ident):
        row = next((r for r in self.rows(application_id) if r["id"] == ident), None)
        if not row: return None
        path = self.root / "blobs" / (row["sha256"] + MEDIA[row["media_type"]])
        if not path.is_file() or getattr(path.stat(), "st_file_attributes", 0) & 0x400 or path.is_symlink() or sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("影像原件缺失或摘要校验失败")
        return row, path

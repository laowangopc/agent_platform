import hashlib
import json
from datetime import datetime, timezone


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(dumps(value).encode("utf-8")).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


DISPOSITIONS = {"PASS": "通过", "SUPPLEMENT": "退回补件", "REJECT": "拒绝", "MANUAL": "转人工复核"}
CATEGORIES = {
    "SOURCE": "来源歧义", "INPUT": "输入缺漏", "MAPPING": "数据映射",
    "TBOX": "疑似概念／关系缺口", "RBOX": "疑似规则／处置问题",
    "SKILL": "报告遗漏／冲突", "CALL": "平台调用故障",
}

"""Archive only the reviewed session-fix files and evidence; no runtime credentials."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil

RUNTIME = Path(__file__).resolve().parents[2]
SOURCE = RUNTIME / 'src'
PROJECT = Path('Z:/Documents/屹通/通用本体与Agent平台')
OUTPUT = PROJECT / '20261028-登录修复-r1'
INTERNAL = PROJECT / '_internal/20261027-登录故障修复-r1'
EVIDENCE = RUNTIME / 'evidence/auth-session-core-recovery-20261027'
FILES = [
    'core/src/main/java/io/uap/core/PlatformService.java',
    'core/src/main/java/io/uap/core/BusinessApplicationService.java',
    'core/src/main/java/io/uap/core/SecurityConfiguration.java',
    'core/src/main/java/io/uap/core/Errors.java',
    'core/src/main/resources/db/migration/V20__snapshot_lookup_indexes.sql',
    'core/src/main/resources/schema.sql',
    'core/src/test/java/io/uap/core/CoreIntegrationTest.java',
    'core/src/test/java/io/uap/core/OidcServiceAvailabilityTest.java',
    'studio/src/auth.ts', 'studio/src/api.ts', 'studio/src/App.tsx',
    'studio/src/style.css', 'studio/package.json', 'studio/package-lock.json',
    'studio/scripts/auth_session.test.cjs',
    'studio/scripts/auth_session_browser_acceptance.py',
    'local/dev.py', 'local/archive_auth_session_fix.py',
    'docs/IDENTITY-ARCHITECTURE.md', 'docs/操作手册-业务人员与平台管理员.md',
]


def checked(path: Path, root: Path):
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Resolved path is outside its expected root')
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and os.path.isjunction(part)):
            raise ValueError('Unexpected junction or symlink: ' + str(part))
        if part == root:
            break
    return path


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def main():
    checked(PROJECT, Path('Z:/'))
    if OUTPUT.exists() or (INTERNAL / 'fix-evidence').exists():
        raise ValueError('Archive revision exists; preserve it and use a new revision')
    before = shutil.disk_usage(RUNTIME).free
    OUTPUT.mkdir()
    entries = []

    def copy(src, dst, root):
        checked(src, SOURCE if src.is_relative_to(SOURCE) else RUNTIME)
        checked(dst, root)
        if dst.exists():
            raise ValueError('Refusing to overwrite ' + str(dst))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        sha = digest(src)
        if digest(dst) != sha:
            raise ValueError('Archive readback mismatch')
        entries.append({'archive': str(dst.relative_to(PROJECT)), 'bytes': dst.stat().st_size, 'sha256': sha})

    for name in FILES:
        src = SOURCE / name
        src.read_text(encoding='utf-8', errors='strict')
        copy(src, OUTPUT / 'source-patch' / name, OUTPUT)
    copy(SOURCE / 'core/target/core-1.0.0.jar', OUTPUT / 'artifacts/core-1.0.0.jar', OUTPUT)
    for src in (SOURCE / 'studio/dist').rglob('*'):
        if src.is_file():
            copy(src, OUTPUT / 'artifacts/studio-dist' / src.relative_to(SOURCE / 'studio/dist'), OUTPUT)
    for src in EVIDENCE.rglob('*'):
        if src.is_file():
            copy(src, INTERNAL / 'fix-evidence/core-recovery' / src.relative_to(EVIDENCE), INTERNAL)
    for folder in sorted((RUNTIME / 'evidence').glob('auth-session-fix-20261027-r*')):
        for src in folder.rglob('*'):
            if src.is_file():
                copy(src, INTERNAL / 'fix-evidence' / folder.name / src.relative_to(folder), INTERNAL)

    browser = json.loads((RUNTIME / 'evidence/auth-session-fix-20261027-r9/results.json').read_text(encoding='utf-8'))
    runtime = json.loads((EVIDENCE / 'runtime-check.json').read_text(encoding='utf-8'))
    if browser['status'] != 'PASS' or digest(OUTPUT / 'artifacts/core-1.0.0.jar') != runtime['core']['buildDigest']:
        raise ValueError('Evidence does not match running artifact')
    readme = '''# 登录与退出修复补丁

已修复本机预览反复显示“登录失效”的问题。后台历史快照读取耗尽 Java 堆并关闭数据库，是本次直接故障；页面缺少续期与身份中心退出路径也是已修复问题。

使用方法：刷新 http://127.0.0.1:5173/ ，点击“退出并清除身份会话”，如身份中心要求确认则确认，再点击“账户登录 / 企业 SSO”。建设工作台侧栏和业务工作台也可以退出。

补丁包含本轮修改源码与已验证 Core/Studio 产物，需基于现有工程和运行配置使用，并非独立完整安装包。Core 默认最大堆 2048m，可通过 UAP_CORE_HEAP 配置。V20 为新增快照索引迁移，保留历史数据。身份目录不可用返回服务错误，不再误报登录过期。

验证：Core 全部 170 项测试通过；前端 16 项会话测试、类型编译与构建通过；真实 Chrome/Keycloak 登录、实际刷新令牌交换、忙碌时退出、身份中心退出确认及再次登录等 11 项通过。401/403 只读响应为可控故障注入，未以自然过期等待替代验证；没有执行银行写入、模型评测、容量或生产发行验收。

原始失败记录、故障日志和验证摘要独立保存在项目 _internal/20261027-登录故障修复-r1 中。数据库冷备份已在重启前保存并校验 SHA256；未删除业务数据、依赖或历史失败证据。活动源码和运行环境仍在 D 盘，修复源码已用严格 UTF-8 回读。
'''
    (OUTPUT / 'readme.md').write_text(readme, encoding='utf-8')
    (OUTPUT / 'readme.md').read_text(encoding='utf-8', errors='strict')
    summary = {
        'classification': 'LOCAL_SESSION_AND_DATABASE_FAILURE_FIX',
        'archivedAt': datetime.now(timezone.utc).isoformat(),
        'coreTests': {'pass': 170, 'fail': 0, 'skip': 0},
        'studioSessionTests': {'pass': 16, 'fail': 0, 'skip': 0},
        'realOidcBrowserChecks': browser['counts'], 'runtime': runtime,
        'failedAttemptsRetained': 'All r1-r8 reports retained; failures are not counted as passing',
        'sourceUtf8Readback': True,
        'artifactsAndEvidenceSha256Readback': True,
        'dFreeBeforeArchiveBytes': before, 'dFreeAfterArchiveBytes': shutil.disk_usage(RUNTIME).free,
        'storage': 'One reviewed source patch and tested artifacts archived on Z; no D artifact copies created by archival. D remains below 5GB. Keep active sources, database, dependencies, current/rollback jars and regression evidence; no automatic deletion.',
        'files': entries,
    }
    result = INTERNAL / 'fix-evidence/manifest.json'
    result.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    json.loads(result.read_text(encoding='utf-8', errors='strict'))
    print(json.dumps({'status': 'ARCHIVED_AND_READBACK_VERIFIED', 'files': len(entries), 'delivery': str(OUTPUT), 'evidence': str(result), 'dFreeBytes': summary['dFreeAfterArchiveBytes']}, ensure_ascii=False))


if __name__ == '__main__':
    main()

"""Archive the Chinese-display patch and reviewed evidence without runtime secrets."""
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
DELIVERY = PROJECT / '20261028-界面中文化-r2'
INTERNAL = PROJECT / '_internal/20261028-界面中文化-r2'
FINAL_BROWSER = RUNTIME / 'evidence/ui-chinese-20261028-browser-r9'
BUILD_LOG = RUNTIME / 'evidence/ui-chinese-20261028-r1/studio-build-final-r2.log'
FILES = [
    'studio/src/display.ts', 'studio/src/RecordView.tsx',
    'studio/src/BusinessApplication.tsx', 'studio/src/BusinessPortal.tsx',
    'studio/src/PackageAssemblies.tsx', 'studio/src/Connections.tsx',
    'studio/src/AssetLifecycle.tsx', 'studio/src/DomainAssets.tsx',
    'studio/src/InstallationFields.tsx', 'studio/src/FlowBuilder.tsx',
    'studio/src/PackageWorkbench.tsx', 'studio/src/SopBuilder.tsx',
    'studio/src/HarnessSessions.tsx', 'studio/src/Operations.tsx',
    'studio/src/Tasks.tsx', 'studio/src/System.tsx',
    'studio/scripts/display_labels.test.cjs',
    'studio/scripts/chinese_display_browser_acceptance.py',
    'studio/package.json', 'studio/package-lock.json',
    'docs/操作手册-业务人员与平台管理员.md', 'local/archive_ui_chinese.py',
]


def checked(path: Path, root: Path):
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Resolved path is outside its expected root: ' + str(path))
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and os.path.isjunction(part)):
            raise ValueError('Unexpected junction or symlink: ' + str(part))
        if part == root:
            break
    return path


def digest(path: Path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def main():
    checked(PROJECT, Path('Z:/'))
    checked(SOURCE, Path('D:/CodexRuntime'))
    if not PROJECT.is_dir() or DELIVERY.exists() or INTERNAL.exists():
        raise ValueError('Project unavailable or archive revision already exists; preserve it')
    browser = json.loads((FINAL_BROWSER / 'results.json').read_text(encoding='utf-8'))
    build = BUILD_LOG.read_text(encoding='utf-8', errors='strict')
    coverage = json.loads((RUNTIME / 'evidence/ui-chinese-20261028-r1/label-coverage.json').read_text(encoding='utf-8'))
    if browser['status'] != 'PASS' or browser['counts'] != {'PASS': 29, 'FAIL': 0}:
        raise ValueError('Final browser verification has not passed')
    if 'pass 20' not in build or 'fail 0' not in build or 'built in' not in build:
        raise ValueError('Frontend test/build evidence missing')
    if coverage['status'] != 'PASS':
        raise ValueError('Published application label coverage failed')
    started = datetime.fromisoformat(browser['startedAt']).timestamp()
    # The archiver and manual are delivery-only; runtime source must predate the final browser run.
    for name in FILES:
        file = checked(SOURCE / name, SOURCE)
        file.read_text(encoding='utf-8', errors='strict')
        if name.startswith('studio/src/') and file.stat().st_mtime > started:
            raise ValueError('Runtime source changed after final browser started: ' + name)
    free_before = shutil.disk_usage(RUNTIME).free
    DELIVERY.mkdir()
    INTERNAL.mkdir()
    entries = []

    def copy(src: Path, dst: Path, root: Path):
        checked(src, SOURCE if src.is_relative_to(SOURCE) else RUNTIME)
        checked(dst, root)
        if dst.exists():
            raise ValueError('Refusing to overwrite existing archive file: ' + str(dst))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        sha = digest(src)
        if digest(dst) != sha:
            raise ValueError('SHA256 readback mismatch: ' + str(dst))
        if dst.suffix in {'.ts', '.tsx', '.js', '.cjs', '.css', '.html', '.json', '.md', '.py', '.log'}:
            dst.read_text(encoding='utf-8', errors='strict')
        entries.append({'archive': dst.relative_to(PROJECT).as_posix(),
                        'bytes': dst.stat().st_size, 'sha256': sha})

    for name in FILES:
        copy(SOURCE / name, DELIVERY / 'source-patch' / name, DELIVERY)
    dist = SOURCE / 'studio/dist'
    for src in sorted(dist.rglob('*')):
        if src.is_file():
            copy(src, DELIVERY / 'artifacts/studio-dist' / src.relative_to(dist), DELIVERY)
    for src in sorted((FINAL_BROWSER / 'output/playwright').glob('*.png')):
        copy(src, DELIVERY / 'screenshots' / src.name, DELIVERY)
    evidence_dirs = sorted((RUNTIME / 'evidence').glob('ui-chinese-20261028*'))
    retained_evidence_bytes = 0
    for folder in evidence_dirs:
        if not folder.is_dir():
            continue
        for src in sorted(folder.rglob('*')):
            if src.is_file():
                retained_evidence_bytes += src.stat().st_size
                copy(src, INTERNAL / 'evidence' / folder.name / src.relative_to(folder), INTERNAL)

    readme = '''# 界面中文化更新

本轮补齐业务工作台和建设工作台的常见字段、状态、错误提示、安装参数、技能与流程名称、运行记录和结果展示。当前八个应用的 307 处字段出现位置（140 个不同字段键）均有中文显示名称。

打开并刷新 http://127.0.0.1:5173/ 即可使用。受控客户资料变更弹窗通过“前往变更与工单”进入已有申请与复核流程，系统生成审批及模板依据，无需业务人员填写技术摘要。对象编号、摘要、地址、BIAN/FIBO 等标准标识、引擎版本和原始业务内容保留原值；建设端可展开原始记录。新接入的自定义字段需要在领域定义中登记中文显示名称。

验证结果：前端 20 项测试、类型编译及生产构建通过；实际身份服务签发的业务与建设账号完成 29 项只读浏览器检查，覆盖八个应用、受控变更引导与页面跳转、建设导航及已加载的运行数据。本轮是界面及关联会话回归，没有重新执行后台全量、模型或银行生产验收。构建保留已有的大分块提示。

本目录包含本轮源码补丁、对应前端构建、最终页面截图与更新后的操作手册，基于现有工程使用，并非独立完整安装包。业务数据、已发布定义、历史摘要、授权规则及接口请求值保持原协议。内部测试、历史失败、截图质量说明及 SHA256 清单单独归档。
'''
    readme_path = DELIVERY / 'readme.md'
    readme_path.write_text(readme, encoding='utf-8')
    readme_path.read_text(encoding='utf-8', errors='strict')
    entries.append({'archive': readme_path.relative_to(PROJECT).as_posix(),
                    'bytes': readme_path.stat().st_size, 'sha256': digest(readme_path)})
    manifest = {
        'classification': 'CHINESE_DISPLAY_AND_GOVERNED_CHANGE_ENTRY_PATCH',
        'archivedAt': datetime.now(timezone.utc).isoformat(),
        'delivery': str(DELIVERY), 'sourceRuntime': str(SOURCE),
        'studioTests': {'pass': 20, 'fail': 0, 'skip': 0},
        'typescriptAndProductionBuild': 'PASS', 'browserChecks': browser['counts'],
        'labelCoverage': coverage, 'finalBrowserEvidence': FINAL_BROWSER.name,
        'finalBuildLog': BUILD_LOG.name,
        'verifiedToolchain': {'node': '26.11.1', 'npm': '12.2.0', 'python': '3.12.13',
                              'vite': '7.1.12', 'typescript': '5.9.3', 'antd': '5.27.6'},
        'scope': 'Chinese display, existing governed change workflow entry, and frontend session regression. No business writes, backend full regression, model evaluation, capacity or production qualification.',
        'earlierAttempts': {
            'r1-r5': 'Automation setup, selectors and empty-schema assumptions corrected; original failures retained.',
            'r6': 'Assertions passed but modal screenshot missed content and runtime screenshot was captured before loading; screenshots excluded from final delivery evidence.',
            'r7': 'Loaded runtime field-label failure found and fixed; report retained.',
            'r8': 'Passed before final semantic capability labels were added; retained as intermediate evidence.',
            'r9': 'Final candidate; 29 checks passed with stable element screenshots and actual loaded runtime data.',
        },
        'sourceUtf8Readback': True, 'archiveSha256Readback': True,
        'storage': {
            'dFreeBeforeArchiveBytes': free_before,
            'dFreeAfterArchiveBytes': shutil.disk_usage(RUNTIME).free,
            'retainedIterationEvidenceBytes': retained_evidence_bytes,
            'currentPatchSourceBytes': sum((SOURCE / name).stat().st_size for name in FILES),
            'generatedStudioDistBytes': sum(path.stat().st_size for path in dist.rglob('*') if path.is_file()),
            'overallDIncrement': 'No exact start-of-turn byte baseline was preserved; no precise whole-drive growth is claimed.',
            'disposition': 'D remains below 5 GiB. Existing dependencies reused. Active runtime and evidence retained. No database, dependency, Docker volume or historical evidence deleted. No archive copies created on D.',
        },
        'files': entries,
    }
    manifest_path = INTERNAL / 'manifest.json'
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    reread = json.loads(manifest_path.read_text(encoding='utf-8', errors='strict'))
    for entry in reread['files']:
        if digest(PROJECT / entry['archive']) != entry['sha256']:
            raise ValueError('Final archive recheck failed')
    print(json.dumps({'status': 'ARCHIVED_AND_READBACK_VERIFIED',
                      'files': len(entries), 'delivery': str(DELIVERY),
                      'manifest': str(manifest_path), 'storage': manifest['storage']}, ensure_ascii=False))


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Draft a DISTRIBUTION_RIGHTS_REVIEW for legal review; it never decides anything itself.

  rights-review-template.py --bundle OFFLINE_BUNDLE --central CENTRAL_SUMMARY_JSON [--inventory INVENTORY_DIR] --output NEW_DIR

The draft lists the exact source digest (from the platform central verification) and every image ID in the bundle,
one decision per asset. Every decision is `pending`, the reviewer is empty and `pending` lists every asset, so the
platform release gate (release-gate.py --profile platform --rights) stays BLOCKED until a person fills it in:

  * reviewer          name or role of the person who decided
  * per asset         decision allowed|denied, use, evidenceFiles [{path, sha256}] relative to the review file
  * pending           [] once every asset is decided

Copyleft and dual-licensed components from the license inventory, and the known image licenses, are listed under
`reviewNotes` to direct attention. They are declarations collected by tools, not legal conclusions.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_common import new_output, save, utc  # noqa: E402

# Upstream license declarations of the infrastructure images, to be confirmed by legal.
IMAGE_NOTES = {
    'uap/objectstore': 'MinIO server and mc client, GNU AGPL v3.0; corresponding source: Dockerfile.objectstore --target source',
    'pgvector/pgvector': 'PostgreSQL (PostgreSQL License) with pgvector (PostgreSQL License) on Debian; OS packages carry their own licenses',
    'quay.io/keycloak/keycloak': 'Keycloak, Apache-2.0; base image packages carry their own licenses',
    'temporalio/auto-setup': 'Temporal server, MIT',
    'temporalio/ui': 'Temporal UI, MIT',
    'openpolicyagent/opa': 'Open Policy Agent, Apache-2.0',
    'alpine': 'Alpine Linux base (BusyBox GPL-2.0 and others)',
    # --observability overlay (ADR 0007); only in bundles exported with --observability
    'otel/opentelemetry-collector-contrib': 'OpenTelemetry Collector (contrib distribution), Apache-2.0',
    'jaegertracing/jaeger': 'Jaeger v2, Apache-2.0',
    'prom/prometheus': 'Prometheus, Apache-2.0; BusyBox base (GPL-2.0)',
    'prom/alertmanager': 'Alertmanager, Apache-2.0; BusyBox base (GPL-2.0)',
    'grafana/grafana': 'Grafana, GNU AGPL v3.0 (needs a legal conclusion like MinIO); base image packages carry their own licenses',
    'uap/semantic': 'Platform code plus Jena (Apache-2.0), OWLAPI/HermiT/owlexplanation (LGPL), KIE (Apache-2.0); see the inventory',
}


def copyleft_components(inventory: Path | None):
    if not inventory:
        return []
    data = json.loads((inventory / 'license-inventory.json').read_text(encoding='utf-8'))
    found = []
    for module, section in (data.get('maven') or {}).items():
        for component in (section or {}).get('components', []):
            if component.get('copyleftReviewRequired'):
                licenses = [entry.get('name') for entry in component.get('licenses', []) if isinstance(entry, dict)]
                found.append({'ecosystem': 'maven', 'module': module, 'name': component.get('name') or component.get('artifactId'),
                              'version': component.get('version'), 'declaredLicenses': licenses})
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--bundle', required=True)
    parser.add_argument('--central', required=True, help='summary.json of local/central_verify.py --profile platform')
    parser.add_argument('--inventory')
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    manifest = json.loads((Path(args.bundle) / 'manifest.json').read_text(encoding='utf-8'))
    central = json.loads(Path(args.central).read_text(encoding='utf-8'))
    source = central.get('sourceAfter', {}).get('sha256')
    if not source or central.get('profile') != 'platform':
        raise SystemExit('ERROR: use the summary of local/central_verify.py --profile platform (it carries the source digest)')
    images = sorted(manifest['images'], key=lambda record: record['id'])
    decisions = [{'kind': 'source', 'asset': 'platform source tree', 'sha256': source, 'version': central.get('sourceAfter', {}).get('git', {}).get('head') or '',
                  'decision': 'pending', 'use': '', 'evidenceFiles': []}]
    for record in images:
        repository = record['reference'].rsplit(':', 1)[0]
        decisions.append({'kind': 'image', 'asset': record['reference'], 'sha256': record['id'].removeprefix('sha256:'), 'version': record['reference'].rsplit(':', 1)[-1],
                          'decision': 'pending', 'use': '', 'evidenceFiles': [], 'note': IMAGE_NOTES.get(repository, '')})
    output = new_output(args.output)
    review = {'kind': 'DISTRIBUTION_RIGHTS_REVIEW', 'status': 'DRAFT_PENDING_LEGAL_REVIEW', 'createdAt': utc(), 'reviewer': '',
              'sourceDigest': source, 'imageIds': [record['id'] for record in images], 'pending': [d['asset'] for d in decisions],
              'assetDecisions': decisions,
              'reviewNotes': {'copyleftOrDualLicensedComponents': copyleft_components(Path(args.inventory) if args.inventory else None),
                              'questions': ['AGPL v3.0 section 13 (network use) for MinIO as shipped and as operated by the customer',
                                            'How corresponding source is provided (bundle, on request, download) for AGPL and LGPL components',
                                            'LGPL replacement/relinking obligations for HermiT, OWLAPI, owlexplanation and trove4j in the Semantic image',
                                            'Notices to ship with the bundle; operating system package licenses inside the base images'],
                              'disclaimer': 'Collected declarations only; no legal conclusion is drawn by this tool.'}}
    save(output / 'distribution-rights-review.json', review)
    print(json.dumps({'review': str(output / 'distribution-rights-review.json'), 'assets': len(decisions), 'status': review['status']}))
    return 0


if __name__ == '__main__':
    sys.exit(main())

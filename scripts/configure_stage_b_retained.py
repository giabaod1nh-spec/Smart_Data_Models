"""Create private routing config for the approved retained isolated example.

No service is started and no credentials or checkpoint bytes are changed.
"""
import argparse
import hashlib
import json
from pathlib import Path

from de.gold_runtime.business_reader import GoldReader
from de.gold_serving.registry import Registry,APPROVED_PRESSURE,APPROVED_PROFILE
from de.silver.incremental_contract import canonical_hash
from de.silver.archive_resolver import manifest_identity

ROOT=Path(__file__).resolve().parents[1]
RUN_KEY='ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb'
MANIFEST='2ae5089b08359d9756acbdef48a27d360930112d2a92911e1575ed8a566c6690'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve()
    if not output.is_relative_to((ROOT/'.pytest_cache').resolve()) or output.exists():
        raise ValueError('Choose a new private registry JSON under .pytest_cache')
    retained=ROOT/'.pytest_cache/stage-a-e2e-e2-8d902990-isolated'
    checkpoint=Path((retained/'gold-checkpoint.txt').read_text().strip())
    reader=GoldReader(checkpoint,None)
    runs=reader.runs()['runs']
    run=next(r for r in runs if r['run_key']==RUN_KEY)
    identity={k:run[k] for k in ('source_namespace','simulation_run_id','run_generation','topology_digest','manifest_identity')}
    if canonical_hash(identity)!=RUN_KEY or identity['manifest_identity']!=MANIFEST:
        raise ValueError('Retained run differs from approved source identity')
    config=json.loads((retained/'physical-config.json').read_text())
    manifest_path=Path(config['archive'])/'runs'/identity['simulation_run_id']/'run_manifest.json'
    raw=manifest_path.read_bytes()
    manifest=json.loads(raw)
    if manifest_identity(manifest)!=MANIFEST or manifest['stage_a_detector_profile']['digest']!=APPROVED_PROFILE:
        raise ValueError('Retained source qualification differs')
    target=dict(host='127.0.0.1',port=18125,database='stage_a_probe_8d90299081254468',secure=False,
                usernameEnv='GOLD_SERVING_CH_USER',passwordEnv='GOLD_SERVING_CH_PASSWORD')
    entry=dict(entryId='approved-retained-e2',checkpoint=str(checkpoint),expectedRunKey=RUN_KEY,
        expectedRunIdentity=identity,namespace='live',clickhouseTarget=target,
        expectedPublishTarget=canonical_hash([target['host'],target['port'],target['database'],target['secure']]),
        expectedPressureDefinitionDigest=APPROVED_PRESSURE,sourceApplicability=dict(manifestPath=str(manifest_path),
            manifestSha256=hashlib.sha256(raw).hexdigest(),profileDigest=APPROVED_PROFILE,
            qualificationReference='Owner fixed-E2 isolated Overview approval 2026-11-29; Stage A execution-status.md'))
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(dict(version=1,entries=[entry]),indent=2)+'\n')
    registry=Registry(output)
    registry.entries[RUN_KEY].validate_authority()
    if registry.entries[RUN_KEY].qualification()['status']!='VERIFIED':
        raise ValueError('Retained source profile is unqualified')
    print('Private registry created and read-only authority/profile identities verified. ClickHouse not contacted.')


if __name__=='__main__':
    main()

"""Scope combined DEV/official accounting by exact IDs; preserve scorer bytes.

No provider calls, source changes, label edits or completeness waivers.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.freeze_release import fingerprint
from scripts.supplementary_metrics import check_evidence_completeness,measure


def execute(run):
    official=run/'official'
    manifest=json.loads((run/'evaluated-manifest.json').read_text(encoding='utf-8'))
    assert fingerprint()[0]==manifest['source_tree_sha256']
    prior=json.loads((run/'status.json').read_text(encoding='utf-8'))
    assert prior['status']=='blocked' and 'Evidence completeness gate failed' in prior['reason'],prior
    scorer=json.loads((official/'scorer-stdout.json').read_text(encoding='utf-8'))
    assert scorer['n_threads']==60 and scorer['tools_checked'] and not scorer['errors'] and not scorer['schema_invalid']
    assert scorer['duplicate_tickets'] is not None
    receipts=json.loads((official/'execution-receipts.json').read_text(encoding='utf-8'))['items']
    assert len(receipts)==60
    correlations={r['trace_id'] for r in receipts.values()}
    expected=[]
    for receipt in receipts.values():
        expected.extend(e['metadata']['attempt_id'] for e in receipt['events'] if e['event_type']=='provider_http_attempt_started')
    assert len(expected)==len(set(expected))
    raw=official/'provider-attempts.json'
    combined=official/'provider-attempts-combined-dev-official.json'
    if not combined.exists():shutil.copyfile(raw,combined)
    all_rows=json.loads(combined.read_text(encoding='utf-8'))['items']
    assert len(all_rows)<=128,'Approved cumulative attempt ceiling exceeded'
    selected=[r for r in all_rows if r['correlation_id'] in correlations]
    assert len(selected)==len(expected) and {r['attempt_id'] for r in selected}==set(expected)
    snapshots=list((official/'cockpit').glob('*.json'));assert len(snapshots)==60
    for p in snapshots:assert not json.loads(p.read_text(encoding='utf-8'))['snapshot']['safe_mode']['active']
    raw.write_text(json.dumps({'count':len(selected),'items':selected,'scope':'Official receipt correlation IDs; complete combined ledger retained separately'},indent=2)+'\n',encoding='utf-8')
    try:
        completeness=check_evidence_completeness(official)
        assert completeness['evidence_complete'],completeness
        supplementary=measure(official)
    except BaseException:
        shutil.copyfile(combined,raw)
        raise
    (official/'supplementary.json').write_text(json.dumps(supplementary,indent=2)+'\n',encoding='utf-8')
    historical=ROOT/'experiments/results/historical-before-rc5-repeat/results.json'
    historical.parent.mkdir(parents=True,exist_ok=True)
    if not historical.exists():shutil.copyfile(ROOT/'results.json',historical)
    assert hashlib.sha256(historical.read_bytes()).hexdigest()=='e557fd6d5bcc21b9469506b4efd60600b338124475fa8283da2b2206edbeb8ae'
    shutil.copyfile(official/'scorer-stdout.json',ROOT/'results.json')
    assert (ROOT/'results.json').read_bytes()==(official/'scorer-stdout.json').read_bytes()
    status={'status':'completed','source_tree_sha256':manifest['source_tree_sha256'],'official_results_published':True,'repeat_evaluation':True,'combined_dev_official_attempts':len(all_rows),'official_attempts':len(selected),'other_stage_attempts':len(all_rows)-len(selected),'scorer_sha256':hashlib.sha256((ROOT/'results.json').read_bytes()).hexdigest(),'original_wrapper_status':prior,'reconciliation':'Combined original export preserved; exact official correlation and attempt-ID equality required; completeness gate rerun; no scorer values modified.'}
    (run/'status.json').write_text(json.dumps(status,indent=2)+'\n',encoding='utf-8')
    return status


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run_dir',type=Path)
    print(json.dumps(execute(parser.parse_args().run_dir),indent=2))

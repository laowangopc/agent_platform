"""Prepare a new immutable domain-pack version from configuration; no network/publishing."""
from pathlib import Path
import argparse,copy,hashlib,json,re,sys

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source-package',required=True,type=Path);p.add_argument('--strategy-config',required=True,type=Path);p.add_argument('--package-version',required=True);p.add_argument('--output',required=True,type=Path);args=p.parse_args()
 project=next((parent for parent in Path(__file__).resolve().parents if (parent/'platform/worker/uap_worker').is_dir()),None)
 if project is None:raise RuntimeError('Run this helper from a delivery inside the platform checkout; the installed policy validator is required')
 sys.path.insert(0,str(project/'platform/worker'));sys.path.insert(0,str(Path(__file__).resolve().parent))
 from uap_worker.ranking import validate_policy
 source=json.loads(args.source_package.read_text('utf-8'));config=json.loads(args.strategy_config.read_text('utf-8'))
 if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)',args.package_version) or args.package_version==source['version']:raise ValueError('A different exact package version is required')
 if args.output.exists():raise FileExistsError('New output already exists; preserve its bytes')
 ref=source['metadata']['recommendationAssets']['strategy']
 if config['id']!=ref['id'] or config['version']==ref['version']:raise ValueError('Keep strategy identity and increment its fixed config version')
 for policy in config['profiles'].values():validate_policy(policy)
 percent=config.get('rollout',{}).get('percent',0)
 if isinstance(percent,bool) or not isinstance(percent,int) or not 0<=percent<=100:raise ValueError('rollout percent must be an integer from zero to one hundred')
 out=copy.deepcopy(source);out['version']=args.package_version;ref=out['metadata']['recommendationAssets']['strategy'];ref.update(version=config['version'],config=config,sha256=hashlib.sha256(json.dumps(config,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest())
 # The policy was validated by the installed executor, so the new version pins that executor's files.
 from build_rule_bindings_version import EXECUTOR_FILES
 worker=project/'platform/worker/uap_worker';target=out['metadata']['recommendationAssets'];target['executor']={'version':target['executor']['version'],'files':{name:hashlib.sha256((worker/name).read_bytes()).hexdigest() for name in EXECUTOR_FILES}}
 raw=(json.dumps(out,ensure_ascii=False,indent=2)+'\n').encode();args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes(raw)
 print(json.dumps({'packageId':out['id'],'version':out['version'],'strategyId':ref['id'],'strategyVersion':ref['version'],'strategyDigest':ref['sha256'],'output':str(args.output.resolve()),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'published':False},ensure_ascii=False))

if __name__=='__main__':main()

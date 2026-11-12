"""Change only the owned gateway's Studio static mount; never restart identity or backends."""
import datetime,json,pathlib,runpy,shutil,subprocess,sys

root=pathlib.Path('/opt/yitong-uap/full');source=pathlib.Path(sys.argv[1]).resolve(strict=True)
assert source.is_relative_to(root/'releases') and source.name.endswith('-workspace-focus-v1')
assert (source/'platform/studio/dist/index.html').is_file()
assert 'WORKSPACE_FOCUS_BUILD_PASS' in (root/'incoming/workspace-build.log').read_text()
snapshot=runpy.run_path(str(source/'server/write-form-defaults.py'))['snapshot']()
assert json.loads((source/'platform/studio/dist/form-defaults.json').read_text())['agentBudget']==snapshot['agentBudget'],'Worker defaults changed after the build; rebuild before activation'
config_path=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml')
original=json.loads(config_path.read_text());config=json.loads(config_path.read_text())
old_mounts=[v for v in config['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')]
assert len(old_mounts)==1
previous=pathlib.Path(old_mounts[0].split(':/srv/platform:ro')[0]).resolve(strict=True)
assert previous.is_relative_to(root/'releases')
config['services']['gateway']['volumes']=[str(source/'platform/studio/dist')+':/srv/platform:ro' if v in old_mounts else v for v in config['services']['gateway']['volumes']]
assert set(original['services'])==set(config['services'])
for key in original:
 if key!='services':assert original[key]==config[key]
for name in original['services']:
 if name!='gateway':assert original['services'][name]==config['services'][name]
before_gateway=dict(original['services']['gateway']);after_gateway=dict(config['services']['gateway'])
before_gateway.pop('volumes');after_gateway.pop('volumes');assert before_gateway==after_gateway
def command(*args):return subprocess.check_output(args,text=True)
container=json.loads(command('docker','inspect','yitong-uap-gateway'))[0]
project=container['Config']['Labels']['com.docker.compose.project']
backup=root/'shared/private'/('workspace-focus-before-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
backup.mkdir(mode=0o700);shutil.copyfile(config_path,backup/'gateway-compose.json');(backup/'gateway-compose.json').chmod(0o600)
args=['docker','compose','-p',project,'-f',str(config_path)]
try:
 config_path.write_text(json.dumps(config,indent=2)+'\n');command(*args,'config','--quiet')
 command(*args,'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 shutil.copyfile(backup/'gateway-compose.json',config_path);command(*args,'up','-d','--no-deps','--pull','never','gateway');raise
receipt={'status':'ACTIVATED_REQUIRES_BROWSER_QA','source':str(source),'previousStaticMount':old_mounts[0],'rollbackBackup':str(backup),'changedContainers':['yitong-uap-gateway'],'backendAndIdentityRestarted':False,'otherBusinessChanged':False}
(root/'shared/workspace-focus-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))

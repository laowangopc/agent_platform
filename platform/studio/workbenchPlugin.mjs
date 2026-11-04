import fs from 'node:fs';
import path from 'node:path';

/** Compile the existing views into one lexical controller; no runtime code evaluator. */
export function workbenchPlugin(){
 const id='virtual:uap-workbench',resolved='\0'+id;
 let directory='';
 return {name:'uap-workbench-module',
  configResolved(config){directory=path.resolve(config.root,'../worker/integration_mvp/web');},
  resolveId(source){if(source===id)return resolved;},
  load(source){
   if(source!==resolved)return;
   const names=['mount-prelude.js','help.js','providers.js','app.js','checks.js','forms.js','runs.js','diagnostics.js','platform-model.js','mount-entry.js'];
   const bodies=names.map(name=>{const file=path.join(directory,name);this.addWatchFile(file);return fs.readFileSync(file,'utf8');});
   const styleFile=path.join(directory,'styles.css'),integrationStyle=path.join(directory,'mount.css');
   this.addWatchFile(styleFile);this.addWatchFile(integrationStyle);
   const styles=fs.readFileSync(styleFile,'utf8').replaceAll(':root',':host')+'\n'+fs.readFileSync(integrationStyle,'utf8');
   return 'export function mountWorkbench(host,bridge){\nconst workbenchStyles='+JSON.stringify(styles)+';\n'+bodies.join('\n\n')+'\n}\n';
  }};
}

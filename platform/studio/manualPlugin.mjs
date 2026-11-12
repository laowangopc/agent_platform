import {buildManualAssets} from './scripts/manualAssets.mjs';

/** One source document supplies online reading, the download and their integrity manifest. */
export function manualPlugin(){
 let root='';
 return {name:'uap-operation-manual',configResolved(config){root=config.root;},
  buildStart(){const result=buildManualAssets(root);for(const file of result.watchFiles)this.addWatchFile(file);},
  generateBundle(){for(const asset of buildManualAssets(root).assets)this.emitFile({type:'asset',...asset});},
  configureServer(server){server.middlewares.use((req,res,next)=>{
   const pathname=new URL(req.url||'/', 'http://localhost').pathname;
   const relative=pathname.replace(/^\/(?:platform\/)?/,'').replace(/^manual\/$/,'manual/index.html');if(!relative.startsWith('manual/'))return next();
   const asset=buildManualAssets(root).assets.find(item=>item.fileName===relative);if(!asset)return next();
   res.setHeader('Content-Type',relative.endsWith('.html')?'text/html; charset=utf-8':relative.endsWith('.css')?'text/css; charset=utf-8':relative.endsWith('.js')?'application/javascript; charset=utf-8':relative.endsWith('.json')?'application/json; charset=utf-8':relative.endsWith('.png')?'image/png':relative.endsWith('.pdf')?'application/pdf':relative.endsWith('.zip')?'application/zip':'text/markdown; charset=utf-8');res.end(asset.source);
  });},
 };
}

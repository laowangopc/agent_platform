import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {buildManualAssets} from './manualAssets.mjs';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..'),out=process.argv[2];
if(!out)throw Error('Supply an explicit output file in the task runtime');
const value=buildManualAssets(root,{requirePdf:false});
fs.writeFileSync(out,JSON.stringify({...value.document,sourceSha256:value.manifest.sourceSha256,imageManifestSha256:value.manifest.imageManifestSha256,images:value.manifest.images},null,2)+'\n');
console.log(JSON.stringify({version:value.manifest.version,chapters:value.document.topics.length,images:value.manifest.images.length}));

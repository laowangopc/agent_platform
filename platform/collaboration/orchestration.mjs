// Single source of the pinned orchestration versions and the adapters that implement them.
// Platform code imports upstream Harness / Super-agent only through these adapters.
import fs from 'node:fs';
import {createHash} from 'node:crypto';

const lockUrl=new URL('./orchestration.lock.json',import.meta.url);
const lockBytes=fs.readFileSync(lockUrl);
export const lock=JSON.parse(lockBytes);
export const lockSha256=createHash('sha256').update(lockBytes).digest('hex');

const adapterName=/^[a-z0-9][a-z0-9.-]{0,63}$/;
async function adapter(name){
 if(!adapterName.test(String(name)))throw new Error('Invalid orchestration adapter name: '+name);
 return import(new URL('./adapters/'+name+'/index.mjs',import.meta.url).href);
}
export const harnessAdapter=()=>adapter(lock.harness.adapter);
export const coordinationAdapter=()=>adapter(lock.superagent.adapter);

/** Error raised when the installed upstream does not satisfy the pinned adapter. Never downgrade silently. */
export class AdapterIncompatible extends Error{
 constructor(code,problems){super(code+': '+problems.map(p=>p.code+(p.detail?' '+p.detail:'')).join('; '));this.name='AdapterIncompatible';this.code=code;this.problems=problems;}
}

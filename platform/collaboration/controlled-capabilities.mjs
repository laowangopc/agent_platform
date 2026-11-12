// Shared native Harness mounting over platform-frozen assets and tool contracts.
import {createHash} from 'node:crypto';

const hash=value=>createHash('sha256').update(value).digest('hex');
export async function mountControlledSkills(ctx,assets,{cwd,emit=()=>{}}={}){
 const selected=assets.filter(a=>a.kind==='skill');
 const entries=new Map(selected.map(a=>[a.id,a]));
 if(entries.size!==selected.length)throw new Error('Duplicate frozen Skill identifiers');
 const provider='uap-frozen-assets';
 const summary=a=>({name:a.id,description:a.config.description||a.config.name||a.config.displayName||a.id,source:'platform',provider,
  invocation:{modelInvocable:true,userInvocable:true},rank:0,locator:{id:a.id,version:a.version,sha256:a.digest}});
 const dispose=ctx.skills.registerProvider(()=>({name:provider,
  async list(){return selected.map(summary);},
  async get(candidate){
   const asset=entries.get(candidate.name);
   if(!asset||String(candidate.locator?.version)!==String(asset.version)||candidate.locator?.sha256!==asset.digest)throw new Error('Frozen Skill selection changed');
   return {...summary(asset),content:asset.config.instructions,metadata:{assetId:asset.id,version:asset.version,sha256:asset.digest}};
  }}));
 const loaded=[];
 for(const asset of selected){
  const actual=await ctx.skills.get(asset.id,{cwd});
  if(!actual||actual.content!==asset.config.instructions)throw new Error('Native Skill load did not match frozen content');
  const receipt={id:asset.id,version:asset.version,sha256:asset.digest,instructionSha256:hash(actual.content),
   provider:actual.provider,registry:'@deepseek-ai/dsh-skill',guideLoaded:true,toolExecuted:false};
  loaded.push(receipt);emit('skill.native.loaded',receipt);
 }
 return {loaded,dispose};
}

export function mountControlledTools(ctx,contracts,invoke){
 const names=new Set();const disposers=[];
 for(const tool of contracts){
  if(names.has(tool.name)||!/^uap_[a-z0-9_]+$/.test(tool.name))throw new Error('Invalid controlled tool name');
  names.add(tool.name);
  const schema=tool.inputSchema;
  if(schema?.type!=='object')throw new Error('Object tool input schema required');
  // register accepts a complete JSON Schema; per-property shorthand belongs to defineTool.
  const parameters=structuredClone(schema);
  disposers.push(ctx.tools.register({name:tool.name,description:tool.description,parameters,
   output:{schema:{type:'object',additionalProperties:true},render:(_args,value)=>[{type:'text',text:JSON.stringify(value)}]},
   async execute(arguments_,execution){
    if(execution.signal.aborted)throw new Error('Controlled tool canceled');
    return invoke(tool.id,arguments_,{sessionId:execution.agent.id,signal:execution.signal});
   }}));
 }
 return ()=>{for(const dispose of disposers)dispose();};
}

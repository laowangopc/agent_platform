/** Only roles returned by the platform /me response determine workspace access.
 * Names and external identity-provider claims are deliberately not inputs. */
export const platformRoles=['ADMIN','BUILDER','OPERATOR','REVIEWER','BUSINESS_USER','READER'] as const;
export type PlatformRole=typeof platformRoles[number];
const knownRoles=new Set<string>(platformRoles);

export function platformAccess(identity:unknown){
 const value=identity&&typeof identity==='object'?identity as {roles?:unknown}:undefined;
 const roles:PlatformRole[]=Array.isArray(value?.roles)?value.roles.filter((role:unknown):role is PlatformRole=>typeof role==='string'&&knownRoles.has(role)):[];
 const canMaintain=roles.some(role=>role==='ADMIN'||role==='BUILDER');
 return {roles,hasPlatformRole:roles.length>0,canMaintain,canStudio:canMaintain||roles.includes('REVIEWER')};
}

export function workspaceDestination(identity:unknown,requested:unknown='business'):'unprovisioned'|'studio'|'business'{
 const access=platformAccess(identity);
 if(!access.hasPlatformRole)return 'unprovisioned';
 return requested==='studio'&&access.canStudio?'studio':'business';
}

/** Receives already translated, user-facing messages, never raw API errors. */
export function uniqueErrorMessages(messages:readonly string[]):string{
 return [...new Set(messages.map(message=>message.trim()).filter(Boolean))].join('；');
}

export type CollectionLoadState='idle'|'loading'|'loaded'|'error';
/** Closing an error notice does not turn a failed read into an empty result. */
export function shouldShowCollectionEmpty(count:number,state:CollectionLoadState):boolean{
 return count===0&&state==='loaded';
}

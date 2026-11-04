import type {Data} from './api';

export function pageObjectType(pkg:Data,page?:Data):string{
 return page?.objectType||(!page||['tasks','report'].includes(page.kind)?'':pkg.objectTypes?.[0]?.id||'');
}

/** Component queries replace page queries explicitly; a cross-type binding never inherits another type's fields. */
export function boundPage(page:Data={},component:Data):Data{
 const binding=component.binding||{},sameType=!binding.objectType||binding.objectType===page.objectType;
 const base=sameType?page:{...page,query:{},columns:[],groupBy:undefined,valueField:undefined};
 const query=Object.hasOwn(binding,'query')?binding.query||{}:base.query||{};
 return {...base,...binding,objectType:binding.objectType||page.objectType,
  query:{...query,filter:{...query.filter,...binding.filter}},
  valueField:component.field||binding.valueField||base.valueField};
}

/** Hidden fields cannot be used as if they were absent values in a client-side view. */
export function matchesPageQuery(object:Data,query:Data={}):boolean{
 if(query.objectId&&object.id!==query.objectId)return false;
 return Object.entries(query.filter||{}).every(([field,value])=>
  !object.redactedFields?.includes(field)&&Object.hasOwn(object.values||{},field)&&object.values[field]===value);
}

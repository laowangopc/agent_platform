import {createContext,useContext,useEffect,useState,type ReactNode} from 'react';
import {deploymentPath} from './deployment';
import type {Data} from './api';

// Worker fallback contract. Cloud builds replace the public snapshot with the running service's caps.
export const workerBudgetDefaults={maxSteps:6,maxToolCalls:16,maxTokens:20000,timeoutSeconds:90};
const RuntimeFormDefaults=createContext<Data>(workerBudgetDefaults);
export const useWorkerBudgetDefaults=()=>useContext(RuntimeFormDefaults);
export function RuntimeFormDefaultsProvider({children}:{children:ReactNode}){
 const [budget,setBudget]=useState<Data>(workerBudgetDefaults);
 useEffect(()=>{
  const abort=new AbortController();
  void fetch(deploymentPath('/form-defaults.json'),{cache:'no-store',signal:abort.signal}).then(async r=>{
   if(!r.ok)return;
   const config=await r.json(),next=config.agentBudget,limits={maxSteps:12,maxToolCalls:32,maxTokens:100000,timeoutSeconds:180};
   if(config.schemaVersion!==1||!next||!Object.entries(limits).every(([key,max])=>Number.isInteger(next[key])&&next[key]>=1&&next[key]<=max))return;
   if(!abort.signal.aborted)setBudget(Object.fromEntries(Object.keys(limits).map(key=>[key,next[key]])));
  }).catch(()=>{});
  return()=>abort.abort();
 },[]);
 return <RuntimeFormDefaults.Provider value={budget}>{children}</RuntimeFormDefaults.Provider>;
}

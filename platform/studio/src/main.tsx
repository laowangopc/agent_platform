import '@ant-design/v5-patch-for-react-19';
import React from 'react';
import {createRoot} from 'react-dom/client';
import {ConfigProvider,App as AntApp} from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {setValidateLanguage} from '@formily/core';
import App from './App';
import {RuntimeFormDefaultsProvider} from './RuntimeFormDefaults';
import {platformTokens,platformComponents} from '../designSystem.mjs';
import './style.css';
import './workspace-focus.css';
import './workspace-chrome.css';
import './experience-system.css';
import './workspace-scroll.css';
import 'virtual:uap-design-tokens.css';
import './component-system.css';
setValidateLanguage('zh-CN');

function PlatformConfig({children}:{children:React.ReactNode}){
 const [reducedMotion,setReducedMotion]=React.useState(()=>typeof window.matchMedia==='function'&&window.matchMedia('(prefers-reduced-motion: reduce)').matches);
 React.useEffect(()=>{
  if(typeof window.matchMedia!=='function')return;
  const preference=window.matchMedia('(prefers-reduced-motion: reduce)');
  const update=()=>setReducedMotion(preference.matches);
  update();preference.addEventListener('change',update);
  return()=>preference.removeEventListener('change',update);
 },[]);
 // Use the component lifecycle switch; cancelling CSS animations hides their end events.
 return <ConfigProvider locale={zhCN} button={{autoInsertSpace:false}} theme={{token:{...platformTokens,motion:!reducedMotion},components:platformComponents}}>{children}</ConfigProvider>;
}
// Static confirmations have their own React roots and must receive the same preferences.
ConfigProvider.config({holderRender:children=><PlatformConfig>{children}</PlatformConfig>});
createRoot(document.getElementById('root')!).render(<React.StrictMode><PlatformConfig><RuntimeFormDefaultsProvider><AntApp><App/></AntApp></RuntimeFormDefaultsProvider></PlatformConfig></React.StrictMode>);

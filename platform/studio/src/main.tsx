import '@ant-design/v5-patch-for-react-19';
import React from 'react';
import {createRoot} from 'react-dom/client';
import {ConfigProvider,App as AntApp} from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {setValidateLanguage} from '@formily/core';
import App from './App';
import './style.css';
setValidateLanguage('zh-CN');

const platformTokens={
 colorPrimary:'#1d1f20',colorLink:'#245ee7',colorInfo:'#245ee7',
 colorSuccess:'#247b50',colorWarning:'#92400e',colorError:'#b4232d',
 colorBgLayout:'#f5f8fa',colorBgContainer:'#ffffff',colorBgElevated:'#ffffff',
 colorText:'#202a32',colorTextHeading:'#202a32',colorTextSecondary:'#626b73',
 colorTextTertiary:'#626b73',colorTextQuaternary:'#626b73',colorTextPlaceholder:'#626b73',
 colorTextDisabled:'#626b73',colorBgContainerDisabled:'#f2f4f5',
 colorBorder:'#cdd3d8',colorBorderSecondary:'#e6eaed',colorFillAlter:'#f5f7f8',
 fontFamily:'"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif',
 fontSize:14,fontSizeSM:12,fontSizeHeading1:24,fontSizeHeading2:20,fontSizeHeading3:18,
 fontSizeHeading4:16,fontSizeHeading5:14,fontWeightStrong:600,lineHeight:1.5,
 borderRadius:8,borderRadiusSM:6,borderRadiusLG:8,
 controlHeight:34,controlHeightSM:28,controlHeightLG:40,
};
const platformComponents={
 Button:{defaultShadow:'none',primaryShadow:'none',dangerShadow:'none'},
 Card:{headerBg:'#ffffff',headerFontSize:16,headerHeight:48},
 Table:{headerBg:'#ffffff',headerColor:'#626b73',headerSortActiveBg:'#f5f7f8',headerFilterHoverBg:'#f5f7f8',rowHoverBg:'#f8f9fa',borderColor:'#edf0f2',cellPaddingBlock:12,cellPaddingInline:16},
 Tabs:{inkBarColor:'#245ee7',itemColor:'#626b73',itemSelectedColor:'#202a32',itemHoverColor:'#202a32',titleFontSize:14},
 Input:{activeShadow:'none'},InputNumber:{activeShadow:'none'},Select:{activeOutlineColor:'transparent'},
};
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
 return <ConfigProvider locale={zhCN} theme={{token:{...platformTokens,motion:!reducedMotion},components:platformComponents}}>{children}</ConfigProvider>;
}
// Static confirmations have their own React roots and must receive the same preferences.
ConfigProvider.config({holderRender:children=><PlatformConfig>{children}</PlatformConfig>});
createRoot(document.getElementById('root')!).render(<React.StrictMode><PlatformConfig><AntApp><App/></AntApp></PlatformConfig></React.StrictMode>);

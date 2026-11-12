/** Shared by Ant Design and the isolated execution workbench. Values have one owner. */
export const designSystem = Object.freeze({
 frame:'#f4f6fa',surface:'#ffffff',raised:'#f7f9fc',active:'#eef3ff',
 border:'#e7ebf0',rule:'#eff2f6',control:'#cbd5e1',text:'#172b3a',muted:'#64748b',
 accent:'#2858d9',accentHover:'#204ab8',accentPressed:'#1b3e9c',focus:'#2858d926',
 positive:'#247b50',positiveBg:'#edf7f0',positiveBorder:'#b8ddc5',
 warning:'#925b18',warningBg:'#fff7e8',warningBorder:'#ead1a5',
 negative:'#b4232d',negativeHover:'#961b24',negativeBg:'#fff1f2',negativeBorder:'#efb8bf',
 infoBg:'#eef3ff',infoBorder:'#c7d6fa',disabled:'#f2f4f7',disabledText:'#7b8796',
 font:'"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif',
 mono:'"Cascadia Code", Consolas, monospace',fontSize:14,smallFontSize:12,
 controlHeight:40,compactHeight:32,touchHeight:44,controlRadius:8,compactRadius:6,
 surfaceRadius:12,overlayRadius:14,space:24,fast:160,soft:220,
 overlayShadow:'0 18px 64px #152b4924',popoverShadow:'0 8px 28px #20365616',
});
const d=designSystem;
export const platformTokens={
 colorPrimary:d.accent,colorPrimaryHover:d.accentHover,colorPrimaryActive:d.accentPressed,
 colorLink:d.accent,colorLinkHover:d.accentHover,colorInfo:d.accent,
 colorSuccess:d.positive,colorSuccessBg:d.positiveBg,colorSuccessBorder:d.positiveBorder,
 colorWarning:d.warning,colorWarningBg:d.warningBg,colorWarningBorder:d.warningBorder,
 colorError:d.negative,colorErrorHover:d.negativeHover,colorErrorBg:d.negativeBg,colorErrorBorder:d.negativeBorder,
 colorInfoBg:d.infoBg,colorInfoBorder:d.infoBorder,
 colorBgLayout:d.frame,colorBgContainer:d.surface,colorBgElevated:d.surface,
 colorText:d.text,colorTextHeading:d.text,colorTextSecondary:d.muted,
 colorTextTertiary:d.muted,colorTextQuaternary:d.muted,colorTextPlaceholder:d.muted,
 colorTextDisabled:d.disabledText,colorBgContainerDisabled:d.disabled,
 colorBorder:d.control,colorBorderSecondary:d.border,colorFillAlter:d.raised,
 fontFamily:d.font,fontSize:d.fontSize,fontSizeSM:d.smallFontSize,fontSizeHeading1:28,
 fontSizeHeading2:20,fontSizeHeading3:18,fontSizeHeading4:16,fontSizeHeading5:14,
 fontWeightStrong:600,lineHeight:1.5,borderRadius:d.controlRadius,
 borderRadiusSM:d.compactRadius,borderRadiusLG:d.surfaceRadius,
 controlHeight:d.controlHeight,controlHeightSM:d.compactHeight,controlHeightLG:d.touchHeight,
 motionDurationFast:'.16s',motionDurationMid:'.22s',motionDurationSlow:'.22s',
};
export const platformComponents={
 Button:{defaultShadow:'none',primaryShadow:'none',dangerShadow:'none',fontWeight:500},
 Card:{headerBg:d.surface,headerFontSize:16,headerHeight:56,paddingLG:d.space},
 Table:{headerBg:d.raised,headerColor:d.muted,headerSortActiveBg:d.active,headerFilterHoverBg:d.active,rowHoverBg:d.raised,borderColor:d.rule,cellPaddingBlock:16,cellPaddingInline:16,cellPaddingBlockSM:10,cellPaddingInlineSM:12},
 Tabs:{inkBarColor:d.accent,itemColor:d.muted,itemSelectedColor:d.accent,itemHoverColor:d.accent,titleFontSize:14,horizontalItemGutter:24},
 Input:{activeShadow:'0 0 0 3px '+d.focus},InputNumber:{activeShadow:'0 0 0 3px '+d.focus},
 Select:{activeOutlineColor:d.focus,optionSelectedBg:d.active},
 Segmented:{trackBg:d.raised,itemSelectedBg:d.surface,itemSelectedColor:d.accent},
 Modal:{borderRadiusLG:d.overlayRadius},Drawer:{paddingLG:d.space},
};
const css={
 ...Object.fromEntries(['frame','surface','raised','active','border','rule','control','text','muted','accent','positive','warning','negative'].map(key=>[key,d[key]])),
 ground:d.frame,bg:d.frame,ink:d.text,faint:d.muted,primary:d.accent,font:d.font,mono:d.mono,
 'accent-hover':d.accentHover,'accent-pressed':d.accentPressed,'focus-ring':d.focus,
 'positive-bg':d.positiveBg,'positive-border':d.positiveBorder,'warning-bg':d.warningBg,'warning-border':d.warningBorder,
 'negative-bg':d.negativeBg,'negative-border':d.negativeBorder,'negative-hover':d.negativeHover,'info-bg':d.infoBg,'info-border':d.infoBorder,
 'disabled-bg':d.disabled,'disabled-text':d.disabledText,
 'control-height':d.controlHeight+'px','control-compact':d.compactHeight+'px','control-touch':d.touchHeight+'px',
 'radius-control':d.controlRadius+'px','radius-compact':d.compactRadius+'px','radius-card':d.surfaceRadius+'px','radius-sheet':d.overlayRadius+'px',
 'space-component':d.space+'px','motion-fast':d.fast+'ms','motion-soft':d.soft+'ms',
 'shadow-overlay':d.overlayShadow,'shadow-popover':d.popoverShadow,
};
export const designTokensCSS=':root{'+Object.entries(css).map(([key,value])=>'--'+key+':'+value+';').join('')+'}';

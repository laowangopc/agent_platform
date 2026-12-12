/** Public chapter IDs remain stable when wording or visual layouts change. */
export const manualChapterByWorkspace={
 business:{'业务应用':'2.1','智能助理':'2.3','项目协作':'2.7','自助查询':'2.8','我的任务':'2.2','变更与工单':'2.6','待对账':'2.6','待我审核':'2.4','材料核验':'2.4','我的成果':'2.5'},
 studio:{'工作空间':'3.1','应用管理':'3.2','制作应用':'3.3','数字员工与工作技能':'3.4','数字员工测试':'3.5','会话与运行':'3.6','创作素材':'3.7','数据连接':'3.8','业务概念与规则':'3.9','业务字段对照':'3.9','业务对象':'3.9','数据核验':'3.9','知识资料':'3.10','指标说明':'3.11','业务能力设置':'3.12','应用安装':'3.12','应用运行':'3.3','项目协作':'3.13','自助查询':'2.8','定时任务':'3.14','任务与成果':'3.15','推荐策略':'3.16','变更与工单':'2.6','项目与权限':'4.1','运行与审计':'4.2'},
};
export function manualAnchor(workspace,title){const chapters=Object.hasOwn(manualChapterByWorkspace,workspace)?manualChapterByWorkspace[workspace]:undefined;const chapter=chapters&&Object.hasOwn(chapters,title)?chapters[title]:(workspace==='studio'?'0.2':'0.1');return 'section-'+chapter.replaceAll('.','-');}

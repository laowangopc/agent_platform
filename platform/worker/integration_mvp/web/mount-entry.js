/* Declarative actions are bound as closures; server/user strings are never executed. */
listen(shadow,'click',event=>{
 const element=event.composedPath().find(node=>node instanceof Element&&node.hasAttribute('data-wb-action'));
 if(!element||element.disabled)return;
 const action=element.dataset.wbAction;
 if(action==='close-dialog')closeDialog();
 else if(action==='go')go(element.dataset.page);
 else if(action==='asset-kind'){assetKind=element.dataset.kind;assetQuery='';assetStatusFilter='';showAssetHistory=false;headerActions();renderAssets();if(standaloneWorkbench)decorateWorkbenchView(false);}
 else if(action==='open-assets'){assetQuery='';assetStatusFilter='';openAssets(element.dataset.kind);}
 else if(action==='add-asset'&&workbenchMaintain&&(assetKind!=='skill'||workbenchAdmin))assetDialog({kind:assetKind});
 else if(action==='add-credential'&&workbenchAdmin)credentialDialog();
 else if(action==='add-caller'&&workbenchAdmin)callerDialog();
 else if(action==='reload')reload();
 else if(action==='show-guide')showWorkbenchGuide();
 else if(action==='close-menu')toggleMenu(false);
 else if(action==='dismiss-toast'){$('#toast').hidden=true;clearTimeout(toastTimer);}
 else if(action==='toggle-help')toggleFieldHelp(element,event);
 else if(action==='close-help')closeFieldHelp(true);
});
listen(browserDocument,'pointerdown',event=>{if(!event.composedPath().includes(host))closeFieldHelp();},true);
function navigateWorkbench(destination={}){
 if(destroyed)return;
 closeFieldHelp();if($('#dialog').open){formsDialogBusy=false;closeDialog();}
 if(destination.assetKind&&kindNames[destination.assetKind])assetKind=destination.assetKind;
 const page=destination.page||'overview';
 if(!pages[page]||(!workbenchAdmin&&['credentials','callers'].includes(page)))return;
 selectedRun=destination.runId||null;selectedTab='events';current=page;
 clearTimeout(poll);reload();
}
navigateWorkbench(bridge.initial||{});
return {navigate:navigateWorkbench,openSearch:openWorkbenchSearch,showGuide:showWorkbenchGuide,toggleMenu,dispose(){
 if(destroyed)return;
 destroyed=true;viewSession='';viewRequest++;selectedRun=null;overview={};
 if(typeof mvpRunsView!=='undefined'){mvpRunsView.request++;mvpRunsView.detailRequest++;mvpRunsView.lastRun=null;mvpRunsView.list=[];}
 for(const controller of pendingRequests)controller.abort();pendingRequests.clear();
 for(const stop of [...pauseWaiters])stop();pauseWaiters.clear();
 for(const id of timers)browserWindow.clearTimeout(id);timers.clear();
 for(const id of intervals)browserWindow.clearInterval(id);intervals.clear();
 for(const url of objectUrls)globalThis.URL.revokeObjectURL(url);objectUrls.clear();
 for(const cleanup of cleanups.splice(0).reverse())cleanup();
 const modal=$('#dialog');if(modal?.open)modal.close();
 const command=$('#command-dialog');if(command?.open)command.close();
 for(const input of shadow.querySelectorAll('input[type=password]'))input.value='';
 shadow.replaceChildren();
}};

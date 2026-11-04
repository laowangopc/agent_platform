// Run the bundled editor in its own document so its UI runtime cannot conflict with React 19.
export function dmnFrameDocument(scriptUrl:string,channel:string,hostOrigin:string):string {
 const script=JSON.stringify(scriptUrl).replace(/</g,'\\u003c');
 const key=JSON.stringify(channel).replace(/</g,'\\u003c'),origin=JSON.stringify(hostOrigin).replace(/</g,'\\u003c');
 return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline' data:; img-src data: blob:; font-src data:; connect-src 'none'; frame-src 'self' blob: about:; worker-src blob:; base-uri 'none'; form-action 'none'; object-src 'none'"><style>html,body,#editor{margin:0;width:100%;height:100%;overflow:hidden}body{font-family:system-ui}</style></head><body><div id="editor"></div><script>
 const channel=${key},hostOrigin=${origin};let editor,revision=0;const send=(kind,value)=>parent.postMessage({channel,kind,value},hostOrigin);
 const safeError=()=>send('error','决策编辑器未能读取模型，请检查文件或切换到源码编辑。');
 const reply=async(message)=>{try{if(message.kind==='open'){revision++;if(editor)editor.close();editor=window.DmnEditor.open({container:document.getElementById('editor'),initialContent:Promise.resolve(message.value||''),readOnly:false,origin:hostOrigin,onError:safeError});editor.subscribeToContentChanges(()=>{const active=editor,current=++revision;send('dirty',true);active.getContent().then(content=>{if(current===revision&&active===editor)send('changed',content);}).catch(()=>{if(active===editor)safeError();});});send('opened',true);}else if(message.kind==='content'&&editor){send('content',{id:message.value,content:await editor.getContent()});}else if(message.kind==='undo'&&editor)await editor.undo();else if(message.kind==='redo'&&editor)await editor.redo();}catch{safeError();}};
 addEventListener('message',event=>{if(event.source!==parent||event.origin!==hostOrigin||event.data?.channel!==channel)return;void reply(event.data);});
 const script=document.createElement('script');script.src=${script};script.onload=()=>send('ready',true);script.onerror=safeError;document.head.appendChild(script);
 </script></body></html>`;
}

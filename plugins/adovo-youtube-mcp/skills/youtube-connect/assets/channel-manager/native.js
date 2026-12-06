"use strict";
globalThis.AdovoNative = (() => {
  let nextId=0, parentOrigin="*";
  const pending=new Map();
  function request(method,params) {
    return new Promise((resolve,reject)=>{
      const id="adovo-ui-"+(++nextId);
      const timeout=setTimeout(()=>{pending.delete(id);reject(new Error("Codex did not respond. Close and reopen the channel dialog."));},30000);
      pending.set(id,{resolve,reject,timeout});
      parent.postMessage({jsonrpc:"2.0",id,method,params},parentOrigin);
    });
  }
  function notify(method,params) { parent.postMessage({jsonrpc:"2.0",method,params},parentOrigin); }
  addEventListener("message",event=>{
    if(event.source!==parent || !event.data || event.data.jsonrpc!=="2.0")return;
    const message=event.data;
    if(pending.has(message.id) && !message.method && (Object.hasOwn(message,"result") || Object.hasOwn(message,"error"))) {
      if(parentOrigin==="*" && event.origin && event.origin!=="null")parentOrigin=event.origin;
      const entry=pending.get(message.id); pending.delete(message.id); clearTimeout(entry.timeout);
      message.error ? entry.reject(new Error("Codex could not complete the channel request.")) : entry.resolve(message.result);
    } else if(message.method==="ui/resource-teardown" && message.id!==undefined) {
      request("tools/call",{name:"youtube_channel_manager",arguments:{operation:"cancel"}})
        .catch(()=>{}).finally(()=>parent.postMessage({jsonrpc:"2.0",id:message.id,result:{}},parentOrigin));
    }
  });
  const ready=request("ui/initialize",{appInfo:{name:"Adovo channels",version:"1.6.3"},appCapabilities:{},protocolVersion:"2026-01-26"})
    .then(()=>notify("ui/notifications/initialized",{}));
  return {async call(operation,body={}) {
    await ready;
    const arguments_={operation,...body};
    if(operation==="begin")arguments_.consent=true;
    const value=await request("tools/call",{name:"youtube_channel_manager",arguments:arguments_});
    if(value.isError)throw new Error(value.content?.find(item=>item.type==="text")?.text || "The channel request failed.");
    return value.structuredContent;
  }};
})();

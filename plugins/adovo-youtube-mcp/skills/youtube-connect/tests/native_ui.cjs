"use strict";
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const assets=path.join(__dirname,"../assets/channel-manager");
const ids=[...fs.readFileSync(path.join(assets,"native.html"),"utf8").matchAll(/id="([^"]+)"/g)].map(match=>match[1]);
const calls=[],listeners=new Map();
let focused=null,phase="idle",nonce="fake-confirmation",selected="read",saved=false;
class Element {
  constructor(id="") {this.id=id;this.children=[];this.listeners={};this.hidden=false;this.disabled=false;this.textContent="";this.open=false;}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=[...items];}
  addEventListener(name,callback){this.listeners[name]=callback;}
  async click(){if(!this.disabled)return this.listeners.click?.({preventDefault(){}});}
  focus(){focused=this;}
  showModal(){this.open=true;}
  close(){this.open=false;}
  setAttribute(name,value){this[name]=value;}
}
const elements=Object.fromEntries(ids.map(id=>[id,new Element(id)]));
const radios=[new Element(),new Element()];radios[0].value="read";radios[1].value="manage";
const initial={channel_id:"UC"+"a".repeat(22),title:"Fake saved channel",publishing_authorized:true,authorized_on:"fake-old"};
const added={channel_id:"UC"+"b".repeat(22),title:"<script>fake title</script>",publishing_authorized:true,authorized_on:"fake-new"};
function hostTool(arguments_) {
  calls.push(structuredClone(arguments_));
  const operation=arguments_.operation;
  if(operation==="open")return {client_configured:true,state:{phase}};
  if(operation==="channels")return {channels:saved?[initial,added]:[initial],client_configured:true};
  if(operation==="begin"){
    assert.equal(arguments_.consent,true);assert.equal(arguments_.publishing,true);phase="authorizing";
  }
  if(operation==="state" && phase==="authorizing")phase="preview";
  if(operation==="confirm"){
    assert.equal(arguments_.confirmation,nonce);assert.equal(phase,"preview");saved=true;phase="connected";
  }
  if(operation==="cancel")phase="cancelled";
  if(operation==="close")return {closed:true};
  return {phase,publishing:true,...(phase==="preview"?{channel:added,confirmation:nonce}:{})};
}
const parent={postMessage(message,origin){
  if(message.method==="ui/notifications/initialized")return;
  assert.ok(["ui/initialize","tools/call"].includes(message.method));
  if(message.method==="ui/initialize")assert.equal(message.params.protocolVersion,"2026-01-26");
  const result=message.method==="ui/initialize"?{hostCapabilities:{},hostContext:{},protocolVersion:"2026-01-26"}:
    {content:[],structuredContent:hostTool(message.params.arguments)};
  setImmediate(()=>{
    const receive=listeners.get("message");
    receive({source:{},origin:"https://invalid.test",data:{jsonrpc:"2.0",id:message.id,result:{invalid:true}}});
    receive({source:parent,origin:"https://codex.test",data:{jsonrpc:"2.0",id:message.id,method:"tools/call",params:{}}});
    receive({source:parent,origin:"https://codex.test",data:{jsonrpc:"2.0",id:message.id,result}});
  });
}};
const document={getElementById:id=>elements[id],createElement:()=>new Element(),addEventListener:(name,callback)=>listeners.set(name,callback),
  querySelector:()=>radios[selected==="read"?0:1],querySelectorAll:selector=>selector==="button"?Object.values(elements):radios,
  get activeElement(){return focused;}};
const forbidden=()=>{throw Error("Native UI must not use HTTP, browser session storage or navigation");};
const context=vm.createContext({parent,document,setTimeout,clearTimeout,console,
  addEventListener:(name,callback)=>listeners.set(name,callback),fetch:forbidden,sessionStorage:new Proxy({},{get:forbidden}),
  history:{replaceState:forbidden},location:new Proxy({},{get:forbidden})});
vm.runInContext(fs.readFileSync(path.join(assets,"native.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(assets,"app.js"),"utf8"),context);
async function wait(test,label){for(let i=0;i<400;i++){if(test())return;await new Promise(resolve=>setTimeout(resolve,5));}throw Error(label);}
(async()=>{
  await wait(()=>calls.some(call=>call.operation==="open") && !elements["access-step"].hidden,"Open the single connection view");
  assert.equal(elements["connect-dialog"].open,false,"Native view must not open a nested modal");
  assert.equal(elements.channels,undefined,"Saved channels belong on the plugin page");
  assert.equal(calls.some(call=>call.operation==="channels"),false,"The add flow does not fetch the saved list");
  assert.equal(calls.some(call=>call.operation==="begin"),false,"Opening native settings must never start Google consent");
  selected="manage";radios[1].listeners.change();
  assert.equal(elements["management-permission"].hidden,false);
  await elements.continue.click();
  await wait(()=>!elements["preview-step"].hidden,"Channel preview");
  assert.equal(elements["preview-title"].textContent,added.title);
  assert.equal(elements["preview-title"].children.length,0,"Untrusted title stays text");
  assert.equal(focused.id,"save");
  assert.equal(saved,false);
  await elements.save.click();
  await wait(()=>elements["dialog-title"].textContent==="Channel added","Save confirmation");
  assert.equal(calls.filter(call=>call.operation==="confirm").length,1);
  assert.equal(initial.authorized_on,"fake-old");
  await elements.cancel.click();
  assert.equal(elements["dialog-title"].textContent,"Channel added","Done must not describe a saved connection as cancelled");
  assert.ok(elements["connection-status"].textContent.includes("close this window"));
  assert.ok(calls.some(call=>call.operation==="close"));
  assert.ok(Object.values(elements).every(element=>element.disabled));
  console.log("Single native add view, no duplicate list or nested modal, access disclosure, explicit begin, escaped preview, confirm and Done passed with fake data; HTTP/storage/navigation were denied.");
})().catch(error=>{console.error(error.message);process.exitCode=1;});

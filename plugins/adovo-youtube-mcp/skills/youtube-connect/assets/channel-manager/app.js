"use strict";
const byId = (id) => document.getElementById(id);
const embedded = Boolean(globalThis.AdovoNative);
let key = "";
if (!embedded) {
  key = new URLSearchParams(location.hash.slice(1)).get("key") || sessionStorage.getItem("adovo-manager-key") || "";
  if (key) sessionStorage.setItem("adovo-manager-key", key);
  history.replaceState(null, "", "/");
}
const dialog = byId("connect-dialog");
let phase = "idle", confirmation = "", polling = false, closed = false;
let configured = true;

async function api(path, body) {
  if (embedded) return globalThis.AdovoNative.call(path,body);
  const options = {headers:{"X-Adovo-Key":key}, cache:"no-store"};
  if (body !== undefined) { options.method="POST"; options.headers["Content-Type"]="application/json"; options.body=JSON.stringify(body); }
  const response = await fetch("/api/" + path, options);
  const value = await response.json();
  if (!response.ok || !value.ok) throw new Error(value.error || "The manager request failed. Try again.");
  return value.result;
}

async function refresh() {
  const status = byId("list-status");
  status.textContent = "Loading saved channels…";
  try {
    const value = await api("channels");
    byId("channels").replaceChildren();
    for (const channel of value.channels) {
      const row=document.createElement("li"), identity=document.createElement("div"), title=document.createElement("span"), id=document.createElement("span"), access=document.createElement("span");
      identity.className="identity"; title.className="channel-title"; id.className="channel-id mono"; access.className="access";
      title.textContent=channel.title; id.textContent=channel.channel_id;
      access.textContent=channel.publishing_authorized ? "Publish & Manage" : "View & Analytics";
      identity.append(title,id); row.append(identity,access); byId("channels").append(row);
    }
    status.textContent=value.channels.length ? `${value.channels.length} channels saved on this Mac` : "No channels saved yet. Add a channel to get started.";
    byId("add").disabled=!value.client_configured;
    if (!value.client_configured) status.textContent+=" Provision your Desktop OAuth app locally before adding a channel.";
  } catch (error) { status.textContent=error.message; }
}

function render(state) {
  const previous=phase; phase=state.phase; confirmation=state.confirmation || "";
  const active=["starting","authorizing","preview","saving"].includes(phase);
  byId("access-step").hidden=phase!=="idle";
  byId("progress-step").hidden=phase==="idle" || phase==="preview";
  byId("preview-step").hidden=phase!=="preview";
  byId("continue").hidden=phase!=="idle";
  byId("save").hidden=phase!=="preview";
  byId("save").textContent=state.upgrade ? "Upgrade access" : "Save channel";
  byId("cancel").disabled=phase==="saving";
  byId("cancel").textContent=active ? "Cancel" : "Done";
  if (!embedded) byId("close-manager").disabled=phase==="saving";
  byId("reopen").hidden=phase!=="authorizing";
  byId("connection-status").textContent=state.message || ({starting:"Preparing Google sign-in…", authorizing:"Complete Google sign-in in your system browser. Select the Google account and YouTube channel, then return here to confirm.", saving:"Saving this channel…"}[phase] || "");
  if (embedded) {
    const titles={authorizing:"Continue in your browser",preview:"Confirm channel",saving:"Saving channel",connected:"Channel added",already_connected:"Already connected",error:"Couldn’t add channel",cancelled:"Connection cancelled",uncertain:"Check your connection"};
    byId("dialog-title").textContent=titles[phase] || "Add channel";
    byId("dialog-intro").textContent=({idle:"Choose how Adovo can use this YouTube channel.",starting:"Google sign-in will open in your browser.",authorizing:"Select your Google account and YouTube channel, then return here.",preview:"Save access for this YouTube channel?",saving:"Keep this window open while Adovo saves access.",connected:"Your channel is ready to use.",already_connected:"This channel is already saved on this Mac.",cancelled:"Your saved channels haven’t changed."}[phase] || "");
    if (phase==="authorizing") byId("connection-status").textContent="Waiting for Google sign-in…";
    if (phase==="connected") byId("connection-status").textContent="Close this window to return to your channels. Reopen the plugin page if the list needs refreshing.";
    byId("cancel").textContent=phase==="idle" || active ? "Cancel" : "Done";
    byId("continue").disabled=!configured;
    byId("retry").hidden=!["error","cancelled"].includes(phase);
    byId("connect-dialog").setAttribute("aria-busy",String(["starting","saving"].includes(phase)));
  }
  if (state.channel) {
    byId("preview-title").textContent=state.channel.title;
    byId("preview-id").textContent=state.channel.channel_id;
    byId("preview-access").textContent=state.publishing ? "Publish & Manage" : "View & Analytics";
    byId("upgrade-message").hidden=!state.upgrade;
  }
  if (phase==="preview" && previous!==phase) byId("save").focus();
  if (!embedded) {
    if (phase==="connected" && previous!==phase) { byId("notice").textContent="Channel saved. Your other saved authorizations were kept."; refresh(); }
    if (["already_connected","error","cancelled","uncertain"].includes(phase)) byId("notice").textContent=state.message || "Connection ended.";
    if (phase==="uncertain" && previous!==phase) refresh();
  }
}

async function poll() {
  if (polling || closed) return;
  polling=true;
  try { render(await api("state")); }
  catch (error) { byId("dialog-error").textContent=error.message; }
  finally { polling=false; }
  if (["starting","authorizing","preview","saving"].includes(phase)) setTimeout(poll,800);
}

async function cancel() {
  if (phase==="saving") return;
  try {
    if (["starting","authorizing","preview"].includes(phase)) render(await api("cancel",{}));
    if (embedded) {
      await api("close",{}); closed=true;
      if (phase==="idle") render({phase:"cancelled",message:"You can close this window."});
      else byId("connection-status").textContent="You can close this window.";
      document.querySelectorAll("button").forEach(button=>button.disabled=true);
    } else { dialog.close(); byId("add").focus(); }
  }
  catch (error) { byId("dialog-error").textContent=error.message; }
}

if (!embedded) {
  byId("add").addEventListener("click", () => { byId("dialog-error").textContent=""; render({phase:"idle"}); dialog.showModal(); });
  byId("refresh").addEventListener("click", refresh);
}
byId("cancel").addEventListener("click", cancel);
if (!embedded) dialog.addEventListener("cancel", (event) => { event.preventDefault(); cancel(); });
else document.addEventListener("keydown", (event) => { if (event.key==="Escape") { event.preventDefault(); cancel(); } });
if (embedded) byId("retry").addEventListener("click", () => { byId("dialog-error").textContent=""; render({phase:"idle"}); document.querySelector('input[name="access"]:checked').focus(); });
for (const radio of document.querySelectorAll('input[name="access"]')) radio.addEventListener("change", () => { byId("management-permission").hidden=document.querySelector('input[name="access"]:checked').value!=="manage"; });
byId("continue").addEventListener("click", async () => {
  byId("dialog-error").textContent=""; byId("continue").disabled=true;
  try { render(await api("begin",{publishing:document.querySelector('input[name="access"]:checked').value==="manage"})); poll(); }
  catch (error) { byId("dialog-error").textContent=error.message; }
  finally { byId("continue").disabled=!configured; }
});
byId("save").addEventListener("click", async () => {
  byId("save").disabled=true;
  try { render(await api("confirm",{confirmation})); poll(); }
  catch (error) { byId("dialog-error").textContent=error.message; }
  finally { byId("save").disabled=false; }
});
byId("reopen").addEventListener("click", async () => { try { render(await api("reopen",{})); } catch (error) { byId("dialog-error").textContent=error.message; } });
if (!embedded) byId("close-manager").addEventListener("click", async () => {
  try { await api("close",{}); closed=true; if(!embedded)sessionStorage.removeItem("adovo-manager-key"); document.querySelectorAll("button").forEach(button=>button.disabled=true); byId("notice").textContent=embedded ? "Done. Close this dialog to return to the plugin page." : "Channel manager closed. You can close this tab."; }
  catch (error) { byId("notice").textContent=error.message; }
});
async function initialize() {
  if (!embedded) await refresh();
  try {
    const opened=embedded ? await api("open") : null;
    configured=embedded ? opened.client_configured : true;
    let state=embedded ? opened.state : await api("state");
    if (embedded && !["starting","authorizing","preview","saving"].includes(state.phase)) state={phase:"idle"};
    render(state);
    if (embedded && !configured) byId("dialog-error").textContent="Set up your Desktop OAuth app locally before adding a channel.";
    if (["starting","authorizing","preview","saving"].includes(state.phase)) {
      if (!embedded) dialog.showModal();
      if (state.phase==="preview") byId("save").focus();
      poll();
    } else if (embedded) document.querySelector('input[name="access"]:checked').focus();
  } catch (error) { if (embedded) { render({phase:"error"}); byId("dialog-error").textContent=error.message; } else byId("notice").textContent=error.message; }
}
initialize();

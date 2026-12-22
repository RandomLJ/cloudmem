'use strict';
const $ = id => document.getElementById(id);
const key = location.hash.slice(1) || sessionStorage.getItem('key');
if (key) sessionStorage.setItem('key',key);
history.replaceState(null,'','/');
const labels = {confirmed:'已确认', verified:'已验证', draft:'草稿', artifact:'产出物'};
const views = {
  '当前记忆': n => n.current,
  '待处理冲突': n => n.conflicts.length,
  '文件': n => n.files.length,
  '待同步': n => n.pending,
  '全部版本': () => true,
};
let state, selected, view='当前记忆', topic='', parents=[], busy=false;
const date = s => new Date(s).toLocaleString('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
function element(type,text,cls='') {
  const e=document.createElement(type);
  e.textContent=text;
  e.className=cls;
  return e;
}
function button(text,click,cls='') {
  const b=element('button',text,cls);
  b.onclick=click;
  return b;
}
function message(text) {
  $('notice').hidden=!text;
  $('notice').textContent=text;
}
async function api(action, data={}) {
  const r=await fetch('/api',{method:'POST',headers:{'X-CloudMem':key,'Content-Type':'application/json'},
    body:JSON.stringify({...data,action})});
  if(r.status===403) throw Error('请使用终端输出的完整链接重新打开资料库。');
  if(!r.ok) throw Error((await r.json()).error);
  return action==='download' ? r.blob() : r.json();
}
async function run(fn) {
  if(busy) return;
  busy=true;
  $('sync').disabled=true;
  message('');
  try { await fn(); }
  catch(e) {
    if($('editor').open) alert(e.message);
    else message(e.message);
  } finally { busy=false; $('sync').disabled=false; }
}
function resetFilters() {
  $('source').value='';
  $('query').value='';
}
function navButton(label,count,active,onClick) {
  const btn=button('',onClick,active?'active':'');
  btn.append(element('span',label),element('b',count));
  btn.setAttribute('aria-pressed',active);
  return btn;
}
async function load() {
  state=await api('list');
  const old=$('source').value;
  $('source').replaceChildren(new Option('全部来源',''));
  for(const s of new Set(state.items.map(n=>n.source).filter(Boolean))) $('source').add(new Option(s,s));
  $('source').value=old;
  render();
}
function render() {
  if(!state) return;
  const {items,status}=state;
  $('library').textContent=state.demo?'演示库 · 退出后清空':state.library;
  $('mode').textContent=state.demo?'演示数据':'';
  $('provider').textContent=({directory:'本地目录',webdav:'WebDAV'})[state.provider]||state.provider;
  $('last').textContent=(status.last_sync?'上次同步 '+date(status.last_sync):'尚未同步')+ (innerWidth>780?'\n':' · ')+'待发布 '+status.pending;
  $('view').textContent=topic||view;
  $('nav').replaceChildren(...Object.entries(views).map(([v,test])=>
    navButton(v,items.filter(test).length,!topic&&view===v,()=>{view=v;topic='';resetFilters();render()})));
  const groups=new Map();
  for(const n of items) if(n.current) groups.set(n.topic,(groups.get(n.topic)||0)+1);
  $('topics').replaceChildren(...Array.from(groups,([t,count])=>
    navButton(t,count,topic===t,()=>{topic=t;view='当前记忆';resetFilters();render()})));
  const q=$('query').value.toLowerCase().trim();
  const list=items.filter(n=>views[view](n)&&(!topic||topic===n.topic)
      &&(!$('source').value||n.source===$('source').value)
      &&[n.topic,n.title,n.summary,n.source,...n.files].join(' ').toLowerCase().includes(q));
  if(!list.some(n=>n.id===selected)) selected=list[0]?.id;
  $('count').textContent=list.length+' 条记录';
  $('cards').replaceChildren();
  for(const n of list) {
    const b=button('',()=>{
      selected=n.id; render();
      if(innerWidth<=780) $('detail').scrollIntoView();
    },'card'+(n.id===selected?' active':''));
    const top=element('div','','row');
    top.append(element('small',n.topic,'ellipsis'),badge(n));
    const meta=element('div','','row');
    meta.append(element('small',(n.source||'未知来源')+(n.files.length?' · '+n.files.length+' 个文件':'')+(n.pending?' · 待同步':'')),element('small',date(n.date)));
    b.append(top,element('strong',n.title),element('p',n.summary),meta);
    $('cards').append(b);
  }
  const detail=$('detail');
  detail.replaceChildren();
  if(!list.length) {
    $('cards').append(element('p',items.length?'没有匹配记录。试试全部版本或清除筛选。':'还没有记忆。新建一条，或同步已有资料。','empty'));
    if(status.pending) detail.append(element('p','队列中有 '+status.pending+' 项变更，包括可能的删除标记。同步后才会发布。'));
    detail.append(button('新建记忆',()=>edit(),'primary'));
    return;
  }
  show(items.find(n=>n.id===selected));
}
function badge(n) {
  return element('span',n.conflicts.length?'有冲突':n.current?labels[n.state]:'历史版本','tag'+(n.conflicts.length?' warn':''));
}
function show(n) {
  const root=$('detail');
  root.append(element('span',n.topic,'tag'),element('h1',n.title),
    element('div',(n.source||'来源未登记')+'　·　'+new Date(n.date).toLocaleString('zh-CN')+'　·　'+(n.pending?'待同步':'已同步'),'muted'));
  const siblings=state.items.filter(m=>m.title===n.title&&m.topic===n.topic);
  if(n.conflicts.length) {
    const panel=element('div','','panel');
    const conflicts=siblings.filter(m=>n.conflicts.includes(m.id));
    panel.append(element('h3',n.conflicts.length+' 个有效版本 · 请确认最终内容'));
    for(const m of conflicts) {
      panel.append(element('small',m.source||m.id),element('p',m.summary));
    }
    panel.append(button(n.conflicts.length>5?'合并前五条':'处理冲突',()=>edit(n,conflicts.map(m=>m.id)),'primary'));
    root.append(panel);
  } else root.append(element('p',n.summary,'copy'));
  const actions=element('div','','actions');
  if(n.current&&!n.conflicts.length) actions.append(button('修订',()=>edit(n,[n.id]),'primary'));
  actions.append(button('查看原文',()=>run(async()=>{
    $('reader').querySelector('pre').textContent=(await api('read',{id:n.id})).markdown;
    $('reader').showModal();
  })),button('删除此版',()=>run(async()=>{
    if(!confirm('永久删除此版本？上一版可能重新生效。下次同步会向其他设备发布删除标记。')) return;
    await api('forget',{id:n.id});await load();message('此版本已从本机移除，删除标记待同步。');
  }),'danger'));
  root.append(actions);
  if(n.files.length) root.append(element('h3','本版附件'));
  for(const name of n.files) root.append(button('↓  '+name,()=>run(async()=>{
    const blob=await api('download',{id:n.id,name});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);a.download=name;a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }),'file'));
  root.append(element('h3','同名记录与版本历史 · '+siblings.length));
  for(const m of siblings) {
    const b=button('',()=>{
      view='全部版本';topic='';resetFilters();selected=m.id;render();
      $('detail').scrollTop=0;
    },'version'+(m.id===n.id?' active':''));
    const previous=m.id===n.previous||n.supersedes?.includes(m.id);
    b.append(element('small',date(m.date)+' · '+(m.source||m.id)+' · '+(previous?'本版替换':m.current?labels[m.state]:'历史版本')),
      element('div',m.summary));
    root.append(b);
  }
}
function edit(n,ids=[]) {
  parents=ids;
  $('heading').textContent=ids.length>5?'合并前五条，其余版本仍需处理':ids.length>1?'确认最终版本':n?'修订记忆':'新建记忆';
  $('topic').value=n?.topic||topic;
  $('title').value=n?.title||'';
  $('topic').readOnly=$('title').readOnly=!!n;
  $('summary').value=ids.length>1?'':n?.summary||'';
  $('editor').showModal();
}
$('form').onsubmit=e=>{
  e.preventDefault();
  run(async()=>{
    const r=await api('save',{topic:$('topic').value,title:$('title').value,summary:$('summary').value,parents});
    $('editor').close();selected=r.id;view='当前记忆';topic='';resetFilters();await load();
    message(r.status==='duplicate'?'该内容已存在。':'已保存到本机。点击同步资料库后，其他客户端即可拉取。');
  });
};
$('cancel').onclick=()=>$('editor').close();
$('close').onclick=()=>$('reader').close();
$('query').oninput=$('source').onchange=render;
$('add').onclick=()=>edit();
$('refresh').onclick=()=>run(load);
$('sync').onclick=()=>run(async()=>{
  message('正在同步…');
  const r=await api('sync');await load();
  message(r.status==='synced'?'发布 '+r.published+' 项，拉取 '+r.pulled+' 项。'+
    (r.cleanup?.failed||r.cleanup?.unsupported?'部分共享文件未清理。':''):'已有同步任务在运行，请稍后刷新。');
});
run(load);

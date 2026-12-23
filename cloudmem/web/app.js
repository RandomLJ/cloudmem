'use strict';

const $ = id => document.getElementById(id);
const [token, panel] = location.hash.slice(1).split(':');
const key = token || sessionStorage.getItem('key');
if (key) sessionStorage.setItem('key', key);
history.replaceState(null, '', '/');

const labels = {confirmed: '已确认', verified: '已验证', draft: '草稿', artifact: '产出物'};
const views = {
  '当前记忆': n => n.current,
  '待处理冲突': n => n.conflicts.length,
  '文件': n => n.files.length,
  '待同步': n => n.pending,
  '全部版本': () => true,
};
const pageSize = 50;
const shortDate = new Intl.DateTimeFormat('zh-CN', {
  month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
});
const date = s => Number.isFinite(Date.parse(s)) ? shortDate.format(new Date(s)) : '日期未知';
let state, selected, busy = false;
let view = '当前记忆', topic = '', parents = [];
let matches = [];

function element(type, text, cls = '') {
  const e = document.createElement(type);
  e.textContent = text;
  e.className = cls;
  return e;
}

function button(text, click, cls = '') {
  const b = element('button', text, cls);
  b.type = 'button';
  b.onclick = click;
  return b;
}

function message(text) {
  const area = $('preferences').open ? $('update-note') : $('editor').open ? $('error') : $('notice');
  area.hidden = !text;
  area.textContent = text;
}

async function api(action, data = {}) {
  const r = await fetch('/api', {
    method: 'POST',
    headers: {'X-CloudMem': key, 'Content-Type': 'application/json'},
    body: JSON.stringify({...data, action}),
  });
  if (r.status === 403) throw Error('请从 CloudMem 重新打开资料库。');
  if (!r.ok) throw Error((await r.json()).error);
  return action === 'download' ? r.blob() : r.json();
}

async function run(fn) {
  if (busy) return;
  busy = true;
  const controls = document.querySelectorAll('#sync, #pull, #refresh, #add, #form button, #settings, #preferences input, #preferences button:not(#check)');
  for (const control of controls) control.disabled = true;
  message('');
  try {
    await fn();
  } catch (e) {
    message(e.message);
  } finally {
    busy = false;
    for (const control of controls) control.disabled = false;
  }
}

async function load(savedId) {
  state = await api('list');
  const {items, status} = state;
  $('build').textContent = state.version;
  const source = $('source').value;
  const sources = new Set();
  const topics = new Map();
  for (const n of items) {
    if (n.source) sources.add(n.source);
    if (n.current) topics.set(n.topic, (topics.get(n.topic) || 0) + 1);
    n.search = [n.topic, n.title, n.summary, n.source, n.id, ...n.files].join(' ').toLowerCase();
  }
  state.topics = topics;
  $('source').replaceChildren(new Option('全部来源', ''));
  for (const s of sources) $('source').add(new Option(s, s));
  $('source').value = sources.has(source) ? source : '';
  $('known-topics').replaceChildren(...Array.from(topics.keys(), t => new Option(t, t)));
  $('library').textContent = state.demo ? '演示库 · 退出后清空' : state.library;
  $('mode').textContent = state.demo ? '演示数据' : '';
  $('provider').textContent = ({directory: '本地目录', webdav: 'WebDAV'})[state.provider] || state.provider;
  $('last').textContent = (status.last_sync ? '上次同步 ' + date(status.last_sync) : '尚未同步') +
    '\n待发布 ' + status.pending + (status.pending_deletions ? ' · 含删除 ' + status.pending_deletions : '');
  if (savedId) navigate('当前记忆', '', savedId);
  else render();
}

function navigate(next, group = '', id) {
  view = next;
  topic = group;
  selected = id;
  $('source').value = $('query').value = '';
  render();
}

function navButton(label, count, active, onClick) {
  const btn = button('', onClick, active ? 'active' : '');
  btn.append(element('span', label), element('b', count));
  btn.setAttribute('aria-pressed', active);
  return btn;
}

function render() {
  const {items, status, topics} = state;
  $('view').textContent = topic || view;
  $('nav').replaceChildren(...Object.entries(views).map(([v, test]) =>
    navButton(v, v === '待同步' ? status.pending : items.filter(test).length,
      !topic && view === v, () => navigate(v))));
  $('topics').replaceChildren(...Array.from(topics, ([t, count]) =>
    navButton(t, count, topic === t, () => navigate('当前记忆', t))));
  $('queue').hidden = view !== '待同步' || !status.pending_deletions;
  $('queue').textContent = '另有 ' + status.pending_deletions + ' 个删除标记。同步时会一并发布。';
  filterCards();
}

function filterCards() {
  if (!state) return;
  const terms = $('query').value.toLowerCase().trim().split(/\s+/);
  const source = $('source').value;
  matches = state.items.filter(n => views[view](n) && (!topic || topic === n.topic)
    && (!source || n.source === source) && terms.every(term => n.search.includes(term)));
  const index = Math.max(0, matches.findIndex(n => n.id === selected));
  selected = matches[index]?.id;
  $('count').textContent = matches.length + ' 条记录';
  $('cards').replaceChildren();
  $('feed').scrollTop = 0;
  appendCards(Math.max(pageSize, index + 1));
  if (matches.length) {
    show(matches[index]);
    if (index) $('cards').children[index].scrollIntoView({block: 'nearest'});
    return;
  }
  const filtered = source || terms[0];
  const empty = view === '待同步' ? '没有待发布的记录。' :
    view === '待处理冲突' ? '没有待处理的冲突。' : '当前视图没有记录。';
  $('cards').append(element('p', filtered ? '没有匹配记录。' : empty, 'empty'));
  if (filtered) $('cards').append(button('清除筛选', () => navigate(view, topic)));
  if (state.items.length) {
    $('detail').replaceChildren(button('查看全部版本', () => navigate('全部版本')));
  } else {
    $('detail').replaceChildren(element('h2', '记录第一条记忆'),
      element('p', '点击顶部的「新建记忆」，或从共享存储中仅拉取已有资料。'));
  }
}

function appendCards(count = pageSize) {
  const cards = $('cards');
  const start = cards.childElementCount;
  cards.append(...matches.slice(start, start + count).map(card));
  const remaining = matches.length - cards.childElementCount;
  $('more').hidden = !remaining;
  $('more').textContent = '显示更多 · 剩余 ' + remaining + ' 条';
}

function card(n) {
  const b = button('', () => {
    $('cards').querySelector('.active')?.classList.remove('active');
    b.classList.add('active');
    selected = n.id;
    show(n);
    if (innerWidth <= 780) $('detail').scrollIntoView();
  }, 'card' + (n.id === selected ? ' active' : ''));
  const top = element('div', '', 'row');
  const badge = n.conflicts.length ? '有冲突' : n.current ? labels[n.state] : '历史版本';
  top.append(element('small', n.topic, 'ellipsis'), element('span', badge, n.conflicts.length ? 'tag warn' : 'tag'));
  const meta = element('div', '', 'row');
  meta.append(element('small', (n.source || '未知来源') + (n.files.length ? ' · ' + n.files.length + ' 个文件' : '') +
    (n.pending ? ' · 待同步' : '')), element('small', date(n.date)));
  b.append(top, element('strong', n.title), element('p', n.summary), meta);
  return b;
}

function read(text) {
  $('reader').querySelector('pre').textContent = text;
  $('reader').showModal();
}

async function copyRecords(records) {
  const text = records.map(n => [
    n.topic + ' / ' + n.title + ' · ' + (n.current ? labels[n.state] : '历史版本'),
    n.summary, (n.source || '未知来源') + ' · ' + n.date + ' · ' + n.id + (n.pending ? ' · 待同步' : ''),
    n.files.length ? '附件：' + n.files.join('、') : '',
  ].filter(Boolean).join('\n')).join('\n\n');
  const content = (records.length > 1 ? '以下版本存在冲突，尚未裁决。\n\n' : '') + text;
  try {
    await navigator.clipboard.writeText(content);
    message('已复制内容、来源和记录 ID。');
  } catch {
    read(content);
  }
}

async function download(id, name) {
  const blob = await api('download', {id, name});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}

function versionButton(note, label, onClick) {
  const b = button('', onClick, 'version');
  b.append(element('small', label), element('div', note.summary));
  return b;
}

function show(n) {
  const root = $('detail');
  root.scrollTop = 0;
  root.replaceChildren(element('span', n.topic, 'tag'), element('h1', n.title),
    element('div', (n.source || '来源未登记') + '　·　' + new Date(n.date).toLocaleString('zh-CN') +
      '　·　' + (n.pending ? '待同步' : '已同步'), 'muted'));
  const siblings = state.items.filter(m => m.title === n.title && m.topic === n.topic);
  const conflicts = siblings.filter(m => n.conflicts.includes(m.id));
  if (conflicts.length) {
    const panel = element('div', '', 'panel');
    panel.append(element('h3', conflicts.length + ' 个有效版本 · 请确认最终内容'));
    for (const m of conflicts) {
      panel.append(element('small', m.source || m.id), element('p', m.summary));
    }
    panel.append(button(conflicts.length > 5 ? '合并前五条' : '处理冲突', () => edit(n, conflicts), 'primary'));
    root.append(panel);
  } else {
    root.append(element('p', n.summary, 'copy'));
  }

  const actions = element('div', '', 'actions');
  if (n.current && !conflicts.length) actions.append(button('修订', () => edit(n, [n]), 'primary'));
  actions.append(
    button('查看原文', () => run(async () => read((await api('read', {id: n.id})).markdown))),
    button(conflicts.length ? '复制冲突版本' : '复制交接内容', () => copyRecords(conflicts.length ? conflicts : [n])),
    button('删除此版', () => run(async () => {
      if (!confirm('永久删除此版本？上一版可能重新生效。下次同步会向其他设备发布删除标记。')) return;
      await api('forget', {id: n.id});
      await load();
      message('此版本已从本机移除，删除标记待同步。');
    }), 'danger'),
  );
  root.append(actions);
  if (n.files.length) root.append(element('h3', '本版附件'));
  for (const name of n.files) root.append(button('↓  ' + name, () => run(() => download(n.id, name)), 'file'));
  root.append(element('h3', '同名记录与版本历史 · ' + siblings.length));
  for (const m of siblings) {
    const previous = m.id === n.previous || n.supersedes?.includes(m.id);
    const label = previous ? '本版替换' : m.current ? labels[m.state] : '历史版本';
    const b = versionButton(m, [date(m.date), m.source || m.id, label].join(' · '),
      () => navigate('全部版本', '', m.id));
    b.classList.toggle('active', m.id === n.id);
    root.append(b);
  }
}

function countSummary() {
  $('length').textContent = $('summary').value.length + ' / 440';
}

function edit(n, versions = []) {
  if (busy) return;
  parents = versions.map(m => m.id);
  $('heading').textContent = parents.length > 5 ? '合并前五条，其余版本仍需处理' :
    parents.length > 1 ? '确认最终版本' : n ? '修订记忆' : '新建记忆';
  $('topic').value = n?.topic || topic;
  $('title').value = n?.title || '';
  $('topic').readOnly = $('title').readOnly = !!n;
  $('summary').value = parents.length > 1 ? '' : n?.summary || '';
  if (parents.length > 1) {
    $('choices').append(element('small', '点击一个版本填入下方，可继续修改'));
    for (const m of versions.slice(0, 5)) {
      $('choices').append(versionButton(m, m.source || m.id, () => {
        $('summary').value = m.summary;
        countSummary();
        $('summary').focus();
      }));
    }
  }
  countSummary();
  $('error').hidden = true;
  $('editor').showModal();
  $(n ? 'summary' : topic ? 'title' : 'topic').focus();
}

$('form').onsubmit = e => {
  e.preventDefault();
  run(async () => {
    const r = await api('save', {
      topic: $('topic').value, title: $('title').value, summary: $('summary').value, parents,
    });
    $('editor').close();
    await load(r.id);
    message(r.status === 'duplicate' ? '该内容已存在。' : '已保存到本机。同步后其他客户端即可拉取。');
  });
};

async function sync(pullOnly) {
  message(pullOnly ? '正在拉取…' : '正在同步…');
  const r = await api(pullOnly ? 'refresh' : 'sync');
  await load();
  if (r.status !== 'synced') return message('已有同步任务在运行，请稍后刷新。');
  const published = pullOnly ? '未发布本地变更，' : '发布 ' + r.published + ' 项，';
  const warning = r.cleanup?.failed || r.cleanup?.unsupported ? '部分共享文件未清理。' : '';
  message(published + '拉取 ' + r.pulled + ' 项。' + warning);
}

document.addEventListener('keydown', e => {
  if (e.isComposing) return;
  if ($('editor').open && (e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    $('form').requestSubmit();
  } else if (e.key === '/' && !e.ctrlKey && !e.altKey && !e.metaKey &&
             !document.querySelector('dialog[open]') && !e.target.matches('input, textarea, select')) {
    e.preventDefault();
    $('query').focus();
    $('query').select();
  }
});
$('editor').onclose = () => $('choices').replaceChildren();
$('editor').oncancel = e => { if (busy) e.preventDefault(); };
$('summary').oninput = countSummary;
$('cancel').onclick = () => $('editor').close();
$('close').onclick = () => $('reader').close();
$('query').oninput = $('source').onchange = () => { selected = null; filterCards(); };
$('more').onclick = () => appendCards();
$('add').onclick = () => edit();
$('refresh').onclick = () => run(load);
$('pull').onclick = () => run(() => sync(true));
$('sync').onclick = () => run(() => sync(false));

async function preferences() {
  const settings = await api('settings');
  $('preferences').showModal();
  $('installed').textContent = 'CloudMem ' + settings.version;
  $('release-info').hidden = true;
  $('check').disabled = settings.demo;
  $('stop').hidden = !settings.background;
  $('service').textContent = settings.background ?
    '关闭终端或浏览器后仍会运行。' + (settings.tray ? '可从系统托盘重新打开。' : '运行 cloudmem ui 可重新打开。') :
    '前台运行中。在终端按 Ctrl+C 退出。';
  for (const name of ['autostart', 'automatic']) {
    const box = $(name);
    box.parentElement.hidden = name === 'autostart' ? settings.autostart === null : !settings.supported;
    box.checked = !!settings[name];
    box.onchange = () => run(async () => {
      try {
        await api('preferences', {name, enabled: box.checked});
        message('已保存');
      } catch (error) {
        box.checked = !box.checked;
        throw error;
      }
    });
  }
  message(settings.demo ? '演示库不检查更新。' : settings.supported ?
    '更新前自动备份本库索引、配置和待同步文件。' : '可检查 GitHub 正式版。请通过原安装方式升级。');
  $('check').onclick = () => run(async () => {
    $('release-info').hidden = true;
    message('正在查询 GitHub…');
    const release = await api('check-update');
    const available = release.status === 'available';
    message(available ? '可更新至 ' + release.latest : '最新正式版为 ' + release.latest + '，无需更新。');
    $('release-link').href = release.link;
    $('release-notes').textContent = available ? release.notes : '';
    $('release-info').hidden = false;
    $('install').hidden = !(available && settings.supported);
    $('install').onclick = () => run(async () => {
      if (!confirm('更新到 ' + release.latest + ' 并重启？请先暂停其他资料库和 Agent 的写入。')) return;
      message('正在校验安装包、备份资料库并更新…');
      const result = await api('install-update', {version: release.latest});
      message(result.status === 'updated' ? '更新完成。请关闭此页，从 CloudMem 重新进入。' : '已经是最新版本。');
    });
  });
}

$('settings').onclick = () => run(preferences);
$('dismiss').onclick = () => $('preferences').close();
$('preferences').oncancel = e => { if (busy) e.preventDefault(); };
$('stop').onclick = () => run(async () => {
  if (!confirm('停止此资料库的后台服务？已保存的记录会保留。')) return;
  await api('stop');
  $('preferences').close();
  document.body.replaceChildren(element('p', '后台服务已停止。可关闭此页，需要时重新打开 CloudMem。', 'empty'));
});
run(async () => {
  await load();
  if (panel === 'settings') await preferences();
});

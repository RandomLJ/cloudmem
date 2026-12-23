'use strict';

const $ = id => document.getElementById(id);
const key = location.hash.slice(1) || sessionStorage.getItem('key');
if (key) sessionStorage.setItem('key', key);
history.replaceState(null, '', '/');

const labels = {confirmed: '已确认', verified: '已验证', draft: '草稿', artifact: '产出物'};
const kindLabels = {decision: '决策', preference: '偏好', lesson: '经验教训', progress: '进展', summary: '摘要'};
const connectCmd = 'cloudmem connect';
const views = {
  '最近工作': n => n.current,
  '知识': n => n.current && !views['关于我'](n) && (n.state === 'confirmed' || n.state === 'verified' || n.kind === 'decision' || n.kind === 'lesson'),
  '文件': n => n.files.length,
  '关于我': n => n.current && (n.kind === 'preference' || n.topic === '个人偏好'),
  '待处理冲突': n => n.conflicts.length,
  '待同步': n => n.pending,
  '全部版本': () => true,
};
const conditionalViews = new Set(['待处理冲突', '待同步']);
const pageSize = 50;
const shortDate = new Intl.DateTimeFormat('zh-CN', {
  month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
});
const date = s => Number.isFinite(Date.parse(s)) ? shortDate.format(new Date(s)) : '日期未知';
let state, selected, busy = false, currentSettings = null;
let view = '最近工作', topic = '', parents = [];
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

function setStatus(area, text, isError = false) {
  area.hidden = !text;
  area.textContent = text;
  area.classList.toggle('error', Boolean(text && isError));
  if (area !== $('error')) area.setAttribute('role', isError ? 'alert' : 'status');
}

function message(text, isError = false) {
  const area = $('review-dialog').open ? $('review-status') :
    $('preferences').open ? $('update-note') :
    $('editor').open ? $('error') : $('notice');
  setStatus(area, text, isError);
}

async function api(action, data = {}) {
  const r = await fetch('/api', {
    method: 'POST',
    headers: {'X-CloudMem': key, 'Content-Type': 'application/json'},
    body: JSON.stringify({...data, action}),
  });
  if (r.status === 403) throw Error('请运行 cloudmem ui 重新打开资料库。');
  if (!r.ok) {
    let err;
    try { err = (await r.json()).error; } catch {}
    throw Error(err || '请求失败（' + r.status + '）');
  }
  return action === 'download' ? r.blob() : r.json();
}

async function run(fn, target) {
  if (busy) return;
  busy = true;
  const controls = document.querySelectorAll(
    '#sync, #pull, #refresh, #add, #review, #paused-pill, #form button, #settings, #review-dialog button, #preferences input, #preferences button'
  );
  for (const control of controls) control.disabled = true;
  if (target) setStatus(target, '', false);
  else message('');
  try {
    await fn();
  } catch (e) {
    if (target) setStatus(target, e.message, true);
    else message(e.message, true);
  } finally {
    busy = false;
    for (const control of controls) control.disabled = false;
    if ($('preferences').open) syncPreferencesDisabled();
  }
}

function describeStorage(storage, providerFallback, demoFallback) {
  const demo = Boolean(storage?.demo ?? demoFallback);
  if (demo) {
    return {
      dot: 'local',
      title: '演示模式',
      detail: '临时演示数据，关闭后清空',
      badge: '演示数据',
      badgeClass: 'tag muted-tag',
      summary: '当前为临时演示库，内容仅用于体验，退出后会自动清空，不会写入本机资料库，也未连接外部目录或云端。',
      path: '',
      extra: '',
      localOnly: true,
    };
  }
  const provider = storage?.provider || providerFallback || 'directory';
  const auto = storage?.autosync || {status: 'none', directory: null, name: null, exists: false};
  const providerName = ({directory: '共享目录', webdav: 'WebDAV', command: '外部存储'})[provider] || provider;
  if (auto.status === 'configured') {
    const extra = storage?.manual_differs && storage?.shared_target ?
      '手动同步目标（' + providerName + '）：' + storage.shared_target : '';
    return {
      dot: 'ok',
      title: '本机 + 自动同步目录',
      detail: '已授权：' + (auto.name || auto.directory),
      detailTitle: auto.directory || '',
      badge: '已授权目录',
      badgeClass: 'tag',
      summary: '记忆保存在本机，并已授权以下本机目录用于自动同步。此状态仅表示本机目录已就绪，不代表第三方网盘客户端已完成云端上传；你仍可随时使用手动拉取或同步。',
      path: auto.directory || '',
      extra,
      localOnly: false,
    };
  }
  if (auto.status === 'missing') {
    return {
      dot: 'warn',
      title: '自动同步目录不可用',
      detail: '未找到已授权目录，暂存于本机',
      detailTitle: auto.directory || '',
      badge: '目录不存在',
      badgeClass: 'tag warn',
      summary: '当前找不到已授权的自动同步目录，新记录会先保存在本机。请确认目录挂载或路径可用后再同步。',
      path: auto.directory || '',
      extra: storage?.manual_differs && storage?.shared_target ?
        '手动同步目标（' + providerName + '）：' + storage.shared_target : '',
      localOnly: false,
    };
  }
  if (auto.status === 'invalid') {
    return {
      dot: 'warn',
      title: '自动同步配置异常',
      detail: '已回退为仅保存在本机',
      detailTitle: '',
      badge: '配置无效',
      badgeClass: 'tag warn',
      summary: '已授权自动同步目录的配置格式无效，当前记录仅保存在本机，不会自动同步到外部目录或云端。',
      path: '',
      extra: '',
      localOnly: true,
    };
  }
  if (!storage?.local_only) {
    return {
      dot: 'local',
      title: '本机 + ' + providerName,
      detail: '未开启自动同步，可手动同步',
      detailTitle: storage?.shared_target || '',
      badge: '手动同步',
      badgeClass: 'tag muted-tag',
      summary: '当前未授权自动同步目录，也未持续连接云端。点击侧边栏的「仅拉取」或「同步」时，会与已配置的' + providerName + '手动同步。',
      path: storage?.shared_target || '',
      extra: '',
      localOnly: false,
    };
  }
  return {
    dot: 'local',
    title: '仅保存在本机',
    detail: '未授权自动同步目录',
    detailTitle: '',
    badge: '仅本机',
    badgeClass: 'tag muted-tag',
    summary: '当前记忆和文件仅保存在本机，未授权自动同步目录，也未连接云端。如需跨设备同步，请先在终端授权自动同步目录，或配置手动同步位置。',
    path: '',
    extra: '',
    localOnly: true,
  };
}

function renderStorageFooter(info) {
  $('storage-dot').className = 'status-dot ' + info.dot;
  $('provider').textContent = info.title;
  $('storage-detail').textContent = info.detail;
  $('storage-detail').title = info.detailTitle || '';
}

async function load(savedId) {
  state = await api('list');
  state.candidates = Array.isArray(state.candidates) ? state.candidates : [];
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
  state.storageInfo = describeStorage(state.storage, state.provider, state.demo);
  $('source').replaceChildren(new Option('全部来源', ''));
  for (const s of sources) $('source').add(new Option(s, s));
  $('source').value = sources.has(source) ? source : '';
  $('source').hidden = sources.size < 2;
  $('known-topics').replaceChildren(...Array.from(topics.keys(), t => new Option(t, t)));
  $('library').textContent = state.demo ? '演示库 · 退出后清空' : state.library;
  $('mode').textContent = state.demo ? '演示数据' : '';
  $('mode').hidden = !state.demo;
  $('paused-pill').hidden = !state.paused;

  renderStorageFooter(state.storageInfo);
  const pendingText = '待发布 ' + status.pending + (status.pending_deletions ? ' · 含删除 ' + status.pending_deletions : '');
  $('last').textContent = (status.last_sync ? '上次同步 ' + date(status.last_sync) : '尚未同步') + '\n' + pendingText;

  if (savedId) navigate('最近工作', '', savedId);
  else render();
}

function navigate(next, group = '', id) {
  view = next;
  topic = group;
  selected = id;
  $('source').value = $('query').value = '';
  render();
}

function navButton(label, count, active, onClick, extraCls = '') {
  const cls = [active ? 'active' : '', extraCls].filter(Boolean).join(' ');
  const btn = button('', onClick, cls);
  btn.append(element('span', label), element('b', count));
  btn.setAttribute('aria-pressed', active);
  return btn;
}

function renderOverview() {
  const box = $('overview');
  box.replaceChildren();
  box.hidden = true;
  if (view !== '最近工作' || topic || $('query').value.trim() || $('source').value) return;

  const projects = new Map();
  const files = [];
  for (const n of state.items) {
    if (!n.current || views['关于我'](n)) continue;
    if (!projects.has(n.topic) && projects.size < 3) {
      projects.set(n.topic, {latest: n, sources: new Set(), fileCount: 0});
    }
    const project = projects.get(n.topic);
    if (project) {
      if (n.source) project.sources.add(n.source.replace(/\s*·.*$/, ''));
      project.fileCount += n.files.length;
      if (n.kind === 'progress' || n.kind === 'summary') project.progress ??= n;
    }
    for (const name of n.files) {
      if (files.length === 3) break;
      files.push(button(name, () => navigate('文件', '', n.id), 'chip ellipsis'));
    }
  }
  if (!projects.size) return;
  const grid = element('div', '', 'ov-projects');
  const restricted = new Set(state.privacy.local_only_projects.map(p => p.toLowerCase()));
  for (const [name, project] of projects) {
    const card = button('', () => navigate('最近工作', name), 'ov-project-card');
    const head = element('div', '', 'row ov-proj-title');
    head.append(element('strong', name));
    if (restricted.has(name.toLowerCase())) head.append(element('span', '仅本机', 'tag muted-tag'));
    const lead = project.progress || project.latest;
    const meta = [...project.sources].slice(0, 2);
    if (project.fileCount) meta.push(project.fileCount + ' 份文件');
    card.append(head, element('p', lead.summary, 'ov-proj-summary'),
                element('small', meta.join(' · ') || date(lead.date), 'ellipsis'));
    grid.append(card);
  }
  box.append(element('span', '最近在做', 'ov-label'), grid);
  if (files.length) {
    const row = element('div', '', 'row');
    row.append(element('span', '最近文件', 'ov-label'), ...files);
    box.append(row);
  }
  box.hidden = false;
}

function render() {
  const {items, status, topics} = state;
  if (conditionalViews.has(view) && !(view === '待同步' ? status.pending : items.some(views[view]))) {
    view = '最近工作';
  }
  $('view').textContent = topic || view;
  const navButtons = [];
  for (const [v, test] of Object.entries(views)) {
    const count = v === '待同步' ? status.pending : items.filter(test).length;
    if (conditionalViews.has(v) && count === 0) continue;
    const alert = v === '待处理冲突' && count > 0 ? 'has-alert' : '';
    navButtons.push(navButton(v, count, !topic && view === v, () => navigate(v), alert));
  }
  $('nav').replaceChildren(...navButtons);
  $('topics-caption').hidden = !topics.size;
  $('topics').replaceChildren(...Array.from(topics, ([t, count]) =>
    navButton(t, count, topic === t, () => navigate('最近工作', t))));
  $('queue').hidden = view !== '待同步' || !status.pending_deletions;
  $('queue').textContent = '另有 ' + status.pending_deletions + ' 个删除标记。同步时会一并发布。';
  const pendingReview = state.candidates.length;
  $('candidate-count').textContent = pendingReview;
  $('review').hidden = pendingReview === 0;
  $('review').classList.toggle('has-candidates', pendingReview > 0);
  if ($('review-dialog').open) renderCandidates();
  renderOverview();
  filterCards();
}

function renderCandidates() {
  const candidates = state?.candidates || [];
  $('review-title').textContent = '待审核旧记忆' + (candidates.length ? ' · ' + candidates.length : '');
  const list = $('review-list');
  if (!candidates.length) {
    const box = element('div', '', 'empty');
    box.append(
      element('p', '已处理完所有待审核旧记忆。'),
      element('small', '关闭窗口后，待审核入口将自动隐藏。新接入的 AI 工具会自动提炼并召回记忆，无需手动逐条审核。'),
    );
    list.replaceChildren(box);
    return;
  }
  list.replaceChildren(...candidates.map(candidateCard));
}

function candidateCard(c) {
  const item = element('div', '', 'candidate');
  const head = element('div', '', 'row');
  const tags = element('div', '', 'candidate-tags');
  tags.append(
    element('span', c.topic || '未分类', 'tag'),
    element('span', kindLabels[c.kind] || c.kind || '未分类', 'tag kind'),
    element('span', '仅本机', 'tag warn'),
  );
  head.append(tags, element('small', date(c.date)));

  const foot = element('div', '', 'row candidate-foot');
  const actions = element('div', '', 'candidate-actions');
  const discardBtn = button('丢弃', () => {
    if (busy) return;
    if (!confirm('确认丢弃本机候选「' + (c.title || c.id) + '」？仅移除本地候选，不影响已有记忆。')) return;
    run(async () => {
      await api('discard', {id: c.id});
      await load();
      setStatus($('review-status'), '已丢弃该条旧候选。', false);
    }, $('review-status'));
  }, 'danger');
  discardBtn.title = '仅移除本机候选，不影响已有记忆';

  const approveBtn = button('通过', () => {
    if (busy) return;
    if (!confirm('确认通过候选「' + (c.title || c.id) + '」？将加入你的记忆库。')) return;
    run(async () => {
      await api('approve', {id: c.id});
      await load();
      setStatus($('review-status'), '已通过并加入记忆库。', false);
    }, $('review-status'));
  }, 'primary');
  approveBtn.title = '加入记忆库并进入待同步队列';

  actions.append(discardBtn, approveBtn);
  foot.append(element('small', '来源：' + (c.source || '未知来源'), 'ellipsis'), actions);
  item.append(
    head,
    element('strong', c.title || '无标题', 'candidate-title'),
    element('p', c.summary || '', 'candidate-summary'),
    foot,
  );
  return item;
}

async function copyText(text, okText) {
  try {
    await navigator.clipboard.writeText(text);
    message(okText);
  } catch {
    read(text);
  }
}

function renderOnboarding() {
  const wrap = element('div', '', 'onboarding');
  const cmdBox = element('div', '', 'cmd-box');
  const cmdCode = element('code', connectCmd);
  cmdCode.id = 'connect-cmd';
  const copyBtn = button('复制命令', () => copyText(connectCmd, '已复制接入命令：' + connectCmd));
  copyBtn.id = 'copy-connect';
  cmdBox.append(cmdCode, copyBtn);
  wrap.append(
    element('h1', '接入常用的 AI'),
    element('p', '在终端运行命令，确认接入后重启客户端。'),
    cmdBox,
    element('p', '完成一项工作后，换 AI 打开同一项目，试着问「上次做到哪一步了？」'),
  );
  return wrap;
}

function filterCards() {
  if (!state) return;
  const terms = $('query').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const source = $('source').value;
  matches = state.items.filter(n => views[view](n) && (!topic || topic === n.topic)
    && (!source || n.source === source) && terms.every(term => n.search.includes(term)));
  const filtered = Boolean(source || terms.length);
  const showOnboarding = !state.items.length && view === '最近工作' && !topic && !filtered;
  document.querySelector('.split').classList.toggle('is-empty', showOnboarding);

  const index = Math.max(0, matches.findIndex(n => n.id === selected));
  selected = matches[index]?.id;
  $('count').textContent = matches.length + ' 条记忆';
  $('cards').replaceChildren();
  $('feed').scrollTop = 0;
  appendCards(Math.max(pageSize, index + 1));
  if (matches.length) {
    show(matches[index]);
    if (index) $('cards').children[index].scrollIntoView({block: 'nearest'});
    return;
  }
  if (showOnboarding) {
    $('detail').replaceChildren(renderOnboarding());
    return;
  }
  const empty = view === '待同步' ? '没有待发布的记录。' :
    view === '待处理冲突' ? '没有待处理的冲突。' :
    view === '关于我' ? '还没有记录个人偏好。平时对 AI 说「以后请用中文回答」等偏好会自动积累到这里。' :
    view === '知识' ? '还没有已确认的方案决定或经验总结。' :
    view === '文件' ? '还没有带文件的记忆。' : '当前视图没有记录。';
  $('cards').append(element('p', filtered ? '没有匹配的记忆。' : empty, 'empty'));
  if (filtered) {
    $('cards').append(button('清除筛选', () => {
      $('query').value = '';
      $('source').value = '';
      selected = null;
      renderOverview();
      filterCards();
    }));
  }
  if (state.items.length) {
    $('detail').replaceChildren(button('查看全部版本', () => navigate('全部版本')));
  } else {
    $('detail').replaceChildren(renderOnboarding());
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

  const meta = element('div', '', 'card-meta');
  const left = element('div', '', 'card-tags');
  left.append(element('span', n.source || '未知来源', 'source-pill'));
  if (n.files.length) left.append(element('span', n.files.length + ' 个文件', 'meta-pill'));
  if (n.pending) left.append(element('span', '待同步', 'meta-pill pending'));
  meta.append(left, element('small', date(n.date)));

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
  await copyText(content, '已复制内容、来源和记录 ID。');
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
  const head = element('div', '', 'detail-head');
  head.append(element('span', n.topic, 'tag'));
  head.append(element('span', n.source || '来源未登记', 'source-pill'));
  const syncLabel = n.pending ? '待同步' : (n.local_only || state.storageInfo.localOnly) ? '已保存（仅本机）' : '已同步';
  const metaLine = element('div', new Date(n.date).toLocaleString('zh-CN') + '　·　' + syncLabel, 'detail-meta');

  root.replaceChildren(head, element('h1', n.title), metaLine);
  const rolling = n.kind === 'progress' || n.kind === 'summary';
  const siblings = state.items.filter(m => m.topic === n.topic &&
    (m.title === n.title || (rolling && m.kind === n.kind)));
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
      if (!confirm('永久删除此版本？上一版可能重新生效。如使用共享同步，下次同步会同步此删除。')) return;
      await api('forget', {id: n.id});
      await load();
      message(n.local_only ? '已删除这条本机记忆。' : '此版本已从本机移除，删除标记待同步。');
    }), 'danger'),
  );
  root.append(actions);
  if (n.files.length) root.append(element('h3', '本版附件'));
  for (const name of n.files) root.append(button('↓  ' + name, () => run(() => download(n.id, name)), 'file'));
  root.append(element('h3', '版本历史与追溯 · ' + siblings.length));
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
  $('length').textContent = $('summary').value.length + ' / 1000';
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
    message(r.status === 'duplicate' ? '该内容已存在。' : '已保存到本机。');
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
$('query').oninput = () => { selected = null; renderOverview(); filterCards(); };
$('source').onchange = () => { selected = null; renderOverview(); filterCards(); };
$('more').onclick = () => appendCards();
$('add').onclick = () => edit();
$('review').onclick = () => {
  if (busy) return;
  setStatus($('review-status'), '', false);
  renderCandidates();
  $('review-dialog').showModal();
};
$('review-close').onclick = () => $('review-dialog').close();
$('review-dialog').oncancel = e => { if (busy) e.preventDefault(); };
$('refresh').onclick = () => run(load);
$('pull').onclick = () => run(() => sync(true));
$('sync').onclick = () => run(() => sync(false));
$('paused-pill').onclick = () => run(preferences);

function applyMemoryPrivacy(memory) {
  const paused = Boolean(memory?.paused ?? memory?.mode === 'manual');
  $('memory-state-badge').textContent = paused ? '已暂停' : '运行中';
  $('memory-state-badge').className = paused ? 'tag warn' : 'tag';
  $('memory-note').textContent = paused ?
    '自动记录与自动回忆已暂停，不会从新对话中提炼或带入记忆。恢复后会保留你之前的记忆设置。' :
    '接入后会自动提炼对话中的决定、偏好、经验与进展，并在需要时自动回忆。处理敏感内容时，可随时暂停。';
  const btn = $('memory-pause');
  btn.textContent = paused ? '恢复自动记忆' : '暂停自动记忆';
  btn.className = paused ? 'primary' : '';
  if (state) {
    state.paused = paused;
    $('paused-pill').hidden = !paused;
  }
  syncPreferencesDisabled();
}

function applyStoragePreferences(storage, demo) {
  const info = describeStorage(storage, state?.provider, demo);
  if (state) state.storageInfo = info;
  renderStorageFooter(info);
  $('storage-badge').textContent = info.badge;
  $('storage-badge').className = info.badgeClass;
  $('storage-summary').textContent = info.summary;
  $('storage-path').textContent = info.path;
  $('storage-path-box').hidden = !info.path;
  $('storage-extra').textContent = info.extra;
  $('storage-extra').hidden = !info.extra;
}

function syncPreferencesDisabled() {
  const demo = Boolean(currentSettings?.demo);
  $('check').disabled = demo;
  $('automatic').disabled = demo;
  $('memory-pause').disabled = demo;
  $('memory-demo-note').hidden = !demo;
}

$('memory-pause').onclick = () => {
  if (currentSettings?.demo) return;
  const currentlyPaused = Boolean(currentSettings?.memory?.paused);
  const nextPaused = !currentlyPaused;
  run(async () => {
    const result = await api('memory-pause', {paused: nextPaused});
    currentSettings = result;
    applyMemoryPrivacy(result.memory);
    setStatus($('memory-status'),
      nextPaused ? '已暂停自动记录与自动回忆。恢复时会保留原设置。' : '已恢复自动记忆，并保留之前的设置。',
      false);
  }, $('memory-status'));
};

async function preferences() {
  const settings = await api('settings');
  currentSettings = settings;
  setStatus($('memory-status'), '', false);
  applyMemoryPrivacy(settings.memory);
  applyStoragePreferences(settings.storage, settings.demo);
  $('preferences').showModal();
  $('installed').textContent = 'CloudMem ' + settings.version;
  $('release-info').hidden = true;
  $('stop').hidden = !settings.background;
  $('service').textContent = settings.background ?
    '后台运行中，关闭页面后可随时通过 cloudmem ui 重新打开。' :
    '前台运行中，在终端按 Ctrl+C 即可退出。';
  const box = $('automatic');
  box.parentElement.hidden = !settings.supported;
  box.checked = settings.automatic;
  box.onchange = () => {
    if (currentSettings?.demo) return;
    run(async () => {
      try {
        await api('preferences', {name: 'automatic', enabled: box.checked});
        message('已保存');
      } catch (error) {
        box.checked = !box.checked;
        throw error;
      }
    });
  };
  syncPreferencesDisabled();
  message(settings.demo ? '演示模式不检查更新。' : settings.supported ?
    '更新前会自动备份本机数据。' : '可检查正式版更新，请按原安装方式升级。');
  $('check').onclick = () => run(async () => {
    $('release-info').hidden = true;
    message('正在查询新版本…');
    const release = await api('check-update');
    const available = release.status === 'available';
    message(available ? '可更新至 ' + release.latest : '当前已是最新正式版 ' + release.latest + '。');
    $('release-link').href = release.link;
    $('release-notes').textContent = available ? release.notes : '';
    $('release-info').hidden = false;
    $('install').hidden = !(available && settings.supported);
    $('install').onclick = () => run(async () => {
      if (!confirm('更新到 ' + release.latest + ' 并重启？请先暂停其他写入操作。')) return;
      message('正在校验安装包、备份数据并更新…');
      const result = await api('install-update', {version: release.latest});
      message(result.status === 'updated' ? '更新完成。请关闭此页，运行 cloudmem ui 重新进入。' : '已经是最新版本。');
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
run(load);

'use strict';

const $ = id => document.getElementById(id);
const key = location.hash.slice(1) || sessionStorage.getItem('key');
if (key) sessionStorage.setItem('key', key);
history.replaceState(null, '', '/');

const labels = {confirmed: '已确认', verified: '已验证', draft: '草稿', artifact: '产出物'};
const kindLabels = {decision: '决策', preference: '偏好', lesson: '经验教训', progress: '进展', summary: '摘要'};
const labelsEn = {confirmed: 'Confirmed', verified: 'Verified', draft: 'Draft', artifact: 'Artifact'};
const kindLabelsEn = {decision: 'Decision', preference: 'Preference', lesson: 'Lesson learned', progress: 'Progress', summary: 'Summary'};
const viewLabelsEn = {
  '最近工作': 'Recent work',
  '知识': 'Knowledge',
  '文件': 'Files',
  '关于我': 'About me',
  '待处理冲突': 'Conflicts',
  '待同步': 'Pending sync',
  '全部版本': 'All versions',
};
const stateLabel = value => tr(labels[value] || value, labelsEn[value] || labels[value] || value);
const kindLabel = value => tr(kindLabels[value] || value, kindLabelsEn[value] || kindLabels[value] || value);
const viewLabel = value => tr(value, viewLabelsEn[value] || value);
const dateLocale = () => tr('zh-CN', 'en-US');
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
const date = s => Number.isFinite(Date.parse(s)) ?
  new Intl.DateTimeFormat(dateLocale(), {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  }).format(new Date(s)) : tr('日期未知', 'Unknown date');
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
  if (r.status === 403) throw Error(tr('请运行 cloudmem ui 重新打开资料库。', 'Run cloudmem ui to reopen the library.'));
  if (action === 'save' && r.status === 409) return {status: 'stale'};
  if (!r.ok) {
    let err;
    try { err = (await r.json()).error; } catch {}
    throw Error(err || tr('请求失败（' + r.status + '）', 'Request failed (' + r.status + ')'));
  }
  return action === 'download' ? r.blob() : r.json();
}

async function run(fn, target) {
  if (busy) return;
  busy = true;
  const controls = document.querySelectorAll(
    '#sync, #pull, #refresh, #add, #review, #paused-pill, #lang-toggle, #form button, #settings, #review-dialog button, #preferences input, #preferences button'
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
      title: tr('演示模式', 'Demo mode'),
      detail: tr('临时演示数据，关闭后清空', 'Temporary demo data, cleared on exit'),
      badge: tr('演示数据', 'Demo data'),
      badgeClass: 'tag muted-tag',
      summary: tr(
        '当前为临时演示库，内容仅用于体验，退出后会自动清空，不会写入本机资料库，也未连接外部目录或云端。',
        'This is a temporary demo library for exploration. Content is cleared automatically on exit, is not written to your local library, and is not connected to any external folder or cloud.'
      ),
      path: '',
      extra: '',
      localOnly: true,
    };
  }
  const provider = storage?.provider || providerFallback || 'directory';
  const auto = storage?.autosync || {status: 'none', directory: null, name: null, exists: false};
  const providerName = ({
    directory: tr('共享目录', 'Shared folder'),
    webdav: 'WebDAV',
    command: tr('外部存储', 'External storage'),
  })[provider] || provider;
  if (auto.status === 'configured') {
    const extra = storage?.manual_differs && storage?.shared_target ?
      tr('手动同步目标（', 'Manual sync target (') + providerName + tr('）：', '): ') + storage.shared_target : '';
    return {
      dot: 'ok',
      title: tr('本机 + 自动同步目录', 'Local + auto-sync folder'),
      detail: tr('已授权：', 'Authorized: ') + (auto.name || auto.directory),
      detailTitle: auto.directory || '',
      badge: tr('已授权目录', 'Authorized folder'),
      badgeClass: 'tag',
      summary: tr(
        '记忆保存在本机，并已授权以下本机目录用于自动同步。此状态仅表示本机目录已就绪，不代表第三方网盘客户端已完成云端上传；你仍可随时使用手动拉取或同步。',
        'Memories are saved locally, and the local folder below is authorized for auto-sync. This status only means the local folder is ready, not that a third-party cloud client has uploaded it; you can still use manual pull or sync at any time.'
      ),
      path: auto.directory || '',
      extra,
      localOnly: false,
    };
  }
  if (auto.status === 'missing') {
    return {
      dot: 'warn',
      title: tr('自动同步目录不可用', 'Auto-sync folder unavailable'),
      detail: tr('未找到已授权目录，暂存于本机', 'Authorized folder not found; saved locally for now'),
      detailTitle: auto.directory || '',
      badge: tr('目录不存在', 'Folder missing'),
      badgeClass: 'tag warn',
      summary: tr(
        '当前找不到已授权的自动同步目录，新记录会先保存在本机。请确认目录挂载或路径可用后再同步。',
        'The authorized auto-sync folder cannot be found right now, so new records are saved locally first. Make sure the folder is mounted or the path is available before syncing.'
      ),
      path: auto.directory || '',
      extra: storage?.manual_differs && storage?.shared_target ?
        tr('手动同步目标（', 'Manual sync target (') + providerName + tr('）：', '): ') + storage.shared_target : '',
      localOnly: false,
    };
  }
  if (auto.status === 'invalid') {
    return {
      dot: 'warn',
      title: tr('自动同步配置异常', 'Invalid auto-sync configuration'),
      detail: tr('已回退为仅保存在本机', 'Falling back to local-only storage'),
      detailTitle: '',
      badge: tr('配置无效', 'Invalid configuration'),
      badgeClass: 'tag warn',
      summary: tr(
        '已授权自动同步目录的配置格式无效，当前记录仅保存在本机，不会自动同步到外部目录或云端。',
        'The configuration for the authorized auto-sync folder is invalid. Records are currently saved only on this device and will not auto-sync to an external folder or the cloud.'
      ),
      path: '',
      extra: '',
      localOnly: true,
    };
  }
  if (!storage?.local_only) {
    return {
      dot: 'local',
      title: tr('本机 + ', 'Local + ') + providerName,
      detail: tr('未开启自动同步，可手动同步', 'Auto-sync is off; manual sync is available'),
      detailTitle: storage?.shared_target || '',
      badge: tr('手动同步', 'Manual sync'),
      badgeClass: 'tag muted-tag',
      summary: tr(
        '当前未授权自动同步目录，也未持续连接云端。点击侧边栏的「仅拉取」或「同步」时，会与已配置的' + providerName + '手动同步。',
        'No auto-sync folder is authorized and there is no persistent cloud connection. Clicking “Pull only” or “Sync” in the sidebar manually syncs with the configured ' + providerName + '.'
      ),
      path: storage?.shared_target || '',
      extra: '',
      localOnly: false,
    };
  }
  return {
    dot: 'local',
    title: tr('仅保存在本机', 'Local only'),
    detail: tr('未授权自动同步目录', 'No auto-sync folder authorized'),
    detailTitle: '',
    badge: tr('仅本机', 'Local only'),
    badgeClass: 'tag muted-tag',
    summary: tr(
      '当前记忆和文件仅保存在本机，未授权自动同步目录，也未连接云端。如需跨设备同步，请先在终端授权自动同步目录，或配置手动同步位置。',
      'Memories and files are currently saved only on this device. No auto-sync folder is authorized and no cloud connection is active. For cross-device sync, authorize an auto-sync folder in the terminal or configure a manual sync location first.'
    ),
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

function updateFooterChrome() {
  if (!state) return;
  const {status} = state;
  const pendingText = tr(
    '待发布 ' + status.pending + (status.pending_deletions ? ' · 含删除 ' + status.pending_deletions : ''),
    status.pending + ' pending' + (status.pending_deletions ?
      ' · incl. ' + status.pending_deletions + ' deletion' + (status.pending_deletions === 1 ? '' : 's') : '')
  );
  $('last').textContent = (status.last_sync ?
    tr('上次同步 ', 'Last sync ') + date(status.last_sync) : tr('尚未同步', 'Not synced yet')) + '\n' + pendingText;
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
    n.search = [n.topic, n.original_topic, n.title, n.summary, n.source, n.id, ...n.files].join(' ').toLowerCase();
  }
  state.topics = topics;
  state.storageInfo = describeStorage(state.storage, state.provider, state.demo);
  $('source').replaceChildren(new Option(tr('全部来源', 'All sources'), ''));
  for (const s of sources) $('source').add(new Option(s, s));
  $('source').value = sources.has(source) ? source : '';
  $('source').hidden = sources.size < 2;
  $('known-topics').replaceChildren(...Array.from(topics.keys(), t => new Option(t, t)));
  $('library').textContent = state.demo ? tr('演示库 · 退出后清空', 'Demo library · cleared on exit') : state.library;
  $('mode').textContent = state.demo ? tr('演示数据', 'Demo data') : '';
  $('mode').hidden = !state.demo;
  $('paused-pill').hidden = !state.paused;

  renderStorageFooter(state.storageInfo);
  updateFooterChrome();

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

function compareOverviewByDateDesc(a, b) {
  const ta = Date.parse(a?.date);
  const tb = Date.parse(b?.date);
  const va = Number.isFinite(ta) ? ta : -Infinity;
  const vb = Number.isFinite(tb) ? tb : -Infinity;
  return vb - va;
}

function localOnlyProjects() {
  const list = state?.privacy?.local_only_projects ?? state?.local_only_projects ?? [];
  return Array.isArray(list) ? list : [];
}

function isProjectLocalOnly(name) {
  if (!name) return false;
  const target = String(name).toLowerCase();
  return localOnlyProjects().some(p => String(p).toLowerCase() === target);
}

function normalizeOverviewSource(source) {
  return source ? String(source).replace(/\s*·.*$/, '').trim() : '';
}

function summarizeProjectOverview(name) {
  const all = state.items.filter(n => n.topic === name).sort(compareOverviewByDateDesc);
  const current = all.filter(n => n.current);
  const hasConflict = n => Array.isArray(n.conflicts) && n.conflicts.length > 0;
  const conflicts = all.filter(hasConflict);
  const currentConflicts = current.filter(hasConflict);
  const handoff = current.filter(n => !hasConflict(n));
  const drafts = handoff.filter(n => n.state === 'draft');
  const knowledge = all.filter(views['知识']);
  const decisions = current.filter(n => n.kind === 'decision');
  const fileRecords = all.filter(views['文件']);
  const uniqueFiles = new Set();
  for (const n of fileRecords) {
    for (const fileName of (Array.isArray(n.files) ? n.files : [])) uniqueFiles.add(fileName);
  }
  const pending = all.filter(views['待同步']);

  const sourceMap = new Map();
  for (const n of (current.length ? current : all)) {
    const shortName = normalizeOverviewSource(n.source);
    if (!shortName) continue;
    if (!sourceMap.has(shortName)) sourceMap.set(shortName, new Set());
    sourceMap.get(shortName).add(n.source);
  }
  const sources = Array.from(sourceMap, ([label, rawSet]) => ({label, raw: [...rawSet]}));

  const progressLead =
    handoff.find(n => n.kind === 'progress') ||
    handoff.find(n => n.kind === 'summary') ||
    handoff[0] ||
    null;

  return {
    name,
    all,
    current,
    conflicts,
    currentConflicts,
    handoff,
    drafts,
    knowledge,
    decisions,
    fileRecords,
    fileCount: uniqueFiles.size,
    pending,
    sources,
    progressLead,
    localOnly: isProjectLocalOnly(name),
  };
}

function buildProjectHandoff(summary) {
  const records = summary.handoff;
  const lines = [tr('# 项目交接：', '# Project handoff: ') + summary.name];
  const draftCount = summary.drafts.length;
  const countLine = tr(
    '有效记录：' + records.length + ' 条（仅包含当前无冲突记录' +
      (draftCount ? '，含 ' + draftCount + ' 条未确认草稿' : '') + '）',
    'Records: ' + records.length + ' current non-conflicting' +
      (draftCount ? ' (includes ' + draftCount + ' unconfirmed draft' + (draftCount === 1 ? '' : 's') + ')' : '')
  );
  lines.push(countLine);

  if (summary.currentConflicts.length) {
    lines.push(tr(
      '提示：已排除 ' + summary.currentConflicts.length + ' 条存在冲突的当前记录，请先在 CloudMem 中解决冲突。',
      'Note: Excluded ' + summary.currentConflicts.length + ' conflicting current record' +
        (summary.currentConflicts.length === 1 ? '' : 's') + '; resolve conflicts in CloudMem first.'
    ));
  }
  if (summary.localOnly) {
    lines.push(tr('隐私：此项目仅保存在本机。', 'Privacy: This project is kept local only.'));
  }

  const handoffSources = [];
  const seenSources = new Set();
  for (const n of records) {
    if (!n.source || seenSources.has(n.source)) continue;
    seenSources.add(n.source);
    handoffSources.push(n.source);
  }
  if (handoffSources.length) {
    lines.push(tr('来源：', 'Sources: ') + handoffSources.join(tr('、', ', ')));
  }

  const sections = [
    {
      title: tr('进展与摘要', 'Progress & summaries'),
      items: records.filter(n => n.kind === 'progress' || n.kind === 'summary'),
    },
    {
      title: tr('决策', 'Decisions'),
      items: records.filter(n => n.kind === 'decision'),
    },
    {
      title: tr('经验教训', 'Lessons learned'),
      items: records.filter(n => n.kind === 'lesson'),
    },
    {
      title: tr('偏好', 'Preferences'),
      items: records.filter(n => n.kind === 'preference'),
    },
    {
      title: tr('其他当前记录', 'Other current records'),
      items: records.filter(n => !['progress', 'summary', 'decision', 'lesson', 'preference'].includes(n.kind)),
    },
  ];

  for (const section of sections) {
    if (!section.items.length) continue;
    lines.push('', '## ' + section.title);
    for (const n of section.items) {
      const draftPrefix = n.state === 'draft' ? tr('[草稿·未确认] ', '[DRAFT · unconfirmed] ') : '';
      const meta = [
        n.state ? stateLabel(n.state) : '',
        n.kind ? kindLabel(n.kind) : '',
        n.source || '',
        n.date || '',
        n.id || '',
        n.pending ? tr('待同步', 'Pending sync') : '',
      ].filter(Boolean).join(' · ');
      lines.push('- ' + draftPrefix + (n.title || n.id || summary.name) + (meta ? ' (' + meta + ')' : ''));
      if (n.summary) {
        for (const part of String(n.summary).split('\n')) {
          lines.push('  ' + part);
        }
      }
      if (Array.isArray(n.files) && n.files.length) {
        lines.push('  ' + tr('附件：', 'Attachments: ') + n.files.join(tr('、', ', ')));
      }
    }
  }
  return lines.join('\n');
}

function projectStatButton(label, count, active, onClick, extraCls = '', title = '') {
  const cls = ['ov-stat', active ? 'active' : '', extraCls].filter(Boolean).join(' ');
  const btn = button('', onClick, cls);
  btn.append(element('span', label), element('b', count));
  btn.setAttribute('aria-pressed', String(Boolean(active)));
  if (title) btn.title = title;
  return btn;
}

function renderProjectOverview(box, name) {
  const summary = summarizeProjectOverview(name);
  if (!summary.all.length) return;

  const header = element('div', '', 'ov-proj-header');

  // Top row: project identity, privacy/draft badges, sources, and actions
  const top = element('div', '', 'ov-proj-top');
  const identity = element('div', '', 'ov-proj-identity');
  identity.append(element('strong', name, 'ov-proj-name'));
  if (summary.localOnly) {
    identity.append(element('span', tr('仅本机', 'Local only'), 'tag muted-tag'));
  }
  if (summary.drafts.length) {
    identity.append(element('span', tr(
      summary.drafts.length + ' 条草稿',
      summary.drafts.length + (summary.drafts.length === 1 ? ' draft' : ' drafts')
    ), 'tag ov-draft-tag'));
  }
  if (summary.sources.length) {
    const sourceRow = element('div', '', 'ov-proj-sources');
    sourceRow.append(element('span', tr('来源', 'Sources'), 'ov-meta-label'));
    const maxVisible = 4;
    for (const s of summary.sources.slice(0, maxVisible)) {
      const pill = element('span', s.label, 'source-pill');
      pill.title = s.raw.join(' / ');
      sourceRow.append(pill);
    }
    if (summary.sources.length > maxVisible) {
      const extra = summary.sources.slice(maxVisible);
      const more = element('span', '+' + extra.length, 'source-pill');
      more.title = extra.map(s => s.label).join(tr('、', ', '));
      sourceRow.append(more);
    }
    identity.append(sourceRow);
  }

  const actions = element('div', '', 'ov-proj-actions');
  const privacyBtn = button(
    summary.localOnly ? tr('允许同步', 'Allow sync') : tr('设为仅本机', 'Keep local only'),
    () => {
      if (busy) return;
      return projectPrivacy(name, !summary.localOnly);
    },
    'ov-btn ov-privacy-btn' + (summary.localOnly ? ' is-local' : '')
  );
  privacyBtn.setAttribute('aria-pressed', String(summary.localOnly));
  privacyBtn.dataset.projectPrivacy = name;
  privacyBtn.title = summary.localOnly ?
    tr('当前项目仅保存在本机，点击恢复参与同步', 'This project stays local only. Click to allow syncing.') :
    tr('将此项目设为仅保存在本机，不参与共享同步', 'Keep this project on this device only and exclude it from shared sync.');

  const handoffBtn = button(
    tr('复制交接', 'Copy handoff'),
    () => {
      if (!summary.handoff.length) return;
      const draftPart = summary.drafts.length ? tr(
        '，含 ' + summary.drafts.length + ' 条草稿',
        ', incl. ' + summary.drafts.length + ' draft' + (summary.drafts.length === 1 ? '' : 's')
      ) : '';
      const conflictPart = summary.currentConflicts.length ? tr(
        '，已排除 ' + summary.currentConflicts.length + ' 条冲突记录',
        ', excluded ' + summary.currentConflicts.length + ' conflicting'
      ) : '';
      copyText(
        buildProjectHandoff(summary),
        tr(
          '已复制「' + name + '」交接内容（' + summary.handoff.length + ' 条当前无冲突记录' + draftPart + conflictPart + '）。',
          'Copied handoff for “' + name + '” (' + summary.handoff.length + ' current non-conflicting record' +
            (summary.handoff.length === 1 ? '' : 's') + draftPart + conflictPart + ').'
        )
      );
    },
    'ov-btn ov-handoff-btn primary'
  );
  handoffBtn.disabled = !summary.handoff.length;
  handoffBtn.title = summary.handoff.length ?
    tr(
      '复制当前无冲突记录作为交接内容（自动标记草稿，跳过冲突项）',
      'Copy current non-conflicting records as a handoff (flags drafts, excludes conflicts)'
    ) :
    tr('暂无可复制的当前无冲突记录', 'No current non-conflicting records available to copy');

  actions.append(privacyBtn, handoffBtn);
  if (!state.demo && !['个人偏好', '随记'].includes(name)) {
    actions.append(button(tr('整理项目', 'Organize'), () => organizeProject(name), 'ov-btn'));
  }
  top.append(identity, actions);

  // Latest progress snippet
  let progressEl;
  const lead = summary.progressLead;
  if (lead) {
    const leadHasConflict = Array.isArray(lead.conflicts) && lead.conflicts.length > 0;
    progressEl = button('', () => navigate(leadHasConflict ? '待处理冲突' : '最近工作', name, lead.id), 'ov-progress');
    const pHead = element('div', '', 'ov-progress-head');
    const eyebrow = lead.kind === 'progress' ? tr('最新进展', 'Latest progress') :
      lead.kind === 'summary' ? tr('最新摘要', 'Latest summary') : tr('最近更新', 'Latest update');
    pHead.append(element('span', eyebrow, 'ov-progress-label'));
    if (lead.title) pHead.append(element('span', lead.title, 'ov-progress-title'));
    if (leadHasConflict) {
      pHead.append(element('span', tr('有冲突', 'Has conflicts'), 'tag warn'));
    } else if (lead.state === 'draft') {
      pHead.append(element('span', tr('草稿', 'Draft'), 'tag ov-draft-tag'));
    }
    pHead.append(element('small', date(lead.date), 'ov-progress-date'));
    progressEl.append(pHead);
    if (lead.summary) progressEl.append(element('p', lead.summary, 'ov-progress-summary'));
    progressEl.title = tr('点击定位到这条记录', 'Click to jump to this record');
  } else {
    progressEl = element('div', tr('暂无当前有效进展记录，可查看历史时间线。', 'No current progress record yet; check the timeline for history.'), 'ov-progress is-empty');
  }

  // Clickable project counts bar
  const stats = element('div', '', 'ov-stats');
  stats.setAttribute('role', 'group');
  stats.setAttribute('aria-label', tr('项目快捷筛选', 'Project quick filters'));

  stats.append(
    projectStatButton(
      tr('当前记忆', 'Current'),
      summary.current.length,
      view === '最近工作',
      () => navigate('最近工作', name),
      '',
      tr('查看此项目的当前有效记录', 'View current active records in this project')
    ),
    projectStatButton(
      tr('决策与知识', 'Decisions & knowledge'),
      summary.knowledge.length,
      view === '知识',
      () => navigate('知识', name),
      '',
      tr(
        '查看已确认决策、经验与知识（其中 ' + summary.decisions.length + ' 条决策）',
        'View confirmed decisions, lessons & knowledge (' + summary.decisions.length +
          ' decision' + (summary.decisions.length === 1 ? '' : 's') + ')'
      )
    ),
    projectStatButton(
      tr('文件', 'Files'),
      summary.fileCount,
      view === '文件',
      () => navigate('文件', name),
      '',
      summary.fileRecords.length ?
        tr(
          '查看带文件的记忆（共 ' + summary.fileRecords.length + ' 条记录）',
          'View memories with files (' + summary.fileRecords.length + ' record' +
            (summary.fileRecords.length === 1 ? '' : 's') + ')'
        ) :
        tr('此项目暂无附件文件', 'No attached files in this project')
    ),
    projectStatButton(
      tr('历史时间线', 'Timeline'),
      summary.all.length,
      view === '全部版本',
      () => navigate('全部版本', name),
      '',
      tr('查看此项目的全部历史版本与演变', 'View all historical versions in this project')
    ),
  );

  if (summary.conflicts.length) {
    stats.append(projectStatButton(
      tr('冲突', 'Conflicts'),
      summary.conflicts.length,
      view === '待处理冲突',
      () => navigate('待处理冲突', name),
      'ov-stat-warn',
      tr('查看此项目待处理的冲突记录', 'View conflicting records in this project')
    ));
  }
  if (summary.pending.length) {
    stats.append(projectStatButton(
      tr('待同步', 'Pending sync'),
      summary.pending.length,
      view === '待同步',
      () => navigate('待同步', name),
      '',
      tr('查看此项目待同步的记录', 'View records waiting to sync in this project')
    ));
  }

  header.append(top, progressEl, stats);
  box.append(header);
  box.classList.add('is-project');
  box.setAttribute('aria-label', tr('项目概览：' + name, 'Project overview: ' + name));
  box.hidden = false;
}

function renderOverview() {
  const box = $('overview');
  box.replaceChildren();
  box.hidden = true;
  box.classList.remove('is-project');
  if (topic) {
    renderProjectOverview(box, topic);
    return;
  }
  box.setAttribute('aria-label', tr('工作概览', 'Work overview'));
  if (view !== '最近工作' || $('query').value.trim() || $('source').value) return;

  const projects = new Map();
  const files = [];
  for (const n of state.items) {
    if (!n.current || views['关于我'](n)) continue;
    if (!projects.has(n.topic) && projects.size < 3) {
      projects.set(n.topic, {latest: n, sources: new Set(), fileCount: 0});
    }
    const project = projects.get(n.topic);
    if (project) {
      if (n.source) project.sources.add(normalizeOverviewSource(n.source));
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
  for (const [name, project] of projects) {
    const card = button('', () => navigate('最近工作', name), 'ov-project-card');
    const head = element('div', '', 'row ov-proj-title');
    head.append(element('strong', name));
    if (isProjectLocalOnly(name)) head.append(element('span', tr('仅本机', 'Local only'), 'tag muted-tag'));
    const lead = project.progress || project.latest;
    const meta = [...project.sources].slice(0, 2);
    if (project.fileCount) meta.push(tr(
      project.fileCount + ' 份文件',
      project.fileCount + (project.fileCount === 1 ? ' file' : ' files')
    ));
    card.append(head, element('p', lead.summary, 'ov-proj-summary'),
                element('small', meta.join(' · ') || date(lead.date), 'ellipsis'));
    grid.append(card);
  }
  box.append(element('span', tr('最近在做', 'Recent work'), 'ov-label'), grid);
  if (files.length) {
    const row = element('div', '', 'row');
    row.append(element('span', tr('最近文件', 'Recent files'), 'ov-label'), ...files);
    box.append(row);
  }
  box.hidden = false;
}

function render() {
  const {items, status, topics} = state;
  if (conditionalViews.has(view) && !(view === '待同步' ? status.pending : items.some(views[view]))) {
    view = '最近工作';
  }
  $('view').textContent = topic || viewLabel(view);
  const navButtons = [];
  for (const [v, test] of Object.entries(views)) {
    const count = v === '待同步' ? status.pending : items.filter(test).length;
    if (conditionalViews.has(v) && count === 0) continue;
    const alert = v === '待处理冲突' && count > 0 ? 'has-alert' : '';
    navButtons.push(navButton(viewLabel(v), count, !topic && view === v, () => navigate(v), alert));
  }
  $('nav').replaceChildren(...navButtons);
  $('topics-caption').hidden = !topics.size;
  $('topics').replaceChildren(...Array.from(topics, ([t, count]) =>
    navButton(t, count, topic === t, () => navigate('最近工作', t))));
  $('queue').hidden = view !== '待同步' || !status.pending_deletions;
  $('queue').textContent = tr(
    '另有 ' + status.pending_deletions + ' 个删除标记。同步时会一并发布。',
    status.pending_deletions + ' deletion marker' + (status.pending_deletions === 1 ? '' : 's') + ' will also be published when you sync.'
  );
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
  $('review-title').textContent = tr('待审核旧记忆', 'Old memories to review') + (candidates.length ? ' · ' + candidates.length : '');
  const list = $('review-list');
  if (!candidates.length) {
    const box = element('div', '', 'empty');
    box.append(
      element('p', tr('已处理完所有待审核旧记忆。', 'All old memories awaiting review have been handled.')),
      element('small', tr(
        '关闭窗口后，待审核入口将自动隐藏。新接入的 AI 工具会自动提炼并召回记忆，无需手动逐条审核。',
        'After you close this window, the review button hides automatically. Newly connected AI tools will extract and recall memories automatically—no manual review needed.'
      )),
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
    element('span', c.topic || tr('未分类', 'Uncategorized'), 'tag'),
    element('span', kindLabel(c.kind) || tr('未分类', 'Uncategorized'), 'tag kind'),
    element('span', tr('仅本机', 'Local only'), 'tag warn'),
  );
  head.append(tags, element('small', date(c.date)));

  const foot = element('div', '', 'row candidate-foot');
  const actions = element('div', '', 'candidate-actions');
  const discardBtn = button(tr('丢弃', 'Discard'), () => {
    if (busy) return;
    if (!confirm(tr(
      '确认丢弃本机候选「' + (c.title || c.id) + '」？仅移除本地候选，不影响已有记忆。',
      'Discard local candidate “' + (c.title || c.id) + '”? Only the local candidate is removed; existing memories are unaffected.'
    ))) return;
    run(async () => {
      await api('discard', {id: c.id});
      await load();
      setStatus($('review-status'), tr('已丢弃该条旧候选。', 'Old candidate discarded.'), false);
    }, $('review-status'));
  }, 'danger');
  discardBtn.title = tr('仅移除本机候选，不影响已有记忆', 'Remove only the local candidate; existing memories stay unchanged');

  const approveBtn = button(tr('通过', 'Approve'), () => {
    if (busy) return;
    if (!confirm(tr(
      '确认通过候选「' + (c.title || c.id) + '」？将加入你的记忆库。',
      'Approve candidate “' + (c.title || c.id) + '”? It will be added to your memory library.'
    ))) return;
    run(async () => {
      await api('approve', {id: c.id});
      await load();
      setStatus($('review-status'), tr('已通过并加入记忆库。', 'Approved and added to the library.'), false);
    }, $('review-status'));
  }, 'primary');
  approveBtn.title = tr('加入记忆库并进入待同步队列', 'Add to the library and queue for sync');

  actions.append(discardBtn, approveBtn);
  foot.append(element('small', tr('来源：', 'Source: ') + (c.source || tr('未知来源', 'Unknown source')), 'ellipsis'), actions);
  item.append(
    head,
    element('strong', c.title || tr('无标题', 'Untitled'), 'candidate-title'),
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
  const copyBtn = button(tr('复制命令', 'Copy command'), () => copyText(
    connectCmd,
    tr('已复制接入命令：', 'Copied connect command: ') + connectCmd
  ));
  copyBtn.id = 'copy-connect';
  cmdBox.append(cmdCode, copyBtn);
  const terminal = element('details');
  terminal.append(element('summary', tr('用终端接入', 'Connect from a terminal')), cmdBox);
  const choices = element('div', '', 'quick-setup');
  choices.append(button(tr('接入 AI 助手', 'Connect an assistant'), () => openClients(), 'primary'));
  if (!state.demo) showQuickSetup(choices);
  wrap.append(
    element('h1', tr('从一个助手开始', 'Start with one assistant')),
    choices,
    element('p', tr(
      '接入后重启助手，说「用 CloudMem 记住，周六 9:40 到场」。新开对话或换 AI，问「查 CloudMem，我几点到？」',
      'Restart the connected assistant. Say “Use CloudMem to remember I arrive Saturday at 9:40.” In a new chat or another assistant, ask “Check CloudMem. When do I arrive?”'
    )),
    terminal,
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
  $('count').textContent = tr(
    matches.length + ' 条记忆',
    matches.length + (matches.length === 1 ? ' memory' : ' memories')
  );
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
  const empty = view === '待同步' ? tr('没有待发布的记录。', 'No records are waiting to be published.') :
    view === '待处理冲突' ? tr('没有待处理的冲突。', 'No conflicts need attention.') :
    view === '关于我' ? tr(
      '还没有记录个人偏好。平时对 AI 说「以后请用中文回答」等偏好会自动积累到这里。',
      'No personal preferences have been recorded yet. Preferences you tell an AI, such as “Please answer in English from now on,” will accumulate here automatically.'
    ) :
    view === '知识' ? tr('还没有已确认的方案决定或经验总结。', 'No confirmed decisions or lessons learned yet.') :
    view === '文件' ? tr('还没有带文件的记忆。', 'No memories with files yet.') : tr('当前视图没有记录。', 'No records in this view.');
  $('cards').append(element('p', filtered ? tr('没有匹配的记忆。', 'No matching memories.') : empty, 'empty'));
  if (filtered) {
    $('cards').append(button(tr('清除筛选', 'Clear filters'), () => {
      $('query').value = '';
      $('source').value = '';
      selected = null;
      renderOverview();
      filterCards();
    }));
  }
  if (state.items.length) {
    $('detail').replaceChildren(button(tr('查看全部版本', 'View all versions'), () => navigate('全部版本')));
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
  $('more').textContent = tr('显示更多 · 剩余 ' + remaining + ' 条', 'Show more · ' + remaining + ' remaining');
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
  const badge = n.conflicts.length ? tr('有冲突', 'Has conflicts') :
    n.current ? stateLabel(n.state) : tr('历史版本', 'Previous version');
  top.append(element('small', n.topic, 'ellipsis'), element('span', badge, n.conflicts.length ? 'tag warn' : 'tag'));

  const meta = element('div', '', 'card-meta');
  const left = element('div', '', 'card-tags');
  left.append(element('span', n.source || tr('未知来源', 'Unknown source'), 'source-pill'));
  if (n.files.length) left.append(element('span', tr(
    n.files.length + ' 个文件',
    n.files.length + (n.files.length === 1 ? ' file' : ' files')
  ), 'meta-pill'));
  if (n.pending) left.append(element('span', tr('待同步', 'Pending sync'), 'meta-pill pending'));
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
    n.topic + ' / ' + n.title + ' · ' + (n.current ? stateLabel(n.state) : tr('历史版本', 'Previous version')),
    n.summary, (n.source || tr('未知来源', 'Unknown source')) + ' · ' + n.date + ' · ' + n.id +
      (n.pending ? ' · ' + tr('待同步', 'Pending sync') : ''),
    n.files.length ? tr('附件：', 'Attachments: ') + n.files.join(tr('、', ', ')) : '',
  ].filter(Boolean).join('\n')).join('\n\n');
  const content = (records.length > 1 ?
    tr('以下版本存在冲突，尚未裁决。\n\n', 'The following versions conflict and have not been resolved.\n\n') : '') + text;
  await copyText(content, tr('已复制内容、来源和记录 ID。', 'Copied content, sources, and record IDs.'));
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
  head.append(element('span', n.source || tr('来源未登记', 'Source not registered'), 'source-pill'));
  const syncLabel = n.pending ? tr('待同步', 'Pending sync') :
    (n.local_only || state.storageInfo.localOnly) ? tr('已保存（仅本机）', 'Saved (local only)') : tr('已同步', 'Synced');
  const metaLine = element('div', new Date(n.date).toLocaleString(dateLocale()) + tr('　·　', ' · ') + syncLabel, 'detail-meta');

  root.replaceChildren(head, element('h1', n.title), metaLine);
  const rolling = n.kind === 'progress' || n.kind === 'summary';
  const siblings = state.items.filter(m => m.topic === n.topic &&
    (m.title === n.title || (rolling && m.kind === n.kind)));
  const conflicts = siblings.filter(m => n.conflicts.includes(m.id));
  if (conflicts.length) {
    const panel = element('div', '', 'panel');
    panel.append(element('h3', tr(
      conflicts.length + ' 个有效版本 · 请确认最终内容',
      conflicts.length + ' active version' + (conflicts.length === 1 ? '' : 's') + ' · Confirm the final content'
    )));
    for (const m of conflicts) {
      panel.append(element('small', m.source || m.id), element('p', m.summary));
    }
    panel.append(button(
      conflicts.length > 5 ? tr('合并前五条', 'Merge first five') : tr('处理冲突', 'Resolve conflicts'),
      () => edit(n, conflicts), 'primary'
    ));
    root.append(panel);
  } else {
    root.append(element('p', n.summary, 'copy'));
  }

  const actions = element('div', '', 'actions');
  if (n.current && !conflicts.length) actions.append(button(tr('修订', 'Edit'), () => edit(n, [n]), 'primary'));
  actions.append(
    button(tr('查看原文', 'View source'), () => run(async () => read((await api('read', {id: n.id})).markdown))),
    button(
      conflicts.length ? tr('复制冲突版本', 'Copy conflicting versions') : tr('复制交接内容', 'Copy handoff'),
      () => copyRecords(conflicts.length ? conflicts : [n])
    ),
    button(tr('删除此版', 'Delete version'), () => run(async () => {
      if (!confirm(tr(
        '永久删除此版本？上一版可能重新生效。如使用共享同步，下次同步会同步此删除。',
        'Permanently delete this version? The previous version may become active again. With shared sync, this deletion will sync next time.'
      ))) return;
      await api('forget', {id: n.id});
      await load();
      message(n.local_only ?
        tr('已删除这条本机记忆。', 'This local memory has been deleted.') :
        tr('此版本已从本机移除，删除标记待同步。', 'This version was removed locally; the deletion will be synced.'));
    }), 'danger'),
  );
  root.append(actions);
  if (n.files.length) root.append(element('h3', tr('本版附件', 'Attachments in this version')));
  for (const name of n.files) root.append(button('↓  ' + name, () => run(() => download(n.id, name)), 'file'));
  if (siblings.length === 1) return;
  const history = element('details', '', 'history');
  history.append(element('summary', tr('版本历史 · ', 'Version history · ') + siblings.length));
  root.append(history);
  for (const m of siblings) {
    const previous = m.id === n.previous || n.supersedes?.includes(m.id);
    const label = previous ? tr('本版替换', 'Replaced by this version') :
      m.current ? stateLabel(m.state) : tr('历史版本', 'Previous version');
    const b = versionButton(m, [date(m.date), m.source || m.id, label].join(' · '),
      () => navigate('全部版本', '', m.id));
    b.classList.toggle('active', m.id === n.id);
    history.append(b);
  }
}

function countSummary() {
  $('length').textContent = $('summary').value.length + ' / 1000';
}

let editorVersions = [];

function editorHeading(existing = $('topic').readOnly) {
  return parents.length > 5 ? tr('合并前五条，其余版本仍需处理', 'Merging first five; the remaining versions still need attention') :
    parents.length > 1 ? tr('确认最终版本', 'Confirm final version') :
    existing ? tr('修订记忆', 'Edit memory') : tr('新建记忆', 'New memory');
}

function renderChoices() {
  if ($('choices').querySelector('.review-latest')) return;
  $('choices').replaceChildren();
  if (parents.length <= 1) return;
  $('choices').append(element('small', tr('点击一个版本填入下方，可继续修改', 'Click a version to fill in the content below, then keep editing')));
  for (const m of editorVersions.slice(0, 5)) {
    $('choices').append(versionButton(m, m.source || m.id, () => {
      $('summary').value = m.summary;
      countSummary();
      $('summary').focus();
    }));
  }
}

async function reviewLatest() {
  const previous = editorVersions;
  await load();
  const latest = state.items.filter(m => m.current && m.topic === $('topic').value &&
    m.title === $('title').value && ['confirmed', 'verified'].includes(m.state));
  const origin = m => m.original_topic || m.topic;
  if (!latest.length || latest.some(m => origin(m) !== origin(previous[0])) ||
      previous.some(m => !state.items.some(item => item.id === m.id))) {
    return message(tr('原记录已删除或项目已变化。请先复制草稿，再关闭编辑器检查记录。',
      'A record was removed or the project changed. Copy your draft before closing to inspect the library.'), true);
  }
  editorVersions = latest;
  parents = latest.map(m => m.id);
  $('heading').textContent = editorHeading();
  const choices = $('choices');
  choices.replaceChildren(element('strong', tr('版本有变动，草稿已保留。请核对后再保存。',
    'Versions changed. Your draft is still here. Review the latest content before saving.')));
  const versions = element('div', '', 'latest-versions');
  for (const m of latest.slice(0, 5)) {
    versions.append(element('small', [m.source || m.id, date(m.date)].join(' · ')), element('p', m.summary));
  }
  const label = element('label', '', 'review-latest');
  const check = element('input');
  check.type = 'checkbox';
  check.required = true;
  label.append(check, tr('我已核对以上版本', 'I reviewed the versions above'));
  choices.append(versions, label);
  choices.scrollTop = 0;
  choices.scrollIntoView({block: 'start'});
}

function edit(n, versions = []) {
  if (busy) return;
  parents = versions.map(m => m.id);
  editorVersions = versions;
  $('topic').value = n?.topic || topic;
  $('title').value = n?.title || '';
  $('topic').readOnly = $('title').readOnly = !!n;
  $('heading').textContent = editorHeading(!!n);
  $('summary').value = parents.length > 1 ? '' : n?.summary || '';
  renderChoices();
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
    if (r.status === 'stale') return reviewLatest();
    $('editor').close();
    await load(r.id);
    message(r.status === 'duplicate' ? tr('该内容已存在。', 'This content already exists.') : tr('已保存到本机。', 'Saved locally.'));
  });
};

async function sync(pullOnly) {
  message(pullOnly ? tr('正在拉取…', 'Pulling…') : tr('正在同步…', 'Syncing…'));
  const r = await api(pullOnly ? 'refresh' : 'sync');
  await load();
  if (r.status !== 'synced') return message(tr('已有同步任务在运行，请稍后刷新。', 'A sync is already running. Check again shortly.'));
  const published = pullOnly ? tr('未发布本地变更，', 'No local changes published; ') :
    tr('发布 ' + r.published + ' 项，', 'Published ' + r.published + ' item' + (r.published === 1 ? '' : 's') + '; ');
  const pulled = tr('拉取 ' + r.pulled + ' 项。', 'pulled ' + r.pulled + ' item' + (r.pulled === 1 ? '' : 's') + '.');
  const base = published + pulled;
  message(r.cleanup?.failed || r.cleanup?.unsupported ?
    base + tr('部分共享文件未清理。', ' Some shared files were not cleaned up.') : base);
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
  $('memory-state-badge').textContent = paused ? tr('已暂停', 'Paused') : tr('运行中', 'Running');
  $('memory-state-badge').className = paused ? 'tag warn' : 'tag';
  $('memory-note').textContent = paused ?
    tr(
      '自动记录与自动回忆已暂停，不会从新对话中提炼或带入记忆。恢复后会保留你之前的记忆设置。',
      'Auto-recording and auto-recall are paused, so new conversations will not extract or bring in memories. Your previous memory settings are preserved when you resume.'
    ) :
    tr(
      '接入后会自动提炼对话中的决定、偏好、经验与进展，并在需要时自动回忆。处理敏感内容时，可随时暂停。',
      'Once connected, decisions, preferences, lessons, and progress are extracted automatically and memories are recalled when needed. You can pause anytime when handling sensitive content.'
    );
  const btn = $('memory-pause');
  btn.textContent = paused ? tr('恢复自动记忆', 'Resume auto-memory') : tr('暂停自动记忆', 'Pause auto-memory');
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

function defaultUpdateNote(settings) {
  return settings.demo ? tr('演示模式不检查更新。', 'Update checks are disabled in demo mode.') : settings.supported ?
    tr('更新前会自动备份本机数据。', 'Local data is backed up automatically before updating.') :
    tr('可检查正式版更新，请按原安装方式升级。', 'Stable release updates can be checked; upgrade using the original installation method.');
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
      nextPaused ?
        tr('已暂停自动记录与自动回忆。恢复时会保留原设置。', 'Auto-recording and auto-recall paused. Your settings will be preserved when you resume.') :
        tr('已恢复自动记忆，并保留之前的设置。', 'Auto-memory resumed with your previous settings preserved.'),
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
    tr('后台运行中，关闭页面后可随时通过 cloudmem ui 重新打开。', 'Running in the background. You can reopen it anytime with cloudmem ui after closing this page.') :
    tr('前台运行中，在终端按 Ctrl+C 即可退出。', 'Running in the foreground. Press Ctrl+C in the terminal to exit.');
  const box = $('automatic');
  box.parentElement.hidden = !settings.supported;
  box.checked = settings.automatic;
  box.onchange = () => {
    if (currentSettings?.demo) return;
    run(async () => {
      try {
        await api('preferences', {name: 'automatic', enabled: box.checked});
        message(tr('已保存', 'Saved'));
      } catch (error) {
        box.checked = !box.checked;
        throw error;
      }
    });
  };
  syncPreferencesDisabled();
  message(defaultUpdateNote(settings));
  $('check').onclick = () => run(async () => {
    $('release-info').hidden = true;
    message(tr('正在查询新版本…', 'Checking for updates…'));
    const release = await api('check-update');
    const available = release.status === 'available';
    message(available ?
      tr('可更新至 ' + release.latest, 'Update available: ' + release.latest) :
      tr('当前已是最新正式版 ' + release.latest + '。', 'You are on the latest stable version, ' + release.latest + '.'));
    $('release-link').href = release.link;
    $('release-notes').textContent = available ? release.notes : '';
    $('release-info').hidden = false;
    $('install').hidden = !(available && settings.supported);
    $('install').onclick = () => run(async () => {
      if (!confirm(tr(
        '更新到 ' + release.latest + ' 并重启？请先暂停其他写入操作。',
        'Update to ' + release.latest + ' and restart? Pause other write operations first.'
      ))) return;
      message(tr('正在校验安装包、备份数据并更新…', 'Verifying the package, backing up data, and updating…'));
      const result = await api('install-update', {version: release.latest});
      message(result.status === 'updated' ?
        tr('更新完成。请关闭此页，运行 cloudmem ui 重新进入。', 'Update complete. Close this page and run cloudmem ui to reopen.') :
        tr('已经是最新版本。', 'Already on the latest version.'));
    });
  });
}

$('settings').onclick = () => run(preferences);
$('dismiss').onclick = () => $('preferences').close();
$('preferences').oncancel = e => { if (busy) e.preventDefault(); };
$('stop').onclick = () => run(async () => {
  if (!confirm(tr('停止此资料库的后台服务？已保存的记录会保留。', 'Stop the background service for this library? Saved records will be kept.'))) return;
  await api('stop');
  $('preferences').close();
  document.body.replaceChildren(element('p', tr(
    '后台服务已停止。可关闭此页，需要时重新打开 CloudMem。',
    'Background service stopped. You can close this page and reopen CloudMem when needed.'
  ), 'empty'));
});

function refreshLanguage() {
  if (!state) return;
  applyCloudMemI18n?.();
  for (const area of [$('notice'), $('error'), $('review-status'), $('memory-status'), $('update-note')]) {
    setStatus(area, '', false);
  }
  const allSources = $('source').options[0];
  if (allSources) allSources.textContent = tr('全部来源', 'All sources');
  $('library').textContent = state.demo ? tr('演示库 · 退出后清空', 'Demo library · cleared on exit') : state.library;
  $('mode').textContent = state.demo ? tr('演示数据', 'Demo data') : '';
  state.storageInfo = describeStorage(state.storage, state.provider, state.demo);
  renderStorageFooter(state.storageInfo);
  updateFooterChrome();
  if ($('review-dialog').open) renderCandidates();
  if ($('preferences').open && currentSettings) {
    applyMemoryPrivacy(currentSettings.memory);
    applyStoragePreferences(currentSettings.storage, currentSettings.demo);
    $('service').textContent = currentSettings.background ?
      tr('后台运行中，关闭页面后可随时通过 cloudmem ui 重新打开。', 'Running in the background. You can reopen it anytime with cloudmem ui after closing this page.') :
      tr('前台运行中，在终端按 Ctrl+C 即可退出。', 'Running in the foreground. Press Ctrl+C in the terminal to exit.');
    message(defaultUpdateNote(currentSettings));
  }
  if ($('editor').open) {
    $('heading').textContent = editorHeading();
    renderChoices();
  }
  render();
}

document.addEventListener('cloudmem:languagechange', refreshLanguage);
run(load);

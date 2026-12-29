'use strict';

const clientsDialog = $('client-dialog');
const clientsStatus = $('client-status');
let clientGeneration = 0;

async function showQuickSetup(box) {
  let info;
  try { info = await api('assistants'); } catch { return; }
  if (!box.isConnected || info.paused) return;
  const clients = info.clients.filter(c => c.detected && c.configured === false &&
    (c.id !== 'codex' || info.codex_available));
  if (!clients.length || info.clients.some(c => c.configured)) return;
  const codex = clients.find(c => c.id === 'codex');
  const first = codex || clients[0];
  const notice = element('p', tr(
    '点击接入即允许助手读写、同步和删除记忆。相关内容可进入模型，已授权目录可同步记忆和附件。',
    'Connecting allows reading, writing, syncing and deleting notes. Content can reach the model. Authorized folders may sync notes and attachments.'));
  const quick = button(tr('一键接入 ', 'Connect ') + first.name, () => {
    clientsDialog.showModal();
    $('client-list').replaceChildren();
    run(async () => {
      setStatus(clientsStatus, tr('正在接入…', 'Connecting…'));
      try { await configureClient(first, codex ? 'automatic' : 'connect'); }
      catch (error) { await refreshClients(); throw error; }
      box.replaceChildren(button(tr('查看接入状态', 'Check connection'), openClients, 'primary'));
    }, clientsStatus);
  }, 'primary');
  const actions = element('div', '', 'row quick-buttons');
  actions.append(quick, button(tr('其他接入方式', 'Other options'), openClients));
  box.replaceChildren(notice, actions);
  if (codex) box.append(element('small', tr(
    '自动提取决定和工作进展。Codex 打开后，请审核 CloudMem 的两项权限。',
    'Automatically captures decisions and progress. Review both CloudMem permissions when Codex opens.')));
}

async function checkCodex(generation, badge, hint, retry, attempts) {
  const current = () => clientsDialog.open && generation === clientGeneration;
  if (!current()) return;
  let status = 'unknown';
  try { status = (await api('codex-review')).state; } catch {}
  if (!current()) return;
  const trusted = status === 'trusted';
  if (trusted && attempts) setStatus(clientsStatus, tr('Codex 授权已确认。', 'Codex permissions verified.'));
  retry.hidden = trusted || status === 'unavailable';
  badge.textContent = trusted ? tr('已授权', 'Authorized') :
    status === 'review' ? tr('等待授权', 'Awaiting approval') :
    status === 'disabled' ? tr('已停用', 'Disabled') : tr('授权未核实', 'Not verified');
  badge.classList.toggle('muted-tag', !trusted);
  hint.textContent = trusted ?
    tr('两项权限已确认。新开对话即可使用，实际读写见下方。', 'Both permissions confirmed. Start a new chat. See activity below.') :
    status === 'unavailable' ? tr('未找到 Codex CLI，暂时无法检查授权。', 'Codex CLI not found. Cannot check permissions.') :
    tr('在 Codex 中只确认 CloudMem 的两项权限，分别用于处理输入和整理工作成果。完成后回到这里。', 'In Codex, approve only the two CloudMem entries for prompts and work summaries. Then return here.');
  if (attempts && !trusted && status !== 'unavailable') {
    setTimeout(() => checkCodex(generation, badge, hint, retry, attempts - 1), 4500);
  }
}

async function refreshClients(watch = false) {
  const generation = ++clientGeneration;
  const list = $('client-list');
  list.replaceChildren();
  if (state.demo) {
    list.append(element('p', tr('演示库不读取或修改电脑上的 AI 配置。退出演示后可在正式库中接入。',
      'Demo mode does not inspect or change your clients. Open a regular library to connect.')));
    return;
  }
  const {clients, codex_available, codex_capture, codex_stop, paused} = await api('assistants');
  if (generation !== clientGeneration) return;
  const more = element('details');
  more.append(element('summary', tr('其他助手', 'Other assistants')));
  const score = c => (c.detected || c.configured ? 2 : 0) + (c.id === 'codex' ? 1 : 0);
  clients.sort((a, b) => score(b) - score(a));
  const modes = {
    hook: tr('对话钩子 · 自动召回与提炼', 'Turn hook · automatic recall and capture'),
    skill: tr('CLI 技能 · 按需调用', 'CLI skill · on demand'),
    tool: tr('MCP 工具 · 由客户端调用', 'MCP tools · client initiated'),
  };
  for (const c of clients) {
    const row = element('section', '', 'client-row');
    const body = element('div');
    const heading = element('div', '', 'client-title');
    const shared = c.id === 'mcp';
    const label = shared ? tr('来源未标识', 'Unattributed') :
      c.configured === true ? tr('已配置', 'Configured') :
      c.configured === false ? tr('未接入', 'Not connected') : tr('请检查配置', 'Check setup');
    heading.append(element('strong', c.name), element('span', label, 'tag' + (c.configured ? '' : ' muted-tag')));
    body.append(heading, element('small', modes[c.mode]));
    const actions = element('div', '', 'client-actions');
    const automatic = c.id === 'codex' && c.mode === 'hook' && c.configured;
    const offer = c.id === 'codex' && codex_available && !automatic && c.configured !== null;
    if (automatic) {
      const badge = heading.querySelector('.tag');
      badge.textContent = tr('正在检查授权…', 'Checking permissions…');
      const hint = element('p');
      body.append(hint);
      const retry = button(tr('打开 Codex 授权', 'Open Codex'), () =>
        run(() => configureClient(c, 'authorize'), clientsStatus), 'primary');
      retry.hidden = true;
      actions.append(retry);
      checkCodex(generation, badge, hint, retry, watch ? 8 : 0);
    } else if (offer) {
      body.append(element('p', tr('自动记住决定、工作成果和待办。接入后会打开 Codex，请确认两项权限。',
        'Capture decisions, progress and next steps. Codex will open for two approvals.')));
      actions.append(button(tr('开启自动记忆', 'Enable auto memory'), () =>
        run(() => configureClient(c, 'automatic'), clientsStatus), 'primary'));
    } else if (c.id === 'codex') {
      body.append(element('p', tr('按需使用时，请明确要求保存决定。', 'Ask explicitly to save a decision on demand.')));
    }
    if (paused && c.mode === 'hook') body.append(element('p', tr('本库已暂停自动记忆。', 'Auto memory is paused for this library.')));
    const activity = [];
    if (automatic) {
      if (codex_stop) activity.push(tr('结束处理 ', 'Stop processed ') + date(codex_stop));
      activity.push(codex_capture ? tr('自动保存 ', 'Auto-saved ') + date(codex_capture)
        : tr('尚未发现自动保存的记忆', 'No automatic saves found'));
    }
    if (c.last_read) activity.push(tr('读取 ', 'Read ') + date(c.last_read));
    if (c.last_write) activity.push(tr('写入 ', 'Wrote ') + date(c.last_write));
    if (c.configured || activity.length) body.append(element('p', activity.join(' · ') ||
      tr('尚未观察到读写。', 'No observed reads or writes.')));
    row.append(body);
    if (!shared) {
      const btn = button(c.configured ? tr('解除接入', 'Disconnect') :
        c.id === 'codex' ? tr('仅按需接入', 'On demand only') : tr('一键接入', 'Connect'),
        () => run(() => configureClient(c), clientsStatus), c.configured || offer ? '' : 'primary');
      btn.dataset.client = c.id;
      actions.append(btn);
      row.append(actions);
    }
    (c.detected || c.configured || shared ? list : more).append(row);
  }
  if (more.childElementCount > 1) {
    more.open = !list.childElementCount;
    list.append(more);
  }
}

async function configureClient(c, operation = c.configured ? 'disconnect' : 'connect') {
  const data = {client: c.id, operation};
  const plan = await api('client-plan', data);
  if (operation === 'disconnect' && !confirm([c.name, tr('解除接入并保留记忆？', 'Disconnect and keep memories?'), ...plan.paths].join('\n\n'))) return;
  const result = await api('client-apply', {...data, token: plan.token});
  const auto = operation === 'automatic' || operation === 'authorize';
  await refreshClients(auto);
  if (auto) {
    setStatus(clientsStatus, result.opened ? tr('已启动 Codex，完成授权后会自动检查。', 'Codex opened. Checking automatically after approval.') :
      tr('已配置，但无法打开 Codex。请从应用列表打开 Codex 并检查权限。', 'Configured. Open Codex from your apps to review permissions.'), !result.opened);
    return;
  }
  setStatus(clientsStatus, c.name + tr(' 的配置已更新。请重启客户端，然后新建对话。', ' settings updated. Restart and start a new chat.'));
}

function openClients() {
  clientsDialog.showModal();
  run(refreshClients, clientsStatus);
}
$('assistants').onclick = openClients;
$('client-close').onclick = () => clientsDialog.close();
$('client-refresh').onclick = () => run(refreshClients, clientsStatus);
window.addEventListener('focus', () => {
  if (clientsDialog.open && !busy && !state.demo) run(() => refreshClients(true), clientsStatus);
});

function projectPrivacy(name, local) {
  if (state.demo) return message(tr('演示库无法修改项目隐私。', 'Project privacy is unavailable in demo mode.'));
  const notice = local ?
    tr('后续匹配此项目的记录和待发布内容将留在本机。已有的共享副本仍然存在。', 'Keep future matching records and pending changes local. Existing shared copies remain.') :
    tr('后续记录可以按资料库设置同步。此前保留在本机的内容不会立即上传。', 'Future records may sync according to library settings. Previously local records are not uploaded now.');
  if (!confirm(name + '\n\n' + notice)) return;
  run(async () => {
    await api('project-privacy', {topic: name, local});
    await load();
  });
}

const projectDialog = $('project-dialog');
$('project-close').onclick = () => projectDialog.close();
function organizeProject(name) {
  $('project-title').textContent = name;
  const box = $('project-options');
  box.replaceChildren();
  const status = $('project-status');
  setStatus(status, '');
  function change(source, target) {
    run(async () => {
      await api('project-alias', {source, target});
      projectDialog.close();
      topic = target || name;
      await load();
      navigate('最近工作', topic);
    }, status);
  }
  const aliases = Object.entries(state.aliases || {}).filter(([, dest]) => dest === name);
  for (const [alias] of aliases) {
    const row = element('div', '', 'row');
    row.append(element('span', alias), button(tr('解除归并', 'Unlink'), () => change(alias, null)));
    box.append(row);
  }
  if (aliases.length) {
    box.append(element('p', tr('解除后，原项目恢复单列。已写入主项目的新记录留在原处。', 'Unlink restores the original group. New records stay in the main project.')));
  } else {
    const select = element('select');
    select.setAttribute('aria-label', tr('主项目', 'Main project'));
    select.add(new Option(tr('选择主项目', 'Choose main project'), ''));
    for (const [t, count] of state.topics) {
      if (![name, '个人偏好', '随记'].includes(t)) select.add(new Option(t + ' (' + count + ')', t));
    }
    const merge = button(tr('归并到', 'Merge into'), () => change(name, select.value), 'primary');
    merge.disabled = true;
    select.onchange = () => { merge.disabled = !select.value; };
    const row = element('div', '', 'row');
    row.append(select, merge);
    box.append(row);
  }
  projectDialog.showModal();
}

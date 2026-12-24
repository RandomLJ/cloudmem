'use strict';

const clientsDialog = $('client-dialog');
const clientsStatus = $('client-status');

async function refreshClients() {
  const list = $('client-list');
  list.replaceChildren();
  if (state.demo) {
    list.append(element('p', tr('演示库不读取或修改电脑上的 AI 配置。退出演示后可在正式库中接入。',
      'Demo mode does not inspect or change your clients. Open a regular library to connect.')));
    return;
  }
  const {clients} = await api('assistants');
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
    const activity = [];
    if (c.last_read) activity.push(tr('读取 ', 'Read ') + date(c.last_read));
    if (c.last_write) activity.push(tr('写入 ', 'Wrote ') + date(c.last_write));
    if (c.configured || activity.length) body.append(element('p', activity.join(' · ') ||
      tr('尚未观察到调用。请重启客户端并在新对话中查询记忆。', 'No calls yet. Restart and ask for a recall in a new chat.')));
    row.append(body);
    if (!shared) {
      const btn = button(c.configured ? tr('解除接入', 'Disconnect') : tr('接入', 'Connect'),
        () => run(() => configureClient(c), clientsStatus), c.configured ? '' : 'primary');
      btn.dataset.client = c.id;
      row.append(btn);
    }
    list.append(row);
  }
}

async function configureClient(c) {
  const data = {client: c.id, operation: c.configured ? 'disconnect' : 'connect'};
  const plan = await api('client-plan', data);
  const notice = c.configured ?
    tr('移除下列文件中的匹配接入项，保留记忆。请在操作后重启客户端。',
       'Remove matching registrations and keep memories. Restart the client afterwards.') :
    tr('允许此客户端读写、同步和删除记忆。记忆可进入模型上下文，工具可归档工作目录中的文件。已授权的共享目录可能同步这些内容。请在修改后重启客户端。',
       'Allow reading, writing, syncing and deleting memories. Recalled data may reach the model. Tools may attach workspace files. Authorized shared folders may sync these records. Restart the client afterwards.');
  if (!confirm([c.name, notice, ...plan.paths].join('\n\n'))) return;
  await api('client-apply', {...data, token: plan.token});
  await refreshClients();
  setStatus(clientsStatus, c.name + tr(' 的配置已更新。请重启客户端，然后新建对话。', ' settings updated. Restart and start a new chat.'));
}

function openClients() {
  clientsDialog.showModal();
  run(refreshClients, clientsStatus);
}
$('assistants').onclick = openClients;
$('client-close').onclick = () => clientsDialog.close();
$('client-refresh').onclick = () => run(refreshClients, clientsStatus);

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

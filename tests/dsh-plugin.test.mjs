import assert from 'node:assert/strict';
import { test } from 'node:test';
import { candidateFromPrompt } from '../cloudmem/dsh-plugin.mjs';

test('archives decisions and skips questions and opted-out content', () => {
  const candidate = candidateFromPrompt('关于归档架构，最终决定将索引保存在本地设备。', 'DSH 1');
  assert.equal(candidate.state, 'confirmed');
  assert.equal(candidate.topic, '归档架构');
  assert.equal(candidateFromPrompt('关于归档架构，确认这个方案可以吗？', 'DSH 1'), null);
  assert.equal(candidateFromPrompt('关于归档架构，最终决定这段不要归档。', 'DSH 1'), null);
  assert.equal(candidateFromPrompt('你好', 'DSH 1'), null);
  assert.equal(candidateFromPrompt('决定因素影响很大。', 'DSH 1'), null);
  assert.equal(candidateFromPrompt('就按这个定。', 'DSH 1'), null);
  for (const prompt of ['记住：网关只做鉴权。', '确认决定：网关只做鉴权。', '我们决定下沉限流。',
                        '网关只做鉴权，就按这个定。', '关于这个 bug，最终决定先不修。']) {
    assert.equal(candidateFromPrompt(prompt, 'DSH 1').state, 'confirmed');
  }
});

import { spawnSync } from 'node:child_process';
import { access, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { apply } from '../cloudmem/dsh-plugin.mjs';

test('recall skips ordinary prompts, injects once, and refreshes without publishing', async () => {
  const scratch = await mkdtemp(join(tmpdir(), 'cloudmem-dsh-'));
  const python = process.env.CLOUDMEM_PYTHON || 'python';
  const home = join(scratch, 'client');
  const peer = join(scratch, 'peer');
  const wiki = join(scratch, 'wiki');
  function core(args, input = '', profile = home) {
    const result = spawnSync(python, ['-m', 'cloudmem', '--home', profile, ...args], {
      input, encoding: 'utf8', windowsHide: true,
    });
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout);
  }
  try {
    core(['init', '--directory', wiki]);
    core(['init', '--directory', wiki], '', peer);
    const old = core(['remember'], JSON.stringify({
      topic: '网关', title: '网关职责', summary: '网关保留鉴权和路由。',
      state: 'confirmed',
    }));
    core(['sync']);
    const hooks = {};
    apply({ on(name, callback) { hooks[name] = callback; } }, { python, home });
    const hook = hooks['agent/pre-step'];
    const agent = { id: 'test' };
    async function step(text, turn) {
      const messages = [{ source: { kind: 'human' }, content: [{ type: 'text', text }] }];
      return hook({ agent, turn, messages }, async () => ({ kind: 'enter', messages }));
    }
    assert.equal((await step('你好', 1)).messages.length, 1);
    const recalled = await step('上次网关怎么定的？', 2);
    assert.match(recalled.messages[1].content[0].text, /网关保留鉴权和路由/);
    assert.equal(recalled.messages[1].source.kind, 'plugin:cloudmem');
    assert.doesNotMatch(recalled.messages[1].content[0].text, /"wiki"/);
    assert.equal((await step('上次网关怎么定的？', 2)).messages.length, 1);
    assert.equal((await step('最新 Node.js 版本是多少？', 10)).messages.length, 1);
    assert.match((await step('还记得网关职责吗？', 11)).messages[1].content[0].text, /网关保留鉴权和路由/);

    const pending = core(['remember'], JSON.stringify({
      topic: '存储', title: '本地草稿', summary: '待发布条目',
    }));
    core(['remember'], JSON.stringify({
      topic: '网关', title: '网关职责', summary: '网关增加统一限流。', state: 'confirmed',
      previous: old.id,
    }), peer);
    core(['sync'], '', peer);
    const latest = await step('最新的网关职责是什么？', 3);
    assert.match(latest.messages[1].content[0].text, /网关增加统一限流/);
    assert.doesNotMatch(latest.messages[1].content[0].text, /网关保留鉴权和路由/);
    const history = await step('上一版网关职责为什么改？', 4);
    assert.match(history.messages[1].content[0].text, /网关保留鉴权和路由/);
    await assert.rejects(access(join(wiki, '_changes', pending.id + '.json')), { code: 'ENOENT' });
  } finally {
    await rm(scratch, { recursive: true, force: true, maxRetries: 3 });
  }
});


test('archives successful V4 writes and leaves missing session events harmless', async () => {
  const scratch = await mkdtemp(join(tmpdir(), 'cloudmem-dsh-artifact-'));
  const python = process.env.CLOUDMEM_PYTHON || 'python';
  const home = join(scratch, 'client');
  const wiki = join(scratch, 'wiki');
  const artifactDirectory = join(scratch, 'artifacts');
  const file = join(artifactDirectory, 'design.md');
  const changes = join(wiki, '_changes');
  try {
    await mkdir(artifactDirectory);
    await writeFile(file, '# design');
    // A staged file can coexist with its published hard link during atomic_write.
    await mkdir(changes, { recursive: true });
    await writeFile(join(changes, 'tmp-staged'), '');
    const init = spawnSync(python, ['-m', 'cloudmem', '--home', home, 'init', '--directory', wiki], {
      encoding: 'utf8', windowsHide: true,
    });
    assert.equal(init.status, 0, init.stderr);
    const hooks = {};
    apply({ on(name, callback) { hooks[name] = callback; } }, { python, home, artifactDirectory });
    const events = [
      { seq: 1, type: 'tool/call', data: { name: 'write', arguments: { file_path: file } } },
      { type: 'tool/result', data: { turn: 1, message: { isError: false } }, sourceEventSeqs: [1] },
    ];
    const agent = { id: 'test', session: { ownEvents: () => events } };
    const messages = [{ role: 'user', source: { kind: 'human' },
      content: [{ type: 'text', text: '生成一份设计文档' }] }];
    await hooks['agent/pre-step']({ agent, messages, turn: 1 }, async () => ({ kind: 'enter', messages }));
    hooks['agent/turn-stopping']({ agent, turn: 1 });

    let names = [];
    for (let attempt = 0; attempt < 60 && !names.length; attempt++) {
      names = (await readdir(changes)).filter(name => name.endsWith('.json'));
      if (!names.length) await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.equal(names.length, 1);
    const note = JSON.parse(await readFile(join(changes, names[0]), 'utf8'));
    assert.equal(note.state, 'artifact');
    assert.equal(note.files[0].name, 'design.md');

    agent.session = {};
    await hooks['agent/pre-step']({ agent, messages, turn: 2 }, async () => ({ kind: 'enter', messages }));
    assert.doesNotThrow(() => hooks['agent/turn-stopping']({ agent, turn: 2 }));
  } finally {
    await rm(scratch, { recursive: true, force: true, maxRetries: 5 });
  }
});

test('native DSH tools save, recall, refresh, sync, and restrict attachments', async () => {
  const scratch = await mkdtemp(join(tmpdir(), 'cloudmem-dsh-tools-'));
  const python = process.env.CLOUDMEM_PYTHON || 'python';
  const home = join(scratch, 'client');
  const peer = join(scratch, 'peer');
  const wiki = join(scratch, 'wiki');
  const artifacts = join(scratch, 'artifacts');
  function core(args, input = '', profile = home) {
    const result = spawnSync(python, ['-m', 'cloudmem', '--home', profile, ...args], {
      input, encoding: 'utf8', windowsHide: true,
    });
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout);
  }
  try {
    await mkdir(artifacts);
    await writeFile(join(artifacts, 'design.md'), '# design');
    core(['init', '--directory', wiki]);
    core(['init', '--directory', wiki], '', peer);
    const hooks = {};
    const tools = {};
    apply({
      on(name, callback) { hooks[name] = callback; },
      inject(_deps, callback) { callback({ tools: { register(definition) { tools[definition.name] = definition; } } }); },
      tools: { register(definition) { tools[definition.name] = definition; } },
    }, { python, home, artifactDirectory: artifacts });
    assert.deepEqual(Object.keys(tools).sort(),
      ['cloudmem_forget', 'cloudmem_recall', 'cloudmem_remember', 'cloudmem_sync']);
    const signal = new AbortController().signal;

    const saved = await tools.cloudmem_remember.execute({
      topic: '发布流程',
      title: '发布流程决定',
      summary: '采用灰度发布，先放量一成。',
      files: ['design.md'],
    }, { signal });
    assert.equal(saved.status, 'queued');
    assert.equal(saved.sync.status, 'synced');
    assert.equal(saved.sync.published, 1);
    await access(join(wiki, '_changes', saved.id + '.json'));
    assert.equal(core(['status']).pending, 0);
    const original = JSON.parse(await readFile(join(wiki, '_changes', saved.id + '.json'), 'utf8'));

    const recalled = await tools.cloudmem_recall.execute({ query: '发布流程决定' }, { signal });
    assert.equal(recalled.results[0].id, saved.id);
    assert.equal(recalled.results[0].attachment_count ?? recalled.results[0].files?.length, 1);

    const pending = core(['remember'], JSON.stringify({
      topic: '存储', title: '待同步', summary: '本地待发布记录。',
    }));
    const synced = await tools.cloudmem_sync.execute({}, { signal });
    assert.equal(synced.published, 1);
    await access(join(wiki, '_changes', pending.id + '.json'));

    core(['remember'], JSON.stringify({
      topic: '网关职责', title: '网关职责', summary: '网关只负责鉴权。', state: 'confirmed',
    }), peer);
    core(['sync'], '', peer);
    const latest = await tools.cloudmem_recall.execute({
      query: '网关职责', refresh: true,
    }, { signal });
    assert.ok(latest.results.some(item => item.summary.includes('网关只负责鉴权')));

    await assert.rejects(tools.cloudmem_remember.execute({
      topic: '越界', title: '越界', summary: '不应保存。', files: ['../outside.md'],
    }, { signal }), /附件必须位于已配置的附件目录内/);
    await assert.rejects(tools.cloudmem_recall.execute({ query: '' }, { signal }), /query/);

    const forgotten = await tools.cloudmem_forget.execute({ record_id: saved.id }, { signal });
    assert.equal(forgotten.status, 'queued');
    assert.equal(forgotten.sync.status, 'synced');
    await access(join(wiki, '_changes', forgotten.id + '.json'));
    await assert.rejects(access(join(wiki, '_changes', saved.id + '.json')), { code: 'ENOENT' });
    for (const key of [original.wiki, ...original.files.map(item => item.key)]) {
      await assert.rejects(access(join(wiki, ...key.split('/'))), { code: 'ENOENT' });
    }
    const afterForget = await tools.cloudmem_recall.execute({ query: '发布流程决定' }, { signal });
    assert.ok(!afterForget.results.some(item => item.id === saved.id));
    const again = await tools.cloudmem_forget.execute({ record_id: saved.id }, { signal });
    assert.equal(again.status, 'already_forgotten');
  } finally {
    await rm(scratch, { recursive: true, force: true, maxRetries: 5 });
  }
});

test('remember tool reuses the automatic decision capture from the same turn', async () => {
  const scratch = await mkdtemp(join(tmpdir(), 'cloudmem-dsh-dedupe-'));
  const python = process.env.CLOUDMEM_PYTHON || 'python';
  const home = join(scratch, 'client');
  const wiki = join(scratch, 'wiki');
  function core(args, input = '') {
    const result = spawnSync(python, ['-m', 'cloudmem', '--home', home, ...args], {
      input, encoding: 'utf8', windowsHide: true,
    });
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout);
  }
  try {
    core(['init', '--directory', wiki]);
    const hooks = {};
    const tools = {};
    apply({
      on(name, callback) { hooks[name] = callback; },
      inject(_deps, callback) { callback({ tools: { register(definition) { tools[definition.name] = definition; } } }); },
      tools: { register(definition) { tools[definition.name] = definition; } },
    }, { python, home });
    const agent = { id: 'dedupe-test' };
    const messages = [{
      role: 'user',
      source: { kind: 'human' },
      content: [{ type: 'text', text: '关于网关职责，最终决定网关只做鉴权。' }],
    }];
    await hooks['agent/pre-step']({ agent, turn: 1, messages }, async () => ({ kind: 'enter', messages }));
    const saved = await tools.cloudmem_remember.execute({
      topic: '网关职责', title: '网关职责', summary: '网关只做鉴权。',
    }, { agent, signal: new AbortController().signal });
    assert.equal(saved.status, 'queued');
    assert.equal(core(['status']).records, 1);
  } finally {
    await rm(scratch, { recursive: true, force: true, maxRetries: 5 });
  }
});

test('remember tool resolves conflicting current records with supersedes', async () => {
  const scratch = await mkdtemp(join(tmpdir(), 'cloudmem-dsh-conflict-'));
  const python = process.env.CLOUDMEM_PYTHON || 'python';
  const home = join(scratch, 'client');
  const wiki = join(scratch, 'wiki');
  function core(args) {
    const result = spawnSync(python, ['-m', 'cloudmem', '--home', home, ...args], {
      encoding: 'utf8', windowsHide: true,
    });
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout);
  }
  try {
    core(['init', '--directory', wiki]);
    const tools = {};
    apply({
      on() {},
      inject(_deps, callback) { callback({ tools: { register(definition) { tools[definition.name] = definition; } } }); },
    }, { python, home });
    const signal = new AbortController().signal;
    await tools.cloudmem_remember.execute({
      topic: '网关职责', title: '网关职责', summary: '网关只负责鉴权。',
    }, { signal });
    await tools.cloudmem_remember.execute({
      topic: '网关职责', title: '网关职责', summary: '网关只负责路由。',
    }, { signal });
    const conflict = await tools.cloudmem_recall.execute({ query: '网关职责' }, { signal });
    assert.equal(conflict.results.length, 2);
    assert.ok(conflict.results.every(item => item.conflict && item.conflict_count === 2));
    const resolved = await tools.cloudmem_remember.execute({
      topic: '网关职责', title: '网关职责', summary: '网关同时负责鉴权和转发。',
      supersedes: conflict.results.map(item => item.id),
    }, { signal });
    const after = await tools.cloudmem_recall.execute({ query: '网关职责' }, { signal });
    assert.equal(after.results.length, 1);
    assert.equal(after.results[0].id, resolved.id);
  } finally {
    await rm(scratch, { recursive: true, force: true, maxRetries: 5 });
  }
});

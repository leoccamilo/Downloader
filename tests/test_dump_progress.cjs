const assert = require('node:assert/strict');
const fs = require('node:fs');
const { test } = require('node:test');
const vm = require('node:vm');

function element() {
  return {
    children: [],
    append(...elements) { this.children.push(...elements); },
    replaceChildren() { this.children = []; },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
  };
}

test('the dump clock and parallel transfers keep independent progress', async () => {
  const dom = { 'run-all-elapsed': element(), 'run-all-downloads': element() };
  let now = 0;
  let tick;
  const context = vm.createContext({
    document: { addEventListener() {}, getElementById: id => dom[id], createElement: element },
    window: { location: { protocol: 'http:', origin: 'http://127.0.0.1:8765' }, addEventListener() {} },
    performance: { now: () => now },
    setInterval(callback) { tick = callback; return 1; },
    clearInterval() { tick = null; },
    TextDecoder,
  });
  vm.runInContext(fs.readFileSync('web-tool/app.js', 'utf8'), context);
  assert.equal(vm.runInContext('_dumpPhaseSucceeded("OK ENM-1: Success (1 file(s) downloaded)")', context), true);
  const progress = vm.runInContext('createDumpProgress("run-all")', context);
  const readLogLines = vm.runInContext('readLogLines', context);
  const panel = dom['run-all-downloads'];
  assert.equal(panel.hidden, true);
  now = 3723000;
  tick();
  assert.equal(dom['run-all-elapsed'].textContent, 'Tempo decorrido 01:02:03');

  const event = (enm, stage, received, total) =>
    'ENM_DOWNLOAD=' + JSON.stringify({ enm, label: enm, file: enm + '.zip', stage, received, total, elapsed: 4 });
  const payload = 'setup\r\n' + event('A', 'downloading', 2048, 8192) + '\r\n' + event('B', 'downloading', 4096, null);
  const chunks = [payload.slice(0, 18), payload.slice(18)].map(value => Buffer.from(value));
  const log = [];
  await readLogLines({ body: { getReader: () => ({
    read: async () => chunks.length ? { value: chunks.shift(), done: false } : { done: true },
  }) } }, line => { if (!progress.handleLine(line)) log.push(line); });
  assert.deepEqual(log, ['setup']);
  assert.equal(panel.hidden, false);
  const [a, b] = panel.children.map(row => row.children);
  assert.match(a[1].textContent, /25%.*faltam 6 KiB.*00:00:12/);
  assert.equal(a[2].value, 25);
  assert.match(b[1].textContent, /4 KiB recebidos.*tamanho total indisponível/);
  assert.equal(b[2].value, undefined);
  progress.handleLine(event('A', 'complete', 8192, 8192));
  progress.finish();
  assert.equal(a[2].value, 100);
  assert.equal(b[2].hidden, true);
  assert.match(b[1].textContent, /interrompido/);
  assert.equal(tick, null);
});

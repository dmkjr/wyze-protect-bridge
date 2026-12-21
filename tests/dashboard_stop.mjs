// Run with node --test tests/dashboard_stop.mjs. No browser or camera required.
import { readFileSync } from 'node:fs';
import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { Script, runInNewContext } from 'node:vm';

const ui = readFileSync(new URL('../onvif-bridge/ui.py', import.meta.url), 'utf8');
for (const [, script] of ui.matchAll(/<script>([\s\S]*?)<\/script>/g)) new Script(script);

for (const action of ['move', 'home', 'preset']) {
  test('Stop immediately interrupts ' + action + ' and drains stale clicks', async () => {
    const calls = [];
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const ctx = {
      document: { hidden: true, getElementById: () => ({ addEventListener() {} }) },
      performance, preparePtz() {}, toast() {}, setTimeout: fn => fn(),
      async fetch(url, options) {
        calls.push(JSON.parse(options.body));
        if (calls.length === 1) await pending;
        return { ok: true, json: async () => ({ok: true}) };
      }
    };
    runInNewContext(ui.slice(ui.indexOf('const ptzBusy'), ui.indexOf('async function restartStream')), ctx);
    const move = ctx.sendPtz('test', 1, 0, action === 'home', action === 'preset' ? '1' : '');
    await ctx.sendPtz('test', -1, 0);
    await ctx.sendPtz('test', 0, 0);
    assert.equal(calls.length, 2);
    assert.deepEqual(calls[1], {pan: 0, tilt: 0, home: false, preset: ''});
    ctx.document.hidden = false;
    release();
    await move;
    assert.equal(calls.length, 2);
  });
}

test('ONVIF, discovery and adoption stay distinct even with a live consumer', () => {
  const ctx = {};
  runInNewContext(ui.slice(ui.indexOf('function protectStatus'), ui.indexOf('function render()')), ctx);
  const cam = {enabled: true, health: {protect_connected: true}, discovery: 'Needs separate IP'};
  assert.equal(ctx.protectStatus(cam), 'Needs separate IP · Adoption unverified');
  cam.discovery = 'Discoverable';
  cam.adoption_verified = '2026-01-01';
  assert.equal(ctx.protectStatus(cam), 'Discoverable · Adopted (verified 2026-01-01)');
  assert.ok(!ui.includes('Protect ON'));
});

test('No shared address while waiting for DHCP, then show the assigned endpoint', () => {
  const ctx = {esc: x => String(x)};
  runInNewContext(ui.slice(ui.indexOf('function endpointAddress'), ui.indexOf('function protectStatus')), ctx);
  const cam = {enabled:true, host:null, port:8004, rtsp:null};
  assert.equal(ctx.endpointButtons(cam), '');
  Object.assign(cam, {host:'192.0.2.44',rtsp:'rtsp://192.0.2.44:8555/sample_protect'});
  assert.match(ctx.endpointButtons(cam), /data-copy="192\.0\.2\.44:8004"/);
  assert.equal(ctx.endpointButtons({...cam, enabled:false}), '');
});

test('Existing shared cameras can request discovery without a disable cycle', () => {
  const ctx = {esc: x => String(x)};
  runInNewContext(ui.slice(ui.indexOf('function endpointAddress'), ui.indexOf('function protectStatus')), ctx);
  const cam = {enabled:true, name:'sample', can_request_lease:true, host:'192.0.2.9',port:8001,rtsp:'rtsp://192.0.2.9:8555/sample'};
  assert.match(ctx.endpointButtons(cam), /data-toggle-cam="sample" data-next-enabled="1"/);
  assert.equal(ctx.endpointAddress(cam), '');
});

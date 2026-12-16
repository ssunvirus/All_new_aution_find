/* eslint-disable @typescript-eslint/no-require-imports */
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { randomUUID } = require('node:crypto');

test('production HTTP: startup cleanup, crawls, repeated binary downloads, failure and expiry', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'auction-http-'));
  const orphan = path.join(root, randomUUID());
  fs.mkdirSync(orphan);
  fs.writeFileSync(path.join(orphan, 'job.json'), JSON.stringify({ expiresAt: null, files: [] }));
  const server = spawn(process.execPath, ['node_modules/next/dist/bin/next', 'start', '-p', '3217'], {
    env: { ...process.env, CRAWL_TEMP_DIR: root, CRAWL_TEMP_TTL_SECONDS: '4',
      PYTHONPATH: path.resolve('tests'), AUCTION_TEST_HTTP: '1',
      PYTHON_PATH: path.resolve('../.venv/Scripts/python.exe') },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let log = '';
  server.stdout.on('data', data => { log += data; });
  server.stderr.on('data', data => { log += data; });
  const base = 'http://localhost:3217';
  try {
    let ready = false;
    for (let i = 0; i < 100; i++) {
      try { ready = (await fetch(base)).ok; } catch { /* starting */ }
      if (ready) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.ok(ready, log);
    assert.ok(!fs.existsSync(orphan));
    const failed = await fetch(`${base}/api/download?date=missing&company=k_auction`);
    assert.match(await failed.text(), /"code":1/);
    assert.deepEqual(fs.readdirSync(root), []);
    const links = [];
    const ids = new Set();
    await Promise.all(['seoul', 'k_auction', 'k_auction_premium', 'k_auction_weekly'].map(async company => {
      const response = await fetch(`${base}/api/download?date=199&year=all&company=${company}`);
      assert.equal(response.status, 200);
      const events = (await response.text()).split('\n\n').filter(Boolean).map(line => JSON.parse(line.slice(6)));
      assert.equal(events.at(-1).code, 0, JSON.stringify(events));
      const complete = events.find(e => e.step === 'complete');
      ids.add(complete.job);
      const zip = events.find(e => e.step === 'zip_ready');
      for (const [route, name] of [['file', complete.filename], ['zip', zip.zip_filename]]) {
        const url = `${base}/api/download/${route}?job=${complete.job}&filename=${encodeURIComponent(name)}`;
        links.push(url);
        let previous;
        for (let i = 0; i < 2; i++) {
          const download = await fetch(url);
          assert.equal(download.status, 200);
          assert.equal(download.headers.get('cache-control'), 'private, no-store');
          const bytes = Buffer.from(await download.arrayBuffer());
          assert.equal(bytes.subarray(0, 2).toString(), 'PK');
          if (previous) assert.deepEqual(bytes, previous);
          previous = bytes;
        }
      }
    }));
    assert.equal(ids.size, 4);
    assert.equal((await fetch(`${base}/api/download/file?job=invalid&filename=x.xlsx`)).status, 400);
    await new Promise(resolve => setTimeout(resolve, 5200));
    assert.equal(fs.readdirSync(root).length, 0);
    assert.equal((await fetch(links.at(-1))).status, 404);
  } catch (error) { console.error(log); throw error; }
  finally {
    server.kill();
    await new Promise(resolve => server.once('exit', resolve));
    fs.rmSync(root, { recursive: true, force: true });
  }
});

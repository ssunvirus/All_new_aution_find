/* eslint-disable @typescript-eslint/no-require-imports */
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const ts = require('typescript');
const Module = require('node:module');
const sandbox = fs.mkdtempSync(path.join(os.tmpdir(), 'auction-tests-'));
process.env.CRAWL_TEMP_DIR = sandbox;
process.env.CRAWL_TEMP_TTL_SECONDS = '2';
const filename = path.resolve('lib/temp-jobs.ts');
const mod = new Module(filename, module);
mod.filename = filename;
mod.paths = module.paths;
mod._compile(ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, esModuleInterop: true } }).outputText, filename);
const jobs = mod.exports;
function output(job) {
  fs.writeFileSync(path.join(job.dir, 'result.xlsx'), 'excel-test');
  fs.writeFileSync(path.join(job.dir, 'result.zip'), 'zip-test');
  fs.mkdirSync(path.join(job.dir, 'images'));
  fs.writeFileSync(path.join(job.dir, 'images', 'art.jpg'), 'original-image');
}
function request(job, name = 'result.xlsx') {
  return new Request(`http://localhost/?job=${job.id}&filename=${encodeURIComponent(name)}`);
}
test('lifecycle, download security, protection and timed cleanup', async () => {
  try {
    delete process.env.CRAWL_TEMP_TTL_SECONDS;
    assert.equal(jobs.ttlSeconds(), 1800);
    for (const value of ['0', '-1', 'NaN', '1.5']) {
      process.env.CRAWL_TEMP_TTL_SECONDS = value;
      assert.throws(() => jobs.ttlSeconds());
    }
    process.env.CRAWL_TEMP_TTL_SECONDS = '2';
    const a = jobs.createJob(), b = jobs.createJob();
    assert.notEqual(a.id, b.id);
    output(a); output(b);
    jobs.cleanup(Date.now() + 999999);
    assert.ok(fs.existsSync(a.dir));
    assert.equal(jobs.download(request(a), 'xlsx').status, 404);
    const completed = jobs.finishJob(a.id, true);
    assert.ok(completed.expiresAt >= Date.now() + 1900);
    for (let i = 0; i < 2; i++) {
      assert.equal(await jobs.download(request(a), 'xlsx').text(), 'excel-test');
      assert.equal(await jobs.download(request(a, 'result.zip'), 'zip').text(), 'zip-test');
    }
    for (const name of ['../result.xlsx', 'x\\result.xlsx', 'job.json', 'a:x.xlsx', 'bad\r.xlsx', 'result.zip']) assert.equal(jobs.download(request(a, name), 'xlsx').status, 400);
    assert.equal(jobs.download(request(a, 'missing.xlsx'), 'xlsx').status, 404);
    assert.equal(jobs.download(new Request('http://localhost/?job=bad&filename=result.xlsx'), 'xlsx').status, 400);
    const inFlight = jobs.download(request(a), 'xlsx');
    jobs.cleanup(completed.expiresAt + 1);
    assert.ok(fs.existsSync(a.dir));
    assert.equal(await inFlight.text(), 'excel-test');
    jobs.cleanup(completed.expiresAt + 1);
    assert.ok(!fs.existsSync(a.dir));
    assert.ok(fs.existsSync(b.dir));
    jobs.finishJob(b.id, false);
    assert.ok(!fs.existsSync(b.dir));
    const missing = jobs.createJob();
    assert.equal(jobs.finishJob(missing.id, true), null);
    const cancelled = jobs.createJob(); output(cancelled);
    const end = jobs.finishJob(cancelled.id, true);
    await jobs.download(request(cancelled), 'xlsx').body.cancel();
    jobs.cleanup(end.expiresAt + 1);
    assert.ok(!fs.existsSync(cancelled.dir));
    const orphan = jobs.createJob();
    globalThis.auctionJobs.active.delete(orphan.id);
    jobs.cleanup();
    assert.ok(!fs.existsSync(orphan.dir));
    const corrupt = jobs.createJob();
    globalThis.auctionJobs.active.delete(corrupt.id);
    fs.writeFileSync(path.join(corrupt.dir, 'job.json'), '{');
    jobs.cleanup();
    assert.ok(!fs.existsSync(corrupt.dir));
    const expired = jobs.createJob(); output(expired);
    const expiredMeta = jobs.finishJob(expired.id, true);
    expiredMeta.expiresAt = Date.now() - 1;
    fs.writeFileSync(path.join(expired.dir, 'job.json'), JSON.stringify(expiredMeta));
    assert.equal(jobs.download(request(expired), 'xlsx').status, 404);
    const automatic = jobs.createJob(); output(automatic); jobs.finishJob(automatic.id, true);
    await new Promise(resolve => setTimeout(resolve, 3200));
    assert.ok(!fs.existsSync(automatic.dir));
  } finally {
    clearInterval(globalThis.auctionJobs.timer);
    fs.rmSync(sandbox, { recursive: true, force: true });
  }
});

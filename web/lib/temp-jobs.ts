import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { randomUUID } from 'node:crypto';

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
export const root = path.resolve(process.env.CRAWL_TEMP_DIR || path.join(os.tmpdir(), 'auction-crawler-jobs'));
type Job = { id: string; expiresAt: number | null; files: string[] };
const globalState = globalThis as typeof globalThis & { auctionJobs?: { active: Set<string>; readers: Map<string, number>; timer?: NodeJS.Timeout } };
const state: NonNullable<typeof globalState.auctionJobs> = globalState.auctionJobs ??= { active: new Set(), readers: new Map() };
export function ttlSeconds() {
  const value = Number(process.env.CRAWL_TEMP_TTL_SECONDS ?? 1800);
  if (!Number.isSafeInteger(value) || value <= 0) throw new Error('CRAWL_TEMP_TTL_SECONDS must be a positive integer');
  return value;
}
function directory(id: string) {
  if (!uuid.test(id)) throw new Error('Invalid job ID');
  const dir = path.join(root, id);
  if (fs.lstatSync(dir).isSymbolicLink() || !fs.lstatSync(dir).isDirectory()) throw new Error('Invalid job directory');
  return dir;
}
function metadata(id: string): Job {
  const file = path.join(directory(id), 'job.json');
  if (fs.lstatSync(file).isSymbolicLink()) throw new Error('Invalid metadata');
  const job = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (job.id !== id || (job.expiresAt !== null && !Number.isFinite(job.expiresAt)) ||
      !Array.isArray(job.files) || !job.files.every((name: unknown) => typeof name === 'string')) {
    throw new Error('Invalid job metadata');
  }
  return job;
}
export function cleanup(now = Date.now()) {
  fs.mkdirSync(root, { recursive: true, mode: 0o700 });
  for (const id of fs.readdirSync(root)) {
    if (!uuid.test(id) || state.active.has(id) || state.readers.has(id)) continue;
    try {
      const job = metadata(id);
      if (job.expiresAt === null || job.expiresAt <= now) fs.rmSync(directory(id), { recursive: true });
    } catch (error) {
      // Missing/corrupt manifests can be left behind by an interrupted write.
      try { fs.rmSync(directory(id), { recursive: true, force: true }); }
      catch { console.error('Temporary job cleanup failed', id, error); }
    }
  }
}
export function startCleanup() {
  ttlSeconds();
  if (state.timer) return;
  cleanup();
  state.timer = setInterval(() => {
    try { cleanup(); } catch (error) { console.error('Temporary directory scan failed', error); }
  }, 1000);
  state.timer.unref();
}
export function createJob() {
  startCleanup();
  const id = randomUUID();
  const dir = path.join(root, id);
  fs.mkdirSync(dir, { mode: 0o700 });
  state.active.add(id);
  try { fs.writeFileSync(path.join(dir, 'job.json'), JSON.stringify({ id, expiresAt: null, files: [] })); }
  catch (error) { state.active.delete(id); fs.rmSync(dir, { recursive: true, force: true }); throw error; }
  return { id, dir };
}
export function finishJob(id: string, success: boolean) {
  try {
    const dir = directory(id);
    const files = fs.readdirSync(dir).filter(name => /\.(xlsx|zip)$/.test(name) && fs.lstatSync(path.join(dir, name)).isFile() && !fs.lstatSync(path.join(dir, name)).isSymbolicLink());
    if (!success || !files.some(n => n.endsWith('.xlsx')) || !files.some(n => n.endsWith('.zip'))) {
      fs.rmSync(dir, { recursive: true, force: true });
      return null;
    }
    const job: Job = { id, expiresAt: Date.now() + ttlSeconds() * 1000, files };
    fs.writeFileSync(path.join(dir, 'job.json'), JSON.stringify(job));
    return job;
  } finally { state.active.delete(id); }
}
export function download(req: Request, extension: 'xlsx' | 'zip') {
  const params = new URL(req.url).searchParams;
  const id = params.get('job') || '';
  const name = params.get('filename') || '';
  if (!uuid.test(id) || !name || name !== path.basename(name) || /[\\/\x00-\x1f\x7f:]/.test(name) || name.includes('..') || !name.endsWith('.' + extension)) return new Response('Invalid download parameters', { status: 400 });
  let fd = -1;
  let size: number;
  try {
    const job = metadata(id);
    if (state.active.has(id) || job.expiresAt === null || job.expiresAt <= Date.now() || !job.files.includes(name)) return new Response('File unavailable or expired', { status: 404 });
    const file = path.join(directory(id), name);
    if (fs.lstatSync(file).isSymbolicLink() || !fs.lstatSync(file).isFile()) throw new Error('Invalid file');
    fd = fs.openSync(file, fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0));
    size = fs.fstatSync(fd).size;
    state.readers.set(id, (state.readers.get(id) || 0) + 1);
  } catch {
    if (fd >= 0) fs.closeSync(fd);
    return new Response('File not found', { status: 404 });
  }
  let closed = false;
  const release = () => {
    if (closed) return;
    closed = true;
    fs.closeSync(fd);
    const count = (state.readers.get(id) || 1) - 1;
    if (count) state.readers.set(id, count); else state.readers.delete(id);
  };
  let position = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      try {
        const chunk = Buffer.alloc(64 * 1024);
        const length = fs.readSync(fd, chunk, 0, chunk.length, position);
        if (!length) { release(); controller.close(); return; }
        position += length;
        controller.enqueue(chunk.subarray(0, length));
      } catch (error) { release(); controller.error(error); }
    },
    cancel() { release(); },
  });
  return new Response(body, { headers: {
    'Content-Type': extension === 'zip' ? 'application/zip' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'Content-Disposition': `attachment; filename*=UTF-8''${encodeURIComponent(name)}`,
    'Content-Length': String(size), 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
  } });
}

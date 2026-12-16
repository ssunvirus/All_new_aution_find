import { NextRequest } from 'next/server';
import { spawn } from 'child_process';
import path from 'path';
import { createJob, finishJob } from '@/lib/temp-jobs';
export const runtime = 'nodejs';

export const dynamic = 'force-dynamic';

export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const date = searchParams.get('date') || '';
  const year = searchParams.get('year') || '';
  const company = searchParams.get('company') || 'seoul';
  
  if (!['seoul', 'k_auction', 'k_auction_premium', 'k_auction_weekly'].includes(company) || (!date.trim() || date.length > 200 || /[\x00-\x1f\x7f]/.test(date)) || (year && !/^(all|[0-9]{4})$/.test(year))) {
    return new Response('Invalid crawl parameters', { status: 400 });
  }
  if (!date) {
    return new Response('Date or Auction ID parameter is required', { status: 400 });
  }

  const job = createJob();
  const encoder = new TextEncoder();
  let connected = true;

  const stream = new ReadableStream({
    start(controller) {
      // Resolve paths relative to process.cwd() (web directory)
      // PYTHON_PATH env var is set in Dockerfile for Render (Linux)
      // Falls back to Windows .venv path for local development
      const pythonPath = process.env.PYTHON_PATH ||
        (process.platform === 'win32'
          ? path.resolve(/* turbopackIgnore: true */ process.cwd(), '../.venv/Scripts/python.exe')
          : 'python3');
      const isKAuction = company.startsWith('k_auction');
      const scriptPath = path.resolve(/* turbopackIgnore: true */ process.cwd(), isKAuction ? '../K_TEST.PY' : '../TEST.PY');
      const workingDir = job.dir;

      const args = [scriptPath, date];
      if (year) {
        args.push(year);
      } else if (isKAuction) {
        args.push('all');
      }

      if (isKAuction) {
        let kind = '1';
        if (company === 'k_auction_premium') kind = '2';
        else if (company === 'k_auction_weekly') kind = '4';
        args.push(kind);
      }

      console.log(`Spawning python process: ${pythonPath} ${args.join(' ')}`);
      
      const child = spawn(pythonPath, args, {
        cwd: workingDir,
        env: { ...process.env, PYTHONIOENCODING: 'utf-8' }
      });

      let buffer = '';

      const sendEvent = (data: object) => {
        if (!connected) return;
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(data)}\n\n`));
      };

      child.stdout.on('data', (chunk) => {
        buffer += chunk.toString();
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() || '';

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;

          let step = 'log';
          let payload: Record<string, unknown> = { text: trimmed };

          // Step categorization
          if (trimmed.includes('경매 검색 중') || trimmed.includes('경매 정보 조회 중') || trimmed.includes('입력한 경매 번호')) {
            step = 'search_start';
          } else if (trimmed.includes('매칭된 경매 ID') || trimmed.includes('경매 명칭')) {
            step = 'search_meta';
          } else if (trimmed.includes('성공적으로 작품 데이터를 가져왔습니다')) {
            step = 'data_fetched';
          } else if (trimmed.includes('작품 사진 다운로드') || trimmed.includes('다운로드 진행률')) {
            step = 'download_images';
          } else if (trimmed.includes('엑셀 문서 작성') || trimmed.includes('이미지 직접 삽입 중')) {
            step = 'write_excel';
          } else if (trimmed.includes('엑셀 파일 생성 성공')) {
            step = 'complete';
            const match = trimmed.match(/엑셀 파일 생성 성공 \(이미지 포함\):\s*(.+)/) || trimmed.match(/엑셀 파일 생성 성공:\s*(.+)/);
            if (match) {
              payload = { text: trimmed, filename: match[1].trim() };
            }
          } else if (trimmed.includes('ZIP 파일 생성 성공')) {
            step = 'zip_ready';
            const match = trimmed.match(/ZIP 파일 생성 성공:\s*(.+)/);
            if (match) {
              payload = { text: trimmed, zip_filename: match[1].trim() };
            }
          }

          // Publish download links only after the process has closed successfully.
          if (step === 'complete' || step === 'zip_ready') sendEvent({ step: 'log', text: trimmed });
          else sendEvent({ step, ...payload });
        }
      });

      child.stderr.on('data', (chunk) => {
        const text = chunk.toString().trim();
        // Ignore python environment syntax warnings if any
        if (text && !text.includes('SyntaxWarning')) {
          sendEvent({ step: 'error', text });
        }
      });

      child.on('close', (code) => {
        let result = null;
        try { result = finishJob(job.id, code === 0); }
        catch (error) { console.error('Job finalization failed', error); try { finishJob(job.id, false); } catch (cleanupError) { console.error('Job cleanup failed', cleanupError); } }
        if (result) {
          sendEvent({ step: 'complete', job: job.id, filename: result.files.find(n => n.endsWith('.xlsx')) });
          sendEvent({ step: 'zip_ready', job: job.id, zip_filename: result.files.find(n => n.endsWith('.zip')) });
        }
        sendEvent({ step: 'exit', code: result ? 0 : 1 });
        if (connected) { connected = false; controller.close(); }
      });
      child.on('error', (err) => {
        sendEvent({ step: 'system_error', text: err.message });
      });

    },
    cancel() { connected = false; }
  });

  return new Response(stream, {
    headers: {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache, no-transform',
      'Connection': 'keep-alive',
    },
  });
}

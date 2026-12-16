import { download } from '@/lib/temp-jobs';
export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';
export function GET(req: Request) { return download(req, 'xlsx'); }

import { NextRequest } from 'next/server';

export const dynamic = 'force-dynamic';
const allowed = /^(health|merchants(?:\/[^/]+(?:\/offers)?)?|sessions(?:\/[^/]+(?:\/(end|events|metrics|voice))?)?|outcomes(?:\/[^/]+\/export)?)$/;

async function proxy(request: NextRequest, context: {params: Promise<{path: string[]}>}) {
  const {path} = await context.params;
  const target = path.join('/');
  if (!allowed.test(target)) return Response.json({error: {message: 'Unknown endpoint'}}, {status: 404});
  const origin = request.headers.get('origin');
  const allowedOrigins = new Set(['http://localhost:3000', 'http://127.0.0.1:3000', process.env.WEB_ORIGIN]);
  if (origin && !allowedOrigins.has(origin)) {
    return Response.json({error: {message: 'Origin is not allowed'}}, {status: 403});
  }
  const headers: Record<string, string> = {'X-Service-Key': process.env.SERVICE_API_KEY || ''};
  const authorization = request.headers.get('authorization');
  if (authorization) headers.Authorization = authorization;
  if (request.method !== 'GET') headers['Content-Type'] = 'application/json';
  try {
    const result = await fetch(`${process.env.BACKEND_URL || 'http://127.0.0.1:8000'}/${target === 'health' ? '' : 'api/'}${target}${request.nextUrl.search}`, {
      method: request.method, headers, cache: 'no-store', signal: request.signal,
      body: request.method === 'GET' ? undefined : await request.text(),
    });
    return new Response(result.body, {status: result.status, headers: {
      'Content-Type': result.headers.get('Content-Type') || 'application/json',
      'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no',
    }});
  } catch {
    return Response.json({error: {message: 'The service is temporarily unavailable. Please wait a moment and try again.'}}, {status: 503});
  }
}
export const GET = proxy;
export const POST = proxy;

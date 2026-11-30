import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import dotenv from 'dotenv';

dotenv.config({ quiet: true });
if (!existsSync('.venv/bin/python')) {
  console.error('Run uv sync --extra voice before starting MerchantSave.');
  process.exit(1);
}
const webPort = process.env.WEB_PORT || '3000';
const backendPort = process.env.BACKEND_PORT || '8000';
const env = { ...process.env, SERVICE_API_KEY: process.env.SERVICE_API_KEY || randomBytes(32).toString('hex'),
  AGENT_API_KEY: process.env.AGENT_API_KEY || randomBytes(32).toString('hex'),
  BACKEND_URL: process.env.BACKEND_URL || `http://127.0.0.1:${backendPort}`,
  WEB_ORIGIN: process.env.WEB_ORIGIN || `http://localhost:${webPort}`, NEXT_TELEMETRY_DISABLED: '1',
  PYTHONUNBUFFERED: '1', UV_CACHE_DIR: process.env.UV_CACHE_DIR || `${process.cwd()}/.cache/uv` };
const children = [];
let stopping = false;
function stop(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    try {
      if (process.platform === 'win32') child.kill('SIGTERM');
      else process.kill(-child.pid, 'SIGTERM');
    } catch { /* child may have exited already */ }
  }
  setTimeout(() => process.exit(code), 1000).unref();
}
function run(command, args) {
  const child = spawn(command, args, { env, stdio: 'inherit', detached: process.platform !== 'win32' });
  children.push(child);
  child.on('error', error => { console.error(error.message); stop(1); });
  child.on('exit', code => { if (!stopping) stop(code || 0); });
}
if (process.argv.includes('--voice') && process.env.LIVEKIT_LOCAL === 'true') {
  if (!existsSync('.cache/bin/livekit-server') || !existsSync('data/livekit.yaml')) {
    console.error('Run npm run setup:local-voice to install and configure the local LiveKit transport.');
    process.exit(1);
  }
  run('.cache/bin/livekit-server', ['--config', 'data/livekit.yaml', '--node-ip', '127.0.0.1']);
}
run('.venv/bin/python', ['-m', 'uvicorn', 'services.backend.app.main:app', '--host', '127.0.0.1', '--port', backendPort,
  '--reload', '--reload-dir', 'services']);
run('npm', ['run', 'dev', '--workspace', 'apps/web', '--', '--port', webPort]);
if (process.argv.includes('--voice')) run('.venv/bin/python', ['-m', 'services.voice_agent.agent', 'dev', '--log-level', 'info']);
process.on('SIGINT', () => stop());
process.on('SIGTERM', () => stop());

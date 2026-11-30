import { readFileSync } from 'node:fs';

const credentials = JSON.parse(readFileSync('/run/merchantsave/credentials.json', 'utf8'));
if (typeof credentials.SERVICE_API_KEY !== 'string' || credentials.SERVICE_API_KEY.length < 32) {
  throw new Error('Internal credentials are missing. Run docker compose up --build to initialize them.');
}
process.env.SERVICE_API_KEY = credentials.SERVICE_API_KEY;
await import('../apps/web/server.js');

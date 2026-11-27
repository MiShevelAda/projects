// Starts the mock API and Next.js together, with API_ORIGIN pointing at the mock.
import { spawn } from 'node:child_process';

const port = process.env.MOCK_PORT || '4010';
const env = { ...process.env, MOCK_PORT: port, API_ORIGIN: `http://127.0.0.1:${port}` };
const procs = [
  spawn(process.execPath, ['mock-api/server.mjs'], { stdio: 'inherit', env }),
  spawn('npx', ['next', 'dev'], { stdio: 'inherit', env }),
];
const stop = () => procs.forEach((p) => p.kill());
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
procs.forEach((p) => p.on('exit', () => { stop(); process.exit(0); }));

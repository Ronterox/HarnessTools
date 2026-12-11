// node probe-edit.mjs /isolated/server.js /isolated/seed.json GET /api/todos
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const [modulePath, dataFile, method, path] = process.argv.slice(2);
const { createServer } = await import(pathToFileURL(resolve(modulePath)));
const server = createServer({ dataFile });
try {
  await new Promise((ok, fail) => server.once('error', fail).listen(0, '127.0.0.1', ok));
  const response = await fetch('http://127.0.0.1:' + server.address().port + path, { method });
  console.log(JSON.stringify({ status: response.status, body: await response.json() }));
} finally {
  if (server.listening) await new Promise((ok) => server.close(ok));
}

// Drives chrome-headless-shell over the DevTools protocol (via --remote-debugging-pipe):
// opens a URL, runs a test script as the body of an async function in the page,
// optionally screenshots, and prints {ok, result, console, errors, ...} as one JSON line.
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const USAGE = `usage: run.sh <url> <script.js|-> [--timeout SEC] [--viewport WxH] [--scale N]
              [--screenshot out.png] [--full-page] [--wait-for JS_EXPR] [--flag --chrome-flag]...`;

const EXIT = { ok: 0, failed: 1, timeout: 2, usage: 3 };

// Chromium flags this tool needs, reported in every result so callers know the environment.
// --no-sandbox: Ubuntu restricts unprivileged user namespaces, so Chromium's sandbox cannot start.
// --autoplay-policy: lets AudioContext start/resume without a user gesture.
// Audio output: with no sound device Chromium falls back to a fake (null) audio sink on its
// own clock, so AudioContext reaches 'running' and currentTime advances in real time.
const BASE_FLAGS = [
  '--no-sandbox',
  '--autoplay-policy=no-user-gesture-required',
  '--no-first-run',
  '--hide-scrollbars',
  '--mute-audio',
];

function parseArgs(argv) {
  const opts = { timeout: 30, viewport: [390, 844], scale: 1, extraFlags: [], positional: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new Error(`${a} needs a value`);
      return argv[++i];
    };
    if (a === '--chrome') opts.chrome = next();
    else if (a === '--data-dir') opts.dataDir = next();
    else if (a === '--timeout') opts.timeout = Number(next());
    else if (a === '--viewport') {
      const m = /^(\d+)x(\d+)$/.exec(next());
      if (!m) throw new Error('--viewport must look like 390x844');
      opts.viewport = [Number(m[1]), Number(m[2])];
    } else if (a === '--scale') opts.scale = Number(next());
    else if (a === '--screenshot') opts.screenshot = next();
    else if (a === '--full-page') opts.fullPage = true;
    else if (a === '--wait-for') opts.waitFor = next();
    else if (a === '--flag') opts.extraFlags.push(next());
    else if (a === '-h' || a === '--help') throw new Error(USAGE);
    else if (a.startsWith('--')) throw new Error(`unknown option ${a}\n${USAGE}`);
    else opts.positional.push(a);
  }
  if (opts.positional.length !== 2) throw new Error(USAGE);
  [opts.url, opts.scriptPath] = opts.positional;
  if (!(opts.timeout > 0)) throw new Error('--timeout must be a positive number of seconds');
  return opts;
}

/** Minimal CDP client over Chromium's pipe transport (fd 3 = to browser, fd 4 = from browser). */
class Cdp {
  constructor(proc) {
    this.out = proc.stdio[3];
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = [];
    let buf = Buffer.alloc(0);
    proc.stdio[4].on('data', (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      let nul;
      while ((nul = buf.indexOf(0)) >= 0) {
        this.dispatch(JSON.parse(buf.subarray(0, nul).toString('utf8')));
        buf = buf.subarray(nul + 1);
      }
    });
  }
  dispatch(msg) {
    if (msg.id !== undefined) {
      const p = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (!p) return;
      if (msg.error) p.reject(new Error(`${p.method}: ${msg.error.message}`));
      else p.resolve(msg.result);
    } else {
      for (const l of this.listeners) l(msg);
    }
  }
  send(method, params = {}, sessionId) {
    const id = this.nextId++;
    this.out.write(JSON.stringify({ id, method, params, sessionId }) + '\0');
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject, method }));
  }
  on(listener) {
    this.listeners.push(listener);
  }
}

function formatRemoteObject(o) {
  if (!o) return '';
  if ('value' in o) return typeof o.value === 'string' ? o.value : JSON.stringify(o.value);
  if (o.unserializableValue) return o.unserializableValue;
  return o.description ?? o.type;
}

function formatException(details) {
  const ex = details.exception;
  const text = ex?.description ?? formatRemoteObject(ex) ?? details.text;
  const where = details.url ? ` (${details.url}:${details.lineNumber + 1})` : '';
  return `${text}${where}`;
}

async function run(opts, cdp, report) {
  const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
  const page = (method, params) => cdp.send(method, params, sessionId);

  let loaded;
  const loadFired = new Promise((r) => (loaded = r));
  cdp.on((msg) => {
    if (msg.sessionId !== sessionId) return;
    const p = msg.params;
    if (msg.method === 'Runtime.consoleAPICalled') {
      report.console.push({ type: p.type, text: p.args.map(formatRemoteObject).join(' ') });
    } else if (msg.method === 'Runtime.exceptionThrown') {
      report.errors.push(formatException(p.exceptionDetails));
    } else if (msg.method === 'Log.entryAdded' && p.entry.level === 'error') {
      report.console.push({ type: 'error', text: `${p.entry.text}${p.entry.url ? ` (${p.entry.url})` : ''}` });
    } else if (msg.method === 'Page.loadEventFired') {
      loaded();
    }
  });

  await Promise.all([page('Runtime.enable'), page('Page.enable'), page('Log.enable')]);
  const [width, height] = opts.viewport;
  await page('Emulation.setDeviceMetricsOverride', {
    width, height, deviceScaleFactor: opts.scale, mobile: width < 600,
  });

  const nav = await page('Page.navigate', { url: opts.url });
  if (nav.errorText) throw new Error(`navigation failed: ${nav.errorText}`);
  await loadFired;

  if (opts.waitFor) {
    while (true) {
      const r = await page('Runtime.evaluate', { expression: opts.waitFor, returnByValue: true, awaitPromise: true });
      if (r.result?.value) break;
      await new Promise((r) => setTimeout(r, 50));
    }
  }

  const source = opts.scriptPath === '-' ? readFileSync(0, 'utf8') : readFileSync(opts.scriptPath, 'utf8');
  const evaluated = await page('Runtime.evaluate', {
    expression: `(async () => {\n${source}\n})()\n//# sourceURL=test-script.js`,
    awaitPromise: true,
    returnByValue: true,
    userGesture: true,
  });
  if (evaluated.exceptionDetails) {
    report.errors.push(`test script threw: ${formatException(evaluated.exceptionDetails)}`);
  } else {
    report.result = evaluated.result.value ?? null;
  }

  if (opts.screenshot) {
    const shot = await page('Page.captureScreenshot', { format: 'png', captureBeyondViewport: !!opts.fullPage });
    writeFileSync(opts.screenshot, Buffer.from(shot.data, 'base64'));
    report.screenshot = opts.screenshot;
  }
}

async function main() {
  let opts;
  try {
    opts = parseArgs(process.argv.slice(2));
  } catch (e) {
    console.error(e.message);
    process.exit(EXIT.usage);
  }

  const profile = mkdtempSync(join(opts.dataDir, 'profile-'));
  const flags = [...BASE_FLAGS, ...opts.extraFlags];
  const proc = spawn(opts.chrome, [
    ...flags, '--remote-debugging-pipe', `--user-data-dir=${profile}`,
    `--window-size=${opts.viewport[0]},${opts.viewport[1]}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe', 'pipe', 'pipe'] });
  let chromeStderr = '';
  proc.stderr.on('data', (d) => (chromeStderr = (chromeStderr + d).slice(-4000)));

  const report = { ok: false, result: null, console: [], errors: [], url: opts.url, viewport: opts.viewport.join('x'), flags };
  let exitCode = EXIT.failed;
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(Object.assign(new Error(`timed out after ${opts.timeout}s`), { timeout: true })), opts.timeout * 1000);
  });
  const exited = new Promise((_, reject) => proc.on('exit', (code) => reject(new Error(`chrome exited early (code ${code}): ${chromeStderr.trim().split('\n').slice(-3).join(' | ')}`))));

  try {
    await Promise.race([run(opts, new Cdp(proc), report), timeout, exited]);
    report.ok = report.errors.length === 0;
    exitCode = report.ok ? EXIT.ok : EXIT.failed;
  } catch (e) {
    report.errors.push(e.message);
    exitCode = e.timeout ? EXIT.timeout : EXIT.failed;
  } finally {
    clearTimeout(timer);
    proc.removeAllListeners('exit');
    const chromeGone = proc.exitCode !== null || proc.signalCode !== null
      ? Promise.resolve()
      : new Promise((r) => proc.once('exit', r));
    proc.kill('SIGKILL');
    await chromeGone;
    rmSync(profile, { recursive: true, force: true });
  }
  process.stdout.write(JSON.stringify(report) + '\n');
  process.exit(exitCode);
}

main();

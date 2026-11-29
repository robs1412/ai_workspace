#!/usr/bin/env node
'use strict';

// Codex 0.159.0 rejects CLI config overrides on its automatic daemon route.
// Apply only Robert's owner markers to thread/start and thread/resume.
// The upstream daemon owns execution; this adapter never runs model turns.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { execFileSync, spawn } = require('node:child_process');
const WebSocket = require('ws'); // Available in this workspace's node_modules.

const CODEX = '/usr/local/bin/codex';
const WORKSPACE = '/Users/werkstatt/ai_workspace';
const wbContext = require('./workspaceboard_session_context.cjs');
const OWNER = {
  CODEX_OWNER_USER_ID: '1',
  CODEX_OWNER_LABEL: 'Robert',
  CODEX_OWNER_ROLE: 'ai-manager-robert',
  CODEX_OWNER_WORKSPACE: 'ai',
};

let directory;
let child;
let lastThreadId;
let finishing = false;
let shutdownTimer;
const connections = new Set();

function finish(code) {
  if (finishing) return;
  finishing = true;
  clearTimeout(shutdownTimer);
  for (const connection of connections) connection.terminate();
  if (directory) {
    // Remove only the socket and empty private directory created by this run.
    try { fs.unlinkSync(path.join(directory, 'control.sock')); } catch (e) {
      if (e.code !== 'ENOENT') process.exitCode = 1;
    }
    try { fs.rmdirSync(directory); } catch (e) {
      if (e.code !== 'ENOENT') process.exitCode = 1;
    }
  }
  if (lastThreadId) {
    // A direct CLI resume resets the owner config. Reapply it through this
    // launcher, and avoid the TUI's obsolete temporary-socket reconnect hint.
    console.log(`Resume with Robert identity: ${WORKSPACE}/scripts/robertcodex resume ${lastThreadId}`);
  }
  process.exit(process.exitCode || code);
}

function fail(message) {
  console.error(`Robert AI: ${message}`);
  if (child) child.kill('SIGTERM');
  finish(1);
}

function daemonMetadata() {
  const read = () => JSON.parse(execFileSync(
    CODEX, ['app-server', 'daemon', 'version'],
    { encoding: 'utf8', timeout: 15000, stdio: ['ignore', 'pipe', 'ignore'] },
  ));
  let metadata = read();
  if (metadata.status !== 'running') {
    execFileSync(CODEX, ['app-server', 'daemon', 'start'], {
      timeout: 30000, stdio: 'ignore',
    });
    metadata = read();
  }
  if (metadata.status !== 'running' || !path.isAbsolute(metadata.socketPath || '')) {
    throw new Error('daemon unavailable');
  }
  return metadata;
}

function upstreamAddress(socketPath) {
  // Support the installed ws 0.x as well as its current URL convention.
  const major = Number(require('ws/package.json').version.split('.')[0]);
  return `ws+unix://${socketPath}${major === 0 ? '' : ':/'}`;
}

function connect(client, socketPath) {
  const upstream = new WebSocket(upstreamAddress(socketPath));
  connections.add(client);
  connections.add(upstream);
  const pending = [];
  const starts = new Set();
  const timer = setTimeout(() => fail('shared server connection timed out.'), 15000);

  function send(target, data) {
    if (target.readyState === WebSocket.OPEN) {
      target.send(data, error => { if (error) fail('shared server connection failed.'); });
    }
  }
  upstream.on('open', () => {
    clearTimeout(timer);
    for (const message of pending) send(upstream, message);
    pending.length = 0;
  });
  client.on('message', raw => {
    let message;
    try { message = JSON.parse(raw); } catch { return fail('invalid client message.'); }
    if (message.method === 'thread/start' || message.method === 'thread/resume') {
      message.params = message.params || {};
      message.params.config = {
        ...message.params.config,
        'shell_environment_policy.set': wbContext.environment(OWNER),
      };
      starts.add(message.id);
    }
    const encoded = JSON.stringify(message);
    if (upstream.readyState === WebSocket.OPEN) send(upstream, encoded);
    else pending.push(encoded);
  });
  upstream.on('message', raw => {
    try {
      const message = JSON.parse(raw);
      if (starts.delete(message.id)) {
        const id = message.result?.thread?.id;
        if (/^[0-9a-f-]{36}$/.test(id || '')) { lastThreadId = id; wbContext.recordThread(id); }
      }
    } catch { return fail('invalid shared server message.'); }
    send(client, raw);
  });
  client.on('close', () => {
    clearTimeout(timer);
    upstream.close();
    connections.delete(client);
  });
  upstream.on('close', () => {
    clearTimeout(timer);
    client.close();
    connections.delete(upstream);
  });
  for (const connection of [client, upstream]) {
    connection.on('error', () => fail('shared server connection failed.'));
  }
}

function main() {
  const args = process.argv.slice(2);
  if (args.length && !(args.length === 2 && args[0] === 'resume' &&
      /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(args[1]))) {
    throw new Error('unsupported launcher arguments');
  }
  const metadata = daemonMetadata();
  const runtime = path.join(WORKSPACE, '.work');
  fs.mkdirSync(runtime, { recursive: true });
  directory = fs.mkdtempSync(path.join(runtime, 'robert-cli-'));
  fs.chmodSync(directory, 0o700);
  const socket = path.join(directory, 'control.sock');
  const server = http.createServer();
  const bridge = new WebSocket.Server({ server });
  bridge.on('connection', client => connect(client, metadata.socketPath));
  server.on('error', () => fail('could not open the local session connection.'));
  server.listen(socket, () => {
    fs.chmodSync(socket, 0o600);
    // Workspaceboard scrolls through tmux history, which the alternate screen bypasses.
    const terminalArgs = process.env.WORKSPACEBOARD_SESSION_ID ? ['--no-alt-screen'] : [];
    child = spawn(CODEX, ['--remote', `unix://${socket}`, '-C', WORKSPACE, ...terminalArgs, ...args], {
      stdio: 'inherit', env: process.env,
    });
    child.on('error', () => fail('could not launch Codex.'));
    child.on('exit', (code, signal) => finish(code ?? (signal ? 1 : 0)));
  });
}

function shutdown(signal) {
  if (finishing || shutdownTimer) return;
  if (!child || child.exitCode !== null || child.signalCode !== null) {
    finish(1);
    return;
  }
  if (!child.kill(signal)) {
    finish(1);
    return;
  }
  // A dead or unresponsive terminal client must not keep its adapter alive.
  // Only signal our own client; the shared execution daemon remains running.
  shutdownTimer = setTimeout(() => {
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL');
    finish(1);
  }, 3000);
}

for (const signal of ['SIGTERM', 'SIGHUP', 'SIGINT']) {
  process.on(signal, () => shutdown(signal));
}
try { main(); } catch { fail('could not prepare the shared server connection.'); }

/**
 * The engine process: start the project's `engine/` once and speak through the
 * line protocol.
 *
 * The plugin deliberately keeps no model state. The engine owns the voice
 * catalog, queue, playback and subtitle feed; the plugin only guarantees a
 * process and forwards short JSON requests.
 */
import { spawn, spawnSync } from 'node:child_process'
import { closeSync, existsSync, openSync, readFileSync, statSync } from 'node:fs'
import { connect } from 'node:net'
import { join } from 'node:path'

import { expandHome } from './config.js'
import { ensureEngineTree, enginePaths, hasEngineSource, writeEngineConfig } from './fs.js'

const PROTOCOL = 2

/** True when something is already listening on 127.0.0.1:port. */
export function portOpen(port, timeout = 400) {
  return new Promise((resolve) => {
    const socket = connect({ host: '127.0.0.1', port })
    const done = (open) => {
      socket.destroy()
      resolve(open)
    }
    socket.once('connect', () => done(true))
    socket.once('error', () => done(false))
    socket.setTimeout(timeout, () => done(false))
  })
}

export function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

/** Interpreter for the engine; an explicit setting wins, then the engine-adjacent venvs. */
export function pythonFor(settings) {
  const explicit = expandHome(settings.python || '')
  if (explicit) return explicit
  const paths = enginePaths(settings.engine)
  const candidates = process.platform === 'win32'
    ? [
        join(paths.root, 'env-gsv', 'Scripts', 'python.exe'),
        join(paths.root, '.venv', 'Scripts', 'python.exe'),
      ]
    : [
        join(paths.root, 'env-gsv', 'bin', 'python'),
        join(paths.root, '.venv', 'bin', 'python'),
      ]
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate
  }
  return 'python'
}

/** Last few lines of the engine log, for a start failure the user can act on. */
function logTail(path, lines = 12) {
  try {
    const text = readFileSync(path, 'utf8').trimEnd()
    return text.split(/\r?\n/).slice(-lines).join('\n')
  } catch {
    return ''
  }
}

function envFor(root) {
  const current = process.env.PYTHONPATH
  return {
    ...process.env,
    PYTHONPATH: current ? `${root}${process.platform === 'win32' ? ';' : ':'}${current}` : root,
    DAFIYU_ENGINE: root,
    PYTHONIOENCODING: 'utf-8',
  }
}

/**
 * Stop an engine and the process it may have spawned. Windows virtual
 * environments use a launcher process, so killing only the direct child can
 * leave the real server holding the port.
 */
export function stopEngine(child) {
  if (!child || child.exitCode !== null || !child.pid) return
  if (process.platform === 'win32') {
    const result = spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], {
      stdio: 'ignore',
      windowsHide: true,
      timeout: 5000,
    })
    if (!result.error && result.status === 0) return
  }
  try {
    child.kill()
  } catch {
    /* already gone */
  }
}

function spawnEngine(settings, tracked) {
  const paths = enginePaths(settings.engine)
  if (!hasEngineSource(settings.engine)) {
    throw new Error(
      `engine not found at ${paths.root}; set the engine folder to the project's engine/ directory`,
    )
  }
  ensureEngineTree(settings.engine)
  writeEngineConfig(paths.root, settings)
  const python = pythonFor(settings)
  const args = [
    '-m', 'src',
    '--engine', paths.root,
    'serve',
    '--port', String(settings.port),
    '--parent-pid', String(process.pid),
  ]
  if (!settings.play) args.push('--no-play')
  if (settings.backend) args.push('--backend', settings.backend)
  if (settings.backendPython) args.push('--backend-python', settings.backendPython)
  if (settings.device) args.push('--device', settings.device)
  if (settings.model) args.push('--model', settings.model)
  if (settings.voice) args.push('--voice', settings.voice)

  let logFd = 'ignore'
  try {
    logFd = openSync(paths.log, 'a')
  } catch {
    /* logging is best-effort */
  }
  const child = spawn(python, args, {
    cwd: paths.root,
    stdio: ['ignore', logFd, logFd],
    env: envFor(paths.root),
    windowsHide: true,
  })
  if (typeof logFd === 'number') {
    try {
      closeSync(logFd)
    } catch {
      /* the child owns its copy now */
    }
  }
  tracked.add(child)
  child.once('exit', () => tracked.delete(child))
  child.on('error', (error) => {
    // `spawn` failures do not set exitCode, so surface them to waitForPort.
    child.dafiyuStartError = error
    console.warn('[dafiyu-voice] engine failed to start:', error.message)
  })
  return { child, python, paths }
}

async function waitForPort(child, port, waitMs, logPath) {
  const deadline = Date.now() + waitMs
  while (Date.now() < deadline) {
    if (await portOpen(port)) return true
    if (child.dafiyuStartError) {
      throw new Error(`engine failed to start: ${child.dafiyuStartError.message}`)
    }
    if (child.exitCode !== null) {
      const tail = logTail(logPath)
      throw new Error(
        `engine exited with code ${child.exitCode}${tail ? `\n${tail}` : ''}`,
      )
    }
    await delay(300)
  }
  return false
}

/** One ask per port is enough; a tool call and a page warm-up can race. */
const starting = new Map()

/**
 * Start the engine if its port is closed. Children are tracked by the caller
 * so the plugin can stop whatever it started.
 * @returns {{listening: boolean, started: boolean, port: number, root: string}}
 */
export async function ensureEngine(settings, tracked, options = {}) {
  const port = Number(settings.port)
  if (await portOpen(port)) {
    return { listening: true, started: false, port, root: expandHome(settings.engine) }
  }
  if (starting.has(port)) return starting.get(port)

  const promise = (async () => {
    let spawned
    try {
      spawned = spawnEngine(settings, tracked)
    } catch (error) {
      throw new Error(
        `cannot start the voice engine: ${error instanceof Error ? error.message : String(error)}`,
      )
    }
    const waitMs = options.waitMs ?? 180000
    const listening = await waitForPort(spawned.child, port, waitMs, spawned.paths.log)
    if (!listening) {
      stopEngine(spawned.child)
      throw new Error(`voice engine did not start on port ${port} within ${Math.round(waitMs / 1000)}s`)
    }
    return {
      listening: true,
      started: true,
      port,
      pid: spawned.child.pid,
      root: spawned.paths.root,
      python: spawned.python,
    }
  })()
  starting.set(port, promise)
  try {
    return await promise
  } finally {
    starting.delete(port)
  }
}

/**
 * Send one JSON line and read one JSON line.
 * The protocol field is required: it is how an old daemon is rejected.
 */
export function ask(port, method, payload = {}, timeoutMs = 300000) {
  return new Promise((resolve, reject) => {
    const socket = connect({ host: '127.0.0.1', port })
    socket.setEncoding('utf8')
    let buffer = ''
    let settled = false
    const finish = (error, value) => {
      if (settled) return
      settled = true
      socket.destroy()
      if (error) reject(error)
      else resolve(value)
    }
    const timer = setTimeout(() => finish(new Error('voice engine timed out')), timeoutMs)
    socket.once('connect', () => {
      socket.write(`${JSON.stringify({ protocol: PROTOCOL, method, payload })}\n`)
    })
    socket.on('data', (chunk) => {
      buffer += chunk
      if (!buffer.includes('\n')) return
      clearTimeout(timer)
      const line = buffer.slice(0, buffer.indexOf('\n')).trim()
      try {
        const reply = JSON.parse(line)
        if (reply.protocol !== PROTOCOL) {
          finish(new Error(
            `voice engine speaks protocol ${reply.protocol ?? 'none'}, expected ${PROTOCOL}; `
            + 'stop the old voice daemon and try again',
          ))
        } else {
          finish(null, reply)
        }
      } catch {
        finish(new Error(`unreadable engine reply: ${line.slice(0, 200)}`))
      }
    })
    socket.once('error', (error) => {
      clearTimeout(timer)
      finish(new Error(`voice engine connection failed: ${error.message}`))
    })
    socket.once('end', () => {
      clearTimeout(timer)
      finish(new Error('voice engine closed the connection without a reply'))
    })
  })
}

/** Ensure the engine is up, then ask it to speak. */
export async function speakLine(settings, tracked, text, lang, options = {}) {
  await ensureEngine(settings, tracked, options)
  const reply = await ask(settings.port, 'speak', {
    text,
    display: text,
    lang,
    play: settings.play,
    voice: settings.voice,
    volume: settings.volume,
  }, options.timeoutMs ?? 300000)
  if (!reply || reply.ok !== true) {
    throw new Error(reply?.error || 'voice engine refused the line')
  }
  return reply
}

/** Engine status when it is up; `null` when it is not (never starts it). */
export async function engineStatus(settings, timeoutMs = 10000) {
  if (!(await portOpen(settings.port))) return null
  return ask(settings.port, 'status', {}, timeoutMs)
}

/** Best-effort log path, exported for the page's error text. */
export function engineLogPath(engine) {
  return enginePaths(engine).log
}

/** File size is a useful "it is doing something" signal on the page. */
export function logSize(engine) {
  try {
    return statSync(enginePaths(engine).log).size
  } catch {
    return 0
  }
}

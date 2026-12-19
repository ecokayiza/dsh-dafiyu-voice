/**
 * The engine process: start the project's `engine/` once and speak through the
 * line protocol.
 *
 * The plugin deliberately keeps no model state. The engine owns the voice
 * catalog, queue, playback and subtitle feed; the plugin only guarantees a
 * process and forwards short JSON requests.
 */
import { spawn, spawnSync } from 'node:child_process'
import { closeSync, existsSync, fstatSync, openSync, readSync, realpathSync } from 'node:fs'
import { connect } from 'node:net'
import { join, relative, resolve } from 'node:path'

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
  const paths = enginePaths(settings.engine)
  if (explicit) return /[\\/]/.test(explicit) ? resolve(paths.root, explicit) : explicit
  const executable = process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
  for (const directory of ['env-gsv', '.venv', 'env']) {
    const candidate = join(paths.root, directory, executable)
    if (existsSync(candidate)) return candidate
  }
  return 'python'
}

/** Last few lines of the engine log, for a start failure the user can act on. */
function logTail(path, lines = 12) {
  let fd
  try {
    fd = openSync(path, 'r')
    const size = fstatSync(fd).size
    const tail = Buffer.alloc(Math.min(size, 8192))
    const count = readSync(fd, tail, 0, tail.length, size - tail.length)
    const text = tail.toString('utf8', 0, count).trimEnd()
    return text.split(/\r?\n/).slice(-lines).join('\n')
  } catch {
    return ''
  } finally {
    if (fd !== undefined) closeSync(fd)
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
  if (!child || child.exitCode !== null || child.signalCode || !child.pid) return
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

  let logFd = 'ignore'
  try {
    logFd = openSync(paths.log, 'a')
  } catch {
    /* logging is best-effort */
  }
  let child
  try {
    child = spawn(python, args, {
      cwd: paths.root,
      stdio: ['ignore', logFd, logFd],
      env: envFor(paths.root),
      windowsHide: true,
    })
  } finally {
    if (typeof logFd === 'number') closeSync(logFd)
  }
  tracked.children.add(child)
  child.once('close', () => tracked.children.delete(child))
  child.on('error', (error) => {
    // `spawn` failures do not set exitCode, so surface them to waitForPort.
    child.dafiyuStartError = error
    console.warn('[dafiyu-voice] engine failed to start:', error.message)
  })
  return { child, python, paths }
}

async function waitForPort(child, port, waitMs, logPath, signal) {
  const deadline = Date.now() + waitMs
  while (Date.now() < deadline) {
    signal.throwIfAborted()
    if (child.dafiyuStartError) {
      throw new Error(`engine failed to start: ${child.dafiyuStartError.message}`)
    }
    if (child.exitCode !== null || child.signalCode) {
      const tail = logTail(logPath)
      throw new Error(
        `engine exited with code ${child.exitCode}${tail ? `\n${tail}` : ''}`,
      )
    }
    if (await portOpen(port)) return true
    await delay(300)
  }
  return false
}

/** A remount or process setting change invalidates outstanding starts and queued lines. */
export class EngineSession {
  children = new Set()
  controller = new AbortController()
  starting = null

  stop() {
    this.controller.abort()
    for (const child of this.children) stopEngine(child)
    this.children.clear()
  }
}

function verifyRoot(settings, report) {
  if (!report.ok) throw new Error(report.error || 'voice engine rejected the request')
  const root = enginePaths(settings.engine).root
  if (!report.root || !existsSync(root) || relative(realpathSync(root), report.root)) {
    throw new Error(`Port ${settings.port} does not belong to the voice engine at ${root}. Check the port and folder.`)
  }
  return report
}

async function verifyEngine(settings, signal) {
  const ping = await ask(settings.port, 'ping', {}, 10000, signal)
  // Older protocol 2 engines only advertise their workspace in status.
  const report = ping.ok && !ping.root ? await ask(settings.port, 'status', {}, 10000, signal) : ping
  verifyRoot(settings, report)
}

/**
 * Start the engine if its port is closed. Children are tracked by the caller
 * so the plugin can stop whatever it started.
 * @returns {{listening: boolean, started: boolean, port: number, root: string}}
 */
export async function ensureEngine(settings, tracked, options = {}) {
  const port = Number(settings.port)
  if (settings.subtitlePort === port) throw new Error('引擎端口和字幕端口不能相同。')
  const { signal } = tracked.controller
  signal.throwIfAborted()
  if (tracked.starting) return tracked.starting
  tracked.starting = (async () => {
    try {
      await verifyEngine(settings, signal)
      return { listening: true, started: false, port, root: enginePaths(settings.engine).root }
    } catch (error) {
      signal.throwIfAborted()
      // Only a refused connection means we should start a new process.
      if (error.cause?.code !== 'ECONNREFUSED') throw error
    }
    const spawned = spawnEngine(settings, tracked)
    const waitMs = options.waitMs ?? 180000
    try {
      if (!await waitForPort(spawned.child, port, waitMs, spawned.paths.log, signal)) {
        throw new Error(`voice engine did not start on port ${port} within ${Math.round(waitMs / 1000)}s`)
      }
      await verifyEngine(settings, signal)
    } catch (error) {
      if (!signal.aborted) stopEngine(spawned.child)
      throw error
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
  try {
    return await tracked.starting
  } finally {
    tracked.starting = null
  }
}

/**
 * Send one JSON line and read one JSON line.
 * The protocol field is required: it is how an old daemon is rejected.
 */
export function ask(port, method, payload = {}, timeoutMs = 300000, signal) {
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted()
    const line = JSON.stringify({ protocol: PROTOCOL, method, payload }) + '\n'
    if (Buffer.byteLength(line) > 1024 * 1024) throw new Error('voice request too large')
    const socket = connect({ host: '127.0.0.1', port, signal })
    socket.setEncoding('utf8')
    let buffer = ''
    let bytes = 0
    let settled = false
    const finish = (error, value) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      socket.destroy()
      if (error) reject(error)
      else resolve(value)
    }
    const timer = setTimeout(() => finish(new Error('voice engine timed out')), timeoutMs)
    socket.once('connect', () => {
      socket.write(line)
    })
    socket.on('data', (chunk) => {
      bytes += Buffer.byteLength(chunk)
      if (bytes > 8 * 1024 * 1024) return finish(new Error('voice engine reply too large'))
      const end = chunk.indexOf('\n')
      if (end < 0) {
        buffer += chunk
        return
      }
      const line = (buffer + chunk.slice(0, end)).trim()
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
      finish(new Error(`voice engine connection failed: ${error.message}`, { cause: error }))
    })
    socket.once('end', () => {
      finish(new Error('voice engine closed the connection without a reply'))
    })
  })
}

/** Ensure the engine is up, then ask it to speak. */
export async function speakLine(settings, tracked, text, lang, options = {}) {
  await ensureEngine(settings, tracked, options)
  const reply = await ask(settings.port, 'speak', {
    text,
    display: options.subtitle || text,
    lang,
    play: settings.play,
    voice: settings.voice,
    volume: settings.volume,
  }, options.timeoutMs ?? 300000, tracked.controller.signal)
  if (!reply || reply.ok !== true) {
    throw new Error(reply?.error || 'voice engine refused the line')
  }
  return reply
}

/** Engine status when it is up; `null` when it is not (never starts it). */
export async function engineStatus(settings, timeoutMs = 10000) {
  try {
    return verifyRoot(settings, await ask(settings.port, 'status', {}, timeoutMs))
  } catch (error) {
    if (error.cause?.code === 'ECONNREFUSED') return null
    throw error
  }
}

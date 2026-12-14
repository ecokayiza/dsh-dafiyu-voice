/**
 * Host-half probe: runs the real plugin modules with tiny schemastery/tool
 * shims and a mocked Cordis context. No engine is started; this checks the
 * settings route, layer lookup, persistence callback and tool registration.
 *
 *   node test/probe.mjs
 */
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const source = join(here, '..', 'lib')
const temporary = join(here, '.probe')
rmSync(temporary, { recursive: true, force: true })
mkdirSync(temporary, { recursive: true })
writeFileSync(join(temporary, 'package.json'), '{"type":"module"}\n')

const shim = `
const z = (() => {
  const make = () => {
    const api = {
      _default: undefined,
      default(value) { api._default = value; return api },
      description() { return api },
      min() { return api },
      max() { return api },
      step() { return api },
    }
    return api
  }
  return {
    string: () => make(),
    number: () => make(),
    natural: () => make(),
    boolean: () => make(),
    object(shape) {
      return (input) => {
        const out = {}
        for (const [key, spec] of Object.entries(shape || {})) {
          const value = input && Object.prototype.hasOwnProperty.call(input, key)
            ? input[key]
            : spec && spec._default
          if (value !== undefined) out[key] = value
        }
        return out
      }
    },
  }
})()
const defineTool = (spec) => spec
`

for (const name of ['config.js', 'engine.js', 'fs.js', 'index.js', 'persona.js', 'service.js', 'tool.js']) {
  let text = readFileSync(join(source, name), 'utf8')
  text = text.replace(/^import .* from '@deepseek-ai\/[^']+'\r?\n/gm, '')
  writeFileSync(join(temporary, name), `${shim}\n${text}`)
}

const mod = await import(pathToFileURL(join(temporary, 'index.js')).href)

const routes = []
const effects = []
const tools = []
let prompt = null
let saved = null
const engine = join(temporary, 'engine')
mkdirSync(join(engine, 'src'), { recursive: true })
writeFileSync(join(engine, 'src', '__init__.py'), '')

const connection = {
  fetch: {
    register(route) {
      routes.push(route)
      return () => {}
    },
  },
}

let editorOverride = { engine, autoStart: false, port: 19792 }
const editor = {
  configuration() {
    return [{
      entry: { id: 'include:dsh-dafiyu-voice' },
      inherited: {},
      override: editorOverride,
    }]
  },
  async edit(entry, change) {
    saved = change(entry, editorOverride)
    editorOverride = saved
    return saved
  },
}

const ctx = {
  get(name) {
    if (name === 'connection') return connection
    if (name === 'configEditor') return editor
    return undefined
  },
  inject(_deps, callback) {
    callback(ctx)
    return () => {}
  },
  effect(fn, label) {
    effects.push(label)
    const stop = fn()
    return () => { if (typeof stop === 'function') stop() }
  },
  systemPrompt: {
    section(section) {
      prompt = section
      return section
    },
  },
  tools: {
    register(tool) {
      tools.push(tool)
      return () => {}
    },
  },
}

mod.apply(ctx, { engine, autoStart: false })

let failed = 0
const check = (name, ok, detail = '') => {
  if (!ok) failed += 1
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ` — ${detail}` : ''}`)
}

check('plugin name', mod.name === 'dafiyu-voice', mod.name)
check('effects', effects.includes('dafiyu-voice.tool()') && effects.includes('dafiyu-voice.prompt()'), effects.join(', '))
check('persona is dynamic', prompt?.name === 'voice:dafiyu-voice' && typeof prompt?.text === 'function')
check('route registered', routes.length === 1 && routes[0].path === '/api/dafiyu-voice/voice', routes[0]?.path)
check('route is POST', routes[0]?.methods?.includes('POST'))
check('speak tool registered', tools[0]?.name === 'speak', tools[0]?.name)

const post = async (payload) => {
  const response = await routes[0].fetch(new Request('http://127.0.0.1/api/dafiyu-voice/voice', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'r1', payload }),
  }))
  return response.json()
}

const read = await post({ method: 'settings.get', payload: {} })
check('settings.get ok', read.result?.ok === true, JSON.stringify(read.result?.error || ''))
check('settings.get port', read.result?.value?.settings?.port === 19792, String(read.result?.value?.settings?.port))
check('settings.get editable', read.result?.value?.editable === true)
check('settings.get engine', read.result?.value?.root === engine, read.result?.value?.root)
check('settings.get engine source', read.result?.value?.engine_source === true)
check('engine tree created', existsSync(join(engine, 'voices')) && existsSync(join(engine, 'models')))

const write = await post({ method: 'settings.save', payload: { volume: 0.8, speed: 1.2, persona: '测试人设' } })
check('settings.save ok', write.result?.ok === true, JSON.stringify(write.result?.error || ''))
check('settings.save callback', saved?.volume === 0.8 && saved?.speed === 1.2, `volume=${saved?.volume} speed=${saved?.speed}`)
check('settings.save response', write.result?.value?.settings?.volume === 0.8 && write.result?.value?.settings?.speed === 1.2)
check('persona update', prompt?.text?.() === '测试人设', prompt?.text?.())

// The profile row can be edited from outside this page. Operations must pick
// up that value instead of using the snapshot captured at mount time.
editorOverride = { ...editorOverride, volume: 0.66 }
const external = await post({ method: 'settings.get', payload: {} })
check(
  'settings refresh external config',
  external.result?.value?.settings?.volume === 0.66,
  String(external.result?.value?.settings?.volume),
)

const modelWrite = await post({
  method: 'settings.save',
  payload: { modelBackend: 'gpt-sovits', modelOptions: { steps: 20, seed: 7 } },
})
const modelPath = join(engine, 'models', 'adapters', 'gpt-sovits.json')
let modelSaved = {}
try {
  modelSaved = JSON.parse(readFileSync(modelPath, 'utf8'))
} catch {
  /* checked below */
}
check(
  'model options saved beside adapter',
  modelWrite.result?.ok === true && modelSaved.steps === 20 && modelSaved.seed === 7,
  modelPath,
)

const bad = await post({ method: 'settings.save', payload: { engine: '' } })
check('empty engine ignored', bad.result?.ok === true && bad.result?.value?.root === engine, bad.result?.value?.root)

const status = await post({ method: 'daemon.status', payload: {} })
check('daemon.status ok', status.result?.ok === true)
check('daemon.status down', status.result?.value?.listening === false)

// A fake engine that holds the speak reply for a while: the tool must return
// the queue acknowledgement before that reply arrives.
const fakeEngine = createServer((socket) => {
  socket.setEncoding('utf8')
  let buffer = ''
  socket.on('data', (chunk) => {
    buffer += chunk
    if (!buffer.includes('\n')) return
    setTimeout(() => {
      if (socket.destroyed) return
      const failed = buffer.includes('bg-fail')
      socket.write(`${JSON.stringify({
        protocol: 2,
        version: 'test',
        ...(failed
          ? { ok: false, error: 'fake synthesis failure' }
          : { ok: true, path: 'out/test.wav', dur: 0.1, engine: 'fake' }),
      })}\n`)
      socket.end()
    }, 600)
  })
})
await new Promise((resolve) => fakeEngine.listen(19792, '127.0.0.1', resolve))
try {
  const startedAt = Date.now()
  const queued = await tools[0].execute({ text: '异步测试', lang: 'zh' })
  const elapsed = Date.now() - startedAt
  check('speak tool returns before synthesis', queued?.ok === true && queued?.queued === true && elapsed < 400, `${elapsed}ms`)
  await new Promise((resolve) => setTimeout(resolve, 800))

  await tools[0].execute({ text: 'bg-fail', lang: 'zh' })
  await new Promise((resolve) => setTimeout(resolve, 800))
  const failed = await post({ method: 'settings.get', payload: {} })
  check(
    'background speak failure is visible',
    /fake synthesis failure/.test(failed.result?.value?.last_error?.message || ''),
    failed.result?.value?.last_error?.message || '',
  )
} finally {
  fakeEngine.close()
}

const unknown = await post({ method: 'nope', payload: {} })
check('unknown method rejected', unknown.result?.ok === false && unknown.result?.error?.code === 'dafiyu-voice/bad-request')

const missingEngine = join(temporary, 'missing-engine')
const missing = await post({ method: 'settings.save', payload: { engine: missingEngine } })
check(
  'wrong engine is not materialized',
  missing.result?.ok === true
    && !existsSync(missingEngine)
    && missing.result?.value?.engine_source === false,
  missing.result?.value?.root,
)
let missingSpeech = ''
try {
  await tools[0].execute({ text: '没有引擎', lang: 'zh' })
} catch (error) {
  missingSpeech = error instanceof Error ? error.message : String(error)
}
check(
  'speak fails fast without engine',
  /Voice engine not found/.test(missingSpeech),
  missingSpeech,
)

const missingPython = join(temporary, 'missing-python.exe')
await post({ method: 'settings.save', payload: { engine, python: missingPython } })
let missingPythonSpeech = ''
try {
  await tools[0].execute({ text: '没有解释器', lang: 'zh' })
} catch (error) {
  missingPythonSpeech = error instanceof Error ? error.message : String(error)
}
check(
  'speak fails fast without interpreter',
  /Python interpreter not found/.test(missingPythonSpeech),
  missingPythonSpeech,
)

// A Python venv uses a launcher process on Windows. Stopping the engine must
// take its server child down too, or the next start inherits an occupied port.
const { stopEngine } = await import(pathToFileURL(join(temporary, 'engine.js')).href)
const treeDir = join(temporary, 'tree')
mkdirSync(treeDir, { recursive: true })
const grandchildPidFile = join(treeDir, 'grandchild.pid')
const childScript = process.platform === 'win32'
  ? `const { spawn } = require('node:child_process'); const fs = require('node:fs'); const c = spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000)'], { stdio: 'ignore' }); fs.writeFileSync(${JSON.stringify(grandchildPidFile)}, String(c.pid)); setInterval(() => {}, 1000);`
  : 'setInterval(() => {}, 1000)'
const treeChild = spawn(process.execPath, ['-e', childScript], { stdio: 'ignore' })
let grandchildPid = 0
if (process.platform === 'win32') {
  const started = Date.now()
  while (!existsSync(grandchildPidFile) && Date.now() - started < 5000) {
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
  if (existsSync(grandchildPidFile)) grandchildPid = Number(readFileSync(grandchildPidFile, 'utf8'))
}
await new Promise((resolve) => setTimeout(resolve, 200))
const alive = (pid) => {
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}
stopEngine(treeChild)
await new Promise((resolve) => setTimeout(resolve, 600))
check(
  'stopEngine stops the whole child tree',
  !alive(treeChild.pid) && (grandchildPid === 0 || !alive(grandchildPid)),
  `launcher=${treeChild.pid} server=${grandchildPid}`,
)

if (process.env.DAFIYU_E2E) {
  const { effectiveConfig } = await import(pathToFileURL(join(temporary, 'config.js')).href)
  const { ensureEngine, ask } = await import(pathToFileURL(join(temporary, 'engine.js')).href)
  const e2e = effectiveConfig({
    engine: process.env.DAFIYU_E2E_ENGINE,
    python: process.env.DAFIYU_E2E_PYTHON,
    port: Number(process.env.DAFIYU_E2E_PORT || 19792),
    subtitlePort: Number(process.env.DAFIYU_E2E_SUBTITLE_PORT || 19793),
    backendRoot: process.env.DAFIYU_E2E_BACKEND,
    play: false,
    autoStart: false,
  })
  const tracked = new Set()
  try {
    const started = await ensureEngine(e2e, tracked, { waitMs: 60000 })
    const state = await ask(e2e.port, 'status', {}, 10000)
    check('e2e engine started', started.listening === true && state.protocol === 2, `pid ${state.pid}`)
    const spoken = await ask(e2e.port, 'speak', { text: '你好，测试。', play: false }, 180000)
    check('e2e speak', spoken.ok === true && spoken.engine === 'gpt-sovits', `${spoken.dur}s ${spoken.path}`)
  } finally {
    for (const child of tracked) child.kill()
  }
}

rmSync(temporary, { recursive: true, force: true })
process.exit(failed ? 1 : 0)

/**
 * dsh-dafiyu-voice host half.
 *
 * Five jobs, all scoped to the plugin being enabled:
 *  1. inject the global voice persona into the system prompt,
 *  2. register the global `speak` tool,
 *  3. keep one engine process warm and stop whatever it started on dispose,
 *  4. publish the engine-owned settings to `<engine>/config.json`, and
 *  5. serve the sidebar page over one exact Fetch route.
 *
 * The engine is a separate project: it owns models, voices, training and
 * playback. This file only knows where that one folder is.
 */
import { isDeepStrictEqual } from 'node:util'
import { effectiveConfig, isRecord, sanitizeSettings } from './config.js'
import { EngineSession, ensureEngine, speakLine } from './engine.js'
import { ensureEngineTree, hasEngineSource, writeEngineConfig, writeModelOptions } from './fs.js'
import { status as readStatus, voices as listVoices, warm as warmEngine } from './service.js'
import { createSpeakTool } from './tool.js'

export { Config } from './config.js'

/** Cordis plugin name. */
export const name = 'dafiyu-voice'

/** Required host services. */
export const inject = ['systemPrompt', 'tools']

const VOICE_ENDPOINT = 'dafiyu-voice/voice'
const VOICE_ROUTE = `/api/${VOICE_ENDPOINT}`

/** Reply in the envelope Connection's shared channel expects. */
function rpcReply(rpcId, result) {
  const value = result.ok === false
    ? { ...result, error: { ...result.error, details: result.error.details ?? {} } }
    : result
  return Response.json({ type: 'server-response', rpcId, result: value })
}

function rpcFailure(code, message) {
  return { ok: false, error: { code, message } }
}

function readLayers(configuration) {
  const list = typeof configuration === 'function' ? configuration() : []
  const rows = Array.isArray(list) ? list : []
  for (const row of rows) {
    const entry = row?.entry ?? row
    if (!entry) continue
    const probes = [entry.id, entry.name, entry.options?.name, entry.moduleName, entry.packageName]
      .filter((value) => typeof value === 'string')
    if (!probes.some((value) => value.includes('dafiyu-voice'))) continue
    return {
      entry,
      inherited: isRecord(row?.inherited) ? row.inherited : {},
      override: isRecord(row?.override) ? row.override : {},
    }
  }
  return null
}

function boot(ctx, config) {
  const settings = effectiveConfig(config)
  let tracked = new EngineSession()
  const state = { config: settings, syncError: null, lastError: null, editable: false }

  function editorState() {
    const editor = typeof ctx.get === 'function' ? ctx.get('configEditor') : undefined
    if (!editor || typeof editor.configuration !== 'function') return null
    const layers = readLayers(editor.configuration.bind(editor))
    if (!layers) return null
    const settingsNow = effectiveConfig({ ...layers.inherited, ...layers.override })
    return { editor, layers, settings: settingsNow }
  }

  function syncSettings(next) {
    if (['engine', 'port', 'subtitlePort', 'python'].some((key) => state.config[key] !== next[key])) {
      tracked.stop()
      tracked = new EngineSession()
      state.lastError = null
    }
    state.config = next
    state.syncError = null
    if (hasEngineSource(next.engine)) {
      try {
        ensureEngineTree(next.engine)
        writeEngineConfig(next.engine, next)
      } catch (error) {
        // Keep the page and prompt usable so the user can correct the folder.
        state.syncError = `无法同步引擎设置，请检查目录和写入权限后重新保存。${error.message}`
      }
    }
  }

  // Also pick up profile edits made outside the voice page.
  function currentSettings() {
    let current
    try {
      current = editorState()
    } catch (error) {
      console.warn('[dafiyu-voice] could not refresh settings:', error?.message)
    }
    state.editable = typeof current?.editor.edit === 'function'
    if (current && !isDeepStrictEqual(current.settings, state.config)) syncSettings(current.settings)
    return state.config
  }

  function runtimeSettings() {
    const current = currentSettings()
    if (state.syncError) throw new Error(state.syncError)
    return current
  }

  try {
    syncSettings(editorState()?.settings ?? settings)
  } catch (error) {
    console.warn('[dafiyu-voice] cannot initialize settings:', error?.message)
  }

  // Own the child processes even when autoStart is off: the first tool call
  // may start the engine, and dispose must still stop it.
  ctx.effect(() => {
    if (state.config.autoStart && !state.syncError) {
      const session = tracked
      ensureEngine(state.config, session).catch((error) => {
        if (session.controller.signal.aborted) return
        state.lastError = { message: error.message, at: new Date().toISOString() }
        console.warn('[dafiyu-voice] auto-start failed:', error?.message)
      })
    }
    return () => {
      tracked.stop()
      console.log('[dafiyu-voice] engine stopped')
    }
  }, 'dafiyu-voice.engine()')

  const speakTool = createSpeakTool(runtimeSettings, () => tracked, {
    onError(error) {
      state.lastError = {
        message: error instanceof Error ? error.message : String(error),
        at: new Date().toISOString(),
      }
    },
    onSuccess() {
      state.lastError = null
    },
  })
  ctx.effect(() => ctx.tools.register(speakTool), 'dafiyu-voice.tool()')

  async function show(settingsNow) {
    const report = await readStatus(settingsNow, state.editable)
    return { ...report, sync_error: state.syncError, last_error: state.lastError }
  }

  async function handle(method, payload) {
    if (method === 'settings.get' || method === 'daemon.status') {
      return { ok: true, value: await show(currentSettings()) }
    }

    if (method === 'settings.save') {
      if (!isRecord(payload)) return rpcFailure('dafiyu-voice/bad-request', 'settings must be an object')
      const editor = typeof ctx.get === 'function' ? ctx.get('configEditor') : undefined
      if (!editor || typeof editor.edit !== 'function' || typeof editor.configuration !== 'function') {
        return rpcFailure('dafiyu-voice/unavailable', 'This Harness cannot persist plugin settings from the page.')
      }
      const current = editorState()
      if (!current) return rpcFailure('dafiyu-voice/unavailable', 'Voice plugin row not found in this profile.')
      const next = effectiveConfig(sanitizeSettings(current.settings, payload))
      if (next.port === next.subtitlePort) {
        return rpcFailure('dafiyu-voice/bad-request', '引擎端口和字幕端口不能相同。')
      }
      const modelBackend = String(payload.modelBackend || '').trim()
      if (modelBackend || Object.hasOwn(payload, 'modelOptions')) {
        if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(modelBackend)
          || !isRecord(payload.modelOptions)
          || current.settings.engine !== next.engine
          || (next.backend !== 'auto' && next.backend !== modelBackend)) {
          return rpcFailure('dafiyu-voice/bad-request', '模型参数与当前引擎或适配器不匹配。')
        }
      }
      await current.editor.edit(current.layers.entry, () => next)
      state.editable = true

      syncSettings(next)
      if (state.syncError) return rpcFailure('dafiyu-voice/engine', state.syncError)
      try {
        if (modelBackend && hasEngineSource(next.engine)) {
          writeModelOptions(next.engine, modelBackend, payload.modelOptions)
        }
      } catch (error) {
        return rpcFailure('dafiyu-voice/engine', `全局设置已保存，模型参数写入失败。${error.message}`)
      }
      return { ok: true, value: await show(next) }
    }

    if (method === 'daemon.warm') {
      const report = await warmEngine(runtimeSettings(), tracked)
      state.lastError = null
      return { ok: true, value: report }
    }

    if (method === 'voice.test') {
      const text = typeof payload?.text === 'string' ? payload.text.trim() : ''
      if (!text) return rpcFailure('dafiyu-voice/bad-request', '测试文本不能为空')
      if (payload.subtitle !== undefined && typeof payload.subtitle !== 'string') {
        return rpcFailure('dafiyu-voice/bad-request', '字幕必须是文本')
      }
      const reply = await speakLine(runtimeSettings(), tracked, text, payload.lang || 'auto', {
        subtitle: payload.subtitle?.trim(),
      })
      state.lastError = null
      return { ok: true, value: reply }
    }

    if (method === 'engine.voices') {
      const catalog = listVoices(currentSettings())
      return { ok: true, value: catalog }
    }

    return rpcFailure('dafiyu-voice/bad-request', `unknown voice operation: ${String(method)}`)
  }

  function serve(connection) {
    const fetch = connection?.fetch
    if (typeof fetch?.register !== 'function') {
      console.warn('[dafiyu-voice] this Host exposes no connection Fetch routes; the sidebar page cannot read settings')
      return
    }

    ctx.effect(() => fetch.register({
      path: VOICE_ROUTE,
      methods: ['POST'],
      requestBody: 'buffered',
      async fetch(request) {
        if (request.method !== 'POST') return new Response('method not allowed', { status: 405 })
        let message
        try {
          message = await request.json()
        } catch {
          return new Response('body is not JSON', { status: 400 })
        }
        const inner = isRecord(message) && message.type === 'client-request' ? message.payload : message
        const call = isRecord(inner) && typeof inner.method === 'string' ? inner : null
        const rpcId = typeof message?.rpcId === 'string' ? message.rpcId : 'dv-invalid'
        if (!call) return rpcReply(rpcId, rpcFailure('dafiyu-voice/bad-request', 'Invalid voice settings request.'))
        try {
          return rpcReply(rpcId, await handle(call.method, call.payload))
        } catch (error) {
          return rpcReply(rpcId, rpcFailure(
            'dafiyu-voice/internal',
            error instanceof Error ? error.message : String(error),
          ))
        }
      },
    }), 'dafiyu-voice.route()')
    console.log(`[dafiyu-voice] settings API listening on ${VOICE_ROUTE}`)
  }

  let direct
  try {
    direct = typeof ctx.get === 'function' ? ctx.get('connection') : undefined
  } catch (error) {
    console.warn('[dafiyu-voice] ctx.get(connection) threw:', error?.message)
  }
  if (direct) {
    serve(direct)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['connection'], (scoped) => serve(scoped?.connection))
  } else {
    console.warn('[dafiyu-voice] no Host connection service; the sidebar page cannot read settings')
  }

  ctx.effect(() => ctx.systemPrompt.section({
    name: 'voice:dafiyu-voice',
    order: 120,
    // Resolve at assembly time so editing `persona` in the sidebar takes
    // effect without remounting the plugin.
    text: () => currentSettings().persona,
  }), 'dafiyu-voice.prompt()')
}

export function apply(ctx, config) {
  try {
    boot(ctx, config)
  } catch (error) {
    console.warn('[dafiyu-voice] mount failed:', error?.message)
    throw error
  }
}

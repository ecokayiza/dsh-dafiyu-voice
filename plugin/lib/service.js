/**
 * Host-side operations behind the sidebar page and the `speak` tool.
 *
 * Everything here is a pure function of (settings, tracked children): the
 * route handler owns config persistence, this module owns talking to the
 * engine and reading the engine's voice catalog.
 */
import { engineStatus, ensureEngine, ask, pythonFor, speakLine } from './engine.js'
import { enginePaths, hasEngineSource, readJson, readVoices } from './fs.js'

/** The settings page's status block, from disk when the engine is down. */
export async function status(settings, editable) {
  let remote = null
  let connectionError = null
  try {
    remote = await engineStatus(settings)
  } catch (error) {
    connectionError = error.message
  }
  const catalog = remote || readVoices(settings.engine)
  const paths = enginePaths(settings.engine)
  return {
    settings,
    port: settings.port,
    listening: Boolean(remote?.ok),
    editable: Boolean(editable),
    root: paths.root,
    python: pythonFor(settings),
    engine_source: hasEngineSource(settings.engine),
    version: remote?.version ?? null,
    engine: remote,
    connection_error: connectionError,
    voices: catalog.voices,
    voice_errors: catalog.voice_errors ?? catalog.errors,
    config: readJson(paths.config),
    log: paths.log,
  }
}

/** Start the engine and wait for its port; returns the warm status. */
export async function warm(settings, tracked) {
  const started = await ensureEngine(settings, tracked, { waitMs: 180000 })
  const report = await ask(settings.port, 'warm', {}, 180000, tracked.controller.signal)
  if (report.ok !== true || !report.warmed) {
    throw new Error(report.error || 'voice engine did not confirm model warm-up')
  }
  if (report.voice_error) throw new Error(report.voice_error)
  if (report.backend?.missing?.length) throw new Error(report.backend.missing.join(', '))
  return {
    listening: started.listening,
    started: started.started,
    port: settings.port,
    root: started.root,
    engine: report?.backend?.name || settings.backend || 'auto',
    status: report,
  }
}

/** One spoken test line, using the same path as the tool. */
export async function test(settings, tracked, text, lang = 'auto') {
  return speakLine(settings, tracked, text, lang)
}

/** Local catalog for the page's voice picker (works with the engine down). */
export function voices(settings) {
  return readVoices(settings.engine)
}

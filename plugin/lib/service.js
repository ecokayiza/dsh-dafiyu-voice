/**
 * Host-side operations behind the sidebar page and the `speak` tool.
 *
 * Everything here is a pure function of (settings, tracked children): the
 * route handler owns config persistence, this module owns talking to the
 * engine and reading the engine's voice catalog.
 */
import { engineStatus, ensureEngine, ask, pythonFor } from './engine.js'
import { enginePaths, hasEngineSource, readJson, readVoices } from './fs.js'

/** The settings page's status block, from disk when the engine is down. */
export async function status(settings, tracked, editable) {
  const local = readVoices(settings.engine)
  const remote = await engineStatus(settings).catch(() => null)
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
    voices: remote?.voices ?? local.voices,
    voice_errors: remote?.voice_errors ?? local.errors,
    config: readJson(paths.config),
    log: paths.log,
  }
}

/** Start the engine and wait for its port; returns the warm status. */
export async function warm(settings, tracked) {
  const started = await ensureEngine(settings, tracked, { waitMs: 180000 })
  let report = null
  try {
    report = await ask(settings.port, 'warm', {}, 180000)
  } catch {
    /* the port is up; the page can still show the engine's own status */
  }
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
  await ensureEngine(settings, tracked, { waitMs: 180000 })
  const reply = await ask(settings.port, 'speak', {
    text,
    display: text,
    lang,
    play: settings.play,
    voice: settings.voice,
    volume: settings.volume,
  }, 300000)
  if (!reply || reply.ok !== true) {
    throw new Error(reply?.error || 'voice engine refused the test line')
  }
  return reply
}

/** Local catalog for the page's voice picker (works with the engine down). */
export function voices(settings) {
  return readVoices(settings.engine)
}

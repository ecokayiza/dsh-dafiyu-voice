/**
 * Engine filesystem helpers used by the host half.
 *
 * The plugin never parses a voice's audio or weights; it only needs enough to
 * show the catalog and to point the engine at the right directory.
 */
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, statSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, resolve } from 'node:path'

import { isDeepStrictEqual } from 'node:util'
import { expandHome, isRecord, toEngineConfig } from './config.js'

/** All paths the engine tree owns, created on demand. */
export function enginePaths(engine) {
  const root = resolve(expandHome(engine))
  const source = join(root, 'src')
  return {
    root,
    source,
    config: join(root, 'config.json'),
    work: join(root, 'work'),
    out: join(root, 'out'),
    logs: join(root, 'logs'),
    voices: join(root, 'voices'),
    models: join(root, 'models'),
    log: join(root, 'logs', 'engine.log'),
  }
}

/** True when the folder contains the Python engine, not just generated output. */
export function hasEngineSource(engine) {
  return existsSync(join(enginePaths(engine).source, '__init__.py'))
}

/** Create the engine skeleton; safe to call repeatedly. */
export function ensureEngineTree(engine) {
  const paths = enginePaths(engine)
  for (const directory of [
    paths.root, paths.source, paths.work, paths.out, paths.logs,
    paths.voices, paths.models,
  ]) {
    mkdirSync(directory, { recursive: true })
  }
  return paths
}

/** Read JSON, returning `fallback` when the file is absent or unreadable. */
export function readJson(path, fallback = null) {
  try {
    return JSON.parse(readFileSync(path, 'utf8'))
  } catch {
    return fallback
  }
}

/** Write JSON atomically: a reader never sees a half-written manifest. */
export function writeJsonAtomic(path, data) {
  if (isDeepStrictEqual(readJson(path), data)) return path
  mkdirSync(dirname(path), { recursive: true })
  const temporary = `${path}.${process.pid}.tmp`
  writeFileSync(temporary, `${JSON.stringify(data, null, 2)}\n`, 'utf8')
  renameSync(temporary, path)
  return path
}

/** Write the engine-owned subset of the settings. */
export function writeEngineConfig(engine, settings) {
  const paths = enginePaths(engine)
  return writeJsonAtomic(paths.config, toEngineConfig(settings))
}

/**
 * Model-scoped values live beside the adapter, not in the global config.
 * The filename is the adapter's NAME; the engine validates every value again
 * against that adapter's OPTIONS schema before it is used.
 */
export function writeModelOptions(engine, backend, values) {
  const paths = enginePaths(engine)
  const name = String(backend || '').trim()
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(name)) {
    throw new Error(`invalid backend name: ${backend}`)
  }
  if (!isRecord(values)) throw new Error('model options must be an object')
  return writeJsonAtomic(join(paths.models, 'adapters', `${name}.json`), values)
}

function resolveFrom(directory, value) {
  if (typeof value !== 'string' || !value.trim()) return null
  const path = expandHome(value)
  return isAbsolute(path) ? path : resolve(directory, path)
}

function summariseVoice(directory, manifest) {
  const samples = {}
  if (isRecord(manifest.samples)) {
    for (const [lang, entry] of Object.entries(manifest.samples)) {
      if (!isRecord(entry)) continue
      const audio = resolveFrom(directory, entry.audio)
      samples[lang] = {
        lang,
        audio: audio || '',
        text: String(entry.text || ''),
        exists: Boolean(audio && statSync(audio, { throwIfNoEntry: false })?.isFile()),
      }
    }
  }
  const weights = {}
  if (isRecord(manifest.weights)) {
    for (const [version, entry] of Object.entries(manifest.weights)) {
      if (!isRecord(entry)) continue
      weights[version] = {
        gpt: resolveFrom(directory, entry.gpt) || '',
        sovits: resolveFrom(directory, entry.sovits) || '',
      }
    }
  }
  const languages = Array.isArray(manifest.languages)
    ? manifest.languages.filter((item) => typeof item === 'string')
    : Object.keys(samples)
  return {
    id: String(manifest.id || directory.split(/[\\/]/).pop() || ''),
    name: String(manifest.name || manifest.id || ''),
    description: String(manifest.description || ''),
    backend: String(manifest.backend || 'gpt-sovits'),
    languages,
    samples,
    weights,
    root: directory,
    master: directory.split(/[\\/]/).pop() === 'master',
    ready: Object.values(samples).some((sample) => sample.exists && sample.text.trim()),
  }
}

/**
 * Read every voice manifest under `<engine>/voices`.
 * A broken directory is reported, never allowed to hide the others.
 */
export function readVoices(engine) {
  const paths = enginePaths(engine)
  const voices = []
  const errors = []
  if (!existsSync(paths.voices)) return { voices, errors }
  let directories
  try {
    directories = readdirSync(paths.voices, { withFileTypes: true })
  } catch (error) {
    return { voices, errors: [error.message] }
  }
  for (const entry of directories) {
    if (!entry.isDirectory()) continue
    const directory = join(paths.voices, entry.name)
    const manifest = readJson(join(directory, 'voice.json'))
    if (!isRecord(manifest)) {
      errors.push(`${entry.name}: voice.json is missing or unreadable`)
      continue
    }
    try {
      voices.push(summariseVoice(directory, manifest))
    } catch (error) {
      errors.push(`${entry.name}: ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  voices.sort((a, b) => a.id.localeCompare(b.id))
  return { voices, errors }
}

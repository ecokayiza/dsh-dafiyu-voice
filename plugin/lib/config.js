/**
 * Plugin configuration: the schema the DSH settings UI renders, the clamps the
 * fetch route applies, and the mapping onto the engine's snake_case config.
 *
 * The engine owns `config.json` (global settings) and its own folder (*where the
 * code, models, voices and output live*). The plugin names the folder and the
 * interpreter; global settings cross in `toEngineConfig`, while each adapter's
 * model-specific knobs are discovered from the engine and written separately.
 */
import { fileURLToPath } from 'node:url'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import z from '@deepseek-ai/schemastery'

import { DEFAULT_PERSONA } from './persona.js'

/** Default engine: the sibling `engine/` folder in this project checkout. */
export const DEFAULT_ENGINE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'engine')

/** Runtime schema — every field surfaces on the plugin settings page. */
export const Config = z.object({
  engine: z.string().default(DEFAULT_ENGINE)
    .description('Engine project folder: code, models, voices, config and output'),
  python: z.string().default('')
    .description('Interpreter override; empty tries env-gsv, .venv, env, then python on PATH'),

  port: z.natural().default(8792).description('Engine TCP port'),
  subtitlePort: z.natural().default(8793)
    .description('Local subtitle feed port read by the whale widget (0 disables it)'),
  autoStart: z.boolean().default(true).description('Start the engine with the plugin'),
  play: z.boolean().default(true).description('Play each line aloud as soon as it is ready'),

  voice: z.string().default('')
    .description('Voice id under <engine>/voices; empty = auto (master, else any installed)'),
  backend: z.string().default('auto')
    .description('Adapter under <engine>/models/adapters; auto follows the voice'),
  backendPython: z.string().default('')
    .description('Interpreter for adapters that need their own environment; empty uses python'),
  model: z.string().default('auto')
    .description('auto = fine-tune when present, finetuned = require it, pretrained = stock'),
  weightsVersion: z.string().default('v5turbo')
    .description('GPT-SoVITS weight version: v5turbo (48 kHz) or v2 (32 kHz)'),
  device: z.string().default('cpu').description('cpu or cuda'),
  backendRoot: z.string().default('')
    .description('Model tree override; empty uses <engine>/models/<backend>'),

  volume: z.number().default(0.5)
    .description('Playback gain 0..1; the rendered wav keeps full level'),
  speed: z.number().default(1.0).description('Speed factor, 1.0 = the reference pace'),
  partMin: z.natural().default(12)
    .description('Shortest piece worth its own synthesis pass (characters)'),
  partMax: z.natural().default(26)
    .description('Longest piece before a comma may split it (characters)'),

  persona: z.string().default(DEFAULT_PERSONA)
    .description('System prompt injected globally while this plugin is enabled'),
})

/** Numeric knobs the page may change, with their working ranges. */
export const NUMBER_FIELDS = {
  port: [1, 65535],
  subtitlePort: [0, 65535],
  volume: [0, 1],
  speed: [0.5, 2.0],
  partMin: [4, 60],
  partMax: [8, 120],
}

/** Knobs that must stay whole numbers. */
export const INTEGER_FIELDS = new Set([
  'port', 'subtitlePort', 'partMin', 'partMax',
])

export const MODELS = ['auto', 'finetuned', 'pretrained']
export const WEIGHT_VERSIONS = ['v5turbo', 'v2']
export const DEVICES = ['cpu', 'cuda']

/** True for a plain object (not an array, not null). */
export function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

/** Clamp one numeric setting, falling back when the value is not a number. */
export function clampNumber(value, min, max, fallback) {
  const number = Number(value)
  if (!Number.isFinite(number)) return fallback
  return Math.min(max, Math.max(min, number))
}

/** Expand `~` without a shell; Node has no built-in expand. */
export function expandHome(value) {
  const text = String(value || '').trim()
  if (text === '~') return homedir()
  if (text.startsWith('~/') || text.startsWith('~\\')) return join(homedir(), text.slice(2))
  return text
}

/** The effective settings, with defaults filled and invalid numbers clamped. */
export function effectiveConfig(raw) {
  const base = Config({})
  const values = isRecord(raw) ? raw : {}
  const next = { ...base, ...values }
  for (const [field, [min, max]] of Object.entries(NUMBER_FIELDS)) {
    const fallback = base[field]
    const value = clampNumber(next[field], min, max, fallback)
    next[field] = INTEGER_FIELDS.has(field) ? Math.round(value) : value
  }
  next.engine = String(next.engine || '').trim() || DEFAULT_ENGINE
  next.python = String(next.python || '').trim()
  next.backendRoot = String(next.backendRoot || '').trim()
  next.backend = String(next.backend || '').trim() || 'auto'
  next.backendPython = String(next.backendPython || '').trim()
  next.voice = String(next.voice || '').trim()
  next.model = MODELS.includes(String(next.model)) ? String(next.model) : 'auto'
  next.weightsVersion = WEIGHT_VERSIONS.includes(String(next.weightsVersion))
    ? String(next.weightsVersion)
    : 'v5turbo'
  next.device = DEVICES.includes(String(next.device)) ? String(next.device) : 'cpu'
  next.persona = String(next.persona || '').trim() || DEFAULT_PERSONA
  next.play = next.play !== false
  next.autoStart = next.autoStart !== false
  if (next.partMin > next.partMax) next.partMin = next.partMax
  return next
}

/**
 * Coerce a page patch into complete next settings.
 * Untouched fields are copied from `base`; empty required strings are ignored
 * rather than silently wiping a working engine path.
 */
export function sanitizeSettings(base, patch) {
  const source = isRecord(base) ? base : {}
  const next = { ...source }
  for (const [field, [min, max]] of Object.entries(NUMBER_FIELDS)) {
    if (!Object.hasOwn(patch, field)) continue
    const value = clampNumber(patch[field], min, max, source[field])
    next[field] = INTEGER_FIELDS.has(field) ? Math.round(value) : value
  }
  for (const field of ['engine']) {
    if (Object.hasOwn(patch, field) && typeof patch[field] === 'string') {
      const trimmed = patch[field].trim()
      if (trimmed) next[field] = trimmed
    }
  }
  // An empty voice is a real choice: auto-detect (master first, then any voice).
  if (Object.hasOwn(patch, 'voice') && typeof patch.voice === 'string') {
    next.voice = patch.voice.trim()
  }
  for (const field of ['python', 'backendRoot', 'backendPython']) {
    if (Object.hasOwn(patch, field) && typeof patch[field] === 'string') {
      next[field] = patch[field].trim()
    }
  }
  if (Object.hasOwn(patch, 'backend') && typeof patch.backend === 'string' && patch.backend.trim()) {
    next.backend = patch.backend.trim()
  }
  if (Object.hasOwn(patch, 'model') && MODELS.includes(String(patch.model))) {
    next.model = String(patch.model)
  }
  if (Object.hasOwn(patch, 'weightsVersion') && WEIGHT_VERSIONS.includes(String(patch.weightsVersion))) {
    next.weightsVersion = String(patch.weightsVersion)
  }
  if (Object.hasOwn(patch, 'device') && DEVICES.includes(String(patch.device))) {
    next.device = String(patch.device)
  }
  if (typeof patch.play === 'boolean') next.play = patch.play
  if (typeof patch.autoStart === 'boolean') next.autoStart = patch.autoStart
  if (Object.hasOwn(patch, 'persona') && typeof patch.persona === 'string' && patch.persona.trim()) {
    next.persona = patch.persona
  }
  if (next.partMin > next.partMax) next.partMin = next.partMax
  return next
}

/** The subset of settings the engine owns, in the engine's spelling. */
export function toEngineConfig(settings) {
  return {
    voice: settings.voice || '',
    backend: settings.backend || 'auto',
    backend_python: settings.backendPython || '',
    model: settings.model,
    version: settings.weightsVersion || 'v5turbo',
    device: settings.device,
    port: settings.port,
    subtitle_port: settings.subtitlePort,
    play: settings.play,
    volume: settings.volume,
    speed: settings.speed,
    part_min: settings.partMin,
    part_max: settings.partMax,
    backend_root: settings.backendRoot || '',
  }
}

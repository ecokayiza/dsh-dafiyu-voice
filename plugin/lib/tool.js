/**
 * The one global tool this plugin adds: `speak`.
 *
 * The tool returns as soon as the line is queued; synthesis and playback run
 * in the background so a slow model load never blocks the agent's work. Lines
 * are spoken in the order they were requested.
 */
import { existsSync } from 'node:fs'
import { isAbsolute, resolve } from 'node:path'

import { defineTool } from '@deepseek-ai/dsh-tools'

import { expandHome } from './config.js'
import { enginePaths, hasEngineSource } from './fs.js'
import { speakLine } from './engine.js'

/** Return a clear error before queueing when the local engine cannot work. */
function assertSpeakReady(settings) {
  const root = enginePaths(settings.engine).root
  if (!hasEngineSource(settings.engine)) {
    throw new Error(
      `Voice engine not found at ${root}. Set the engine folder in the Voice settings page.`,
    )
  }
  const explicit = expandHome(settings.python || '')
  if (explicit && /[\\/]/.test(explicit)) {
    const interpreter = isAbsolute(explicit) ? explicit : resolve(root, explicit)
    if (!existsSync(interpreter)) {
      throw new Error(
        `Python interpreter not found at ${interpreter}. Update it in the Voice settings page.`,
      )
    }
  }
}

/**
 * @param getSettings - current settings; the page may have saved new ones
 * @param tracked - engine children owned by this plugin
 * @param hooks - optional background result callbacks for the host page
 */
export function createSpeakTool(getSettings, tracked, hooks = {}) {
  let queue = Promise.resolve()

  return defineTool({
    name: 'speak',
    description: 'Say one line out loud with my own voice on the local speakers. '
      + 'The line is played as it is written, so write it the way it should be heard. '
      + 'The call returns as soon as the line is queued; synthesis and playback continue in the background. '
      + 'Reach for it for short reports and one-line answers; write long explanations, '
      + 'code and anything the user will copy instead of speaking it.',
    parameters: {
      text: {
        type: 'string',
        required: true,
        description: 'The line to speak, as it should be read aloud: one or two sentences, '
          + 'no markdown, emoji, paths or URLs.',
      },
      lang: {
        type: 'string',
        enum: ['zh', 'ja', 'en', 'auto'],
        description: 'Language of the line; defaults to zh. "auto" lets the engine '
          + 'detect it per fragment, which is the right choice for mixed lines.',
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          ok: { type: 'boolean', required: true },
          queued: { type: 'boolean', required: true },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: value.queued
          ? 'Queued; synthesis continues in the background. If nothing is heard, check the Voice page.'
          : 'The line was not queued.',
      }],
    },
    execute: async (args) => {
      const text = String(args.text ?? '').trim()
      if (!text) throw new Error('nothing to say: `text` is empty')
      const settings = getSettings()
      assertSpeakReady(settings)
      const lang = args.lang || 'zh'
      // Chain onto the previous line so requests keep their order and the
      // engine never sees overlapping speak jobs from this session.
      queue = queue
        .then(() => speakLine(settings, tracked, text, lang))
        .then((reply) => {
          hooks.onSuccess?.(reply)
          return reply
        })
        .catch((error) => {
          hooks.onError?.(error)
          console.warn('[dafiyu-voice] speak failed:', error instanceof Error ? error.message : String(error))
        })
      return { ok: true, queued: true }
    },
    presentCall: () => ({
      card: 'generic',
      title: 'Speak',
      kind: 'other',
    }),
  })
}

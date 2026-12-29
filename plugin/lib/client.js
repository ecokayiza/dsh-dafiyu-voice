window.__ModuleLoader__.load({
  id: 'dsh-dafiyu-voice',
  factory: (require) => {
    const module = { exports: {} }
    const exports = module.exports

    const React = require('react')

    /** Sidebar entry id; also the `main` slot key, so the button opens this page. */
    const PANEL_ID = 'dafiyu-voice'
    /** RPC endpoint registered by the host half (`/api/dafiyu-voice/voice`). */
    const RPC_ENDPOINT = 'dafiyu-voice/voice'

    /** One RPC call through DSH's shared /api carrier. */
    async function call(connection, method, payload, signal) {
      const result = await connection.rpc.call('/api', RPC_ENDPOINT, { method, payload }, signal)
      if (!result || result.ok !== true) {
        throw new Error(result?.error?.message || '语音请求失败')
      }
      return result.value
    }

    const labelStyle = {
      display: 'block',
      fontSize: 12,
      fontWeight: 500,
      color: 'var(--dsw-alias-label-secondary)',
      marginBottom: 6,
    }

    const hintStyle = {
      margin: '4px 0 0',
      fontSize: 12,
      lineHeight: '18px',
      color: 'var(--dsw-alias-label-secondary)',
    }

    const codeStyle = {
      display: 'block',
      boxSizing: 'border-box',
      margin: 0,
      padding: '8px 10px',
      border: '1px solid var(--dsw-alias-border-l2)',
      borderRadius: 8,
      background: 'var(--dsw-alias-bg-layer-2)',
      color: 'var(--dsw-alias-label-primary)',
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      fontSize: 12,
      lineHeight: '18px',
      overflowWrap: 'anywhere',
    }

    function fieldStyle() {
      return { display: 'flex', flexDirection: 'column', gap: 0, minWidth: 0 }
    }

    function inputStyle() {
      return {
        boxSizing: 'border-box',
        width: '100%',
        height: 32,
        padding: '0 10px',
        borderRadius: 8,
        border: '1px solid var(--dsw-alias-border-l2)',
        background: 'var(--dsw-alias-bg-layer-1)',
        color: 'var(--dsw-alias-label-primary)',
        fontSize: 13,
        fontFamily: 'inherit',
      }
    }

    function textareaStyle() {
      return {
        ...inputStyle(),
        height: 'auto',
        minHeight: 120,
        padding: '8px 10px',
        lineHeight: '20px',
        resize: 'vertical',
      }
    }

    const pageStyle = {
      boxSizing: 'border-box',
      height: '100%',
      minHeight: 0,
      overflowY: 'auto',
      overflowX: 'hidden',
      padding: '20px clamp(16px, 4vw, 36px) 20px',
      color: 'var(--dsw-alias-label-primary)',
      background: 'var(--dsw-alias-bg-base)',
    }

    const columnStyle = {
      display: 'flex',
      flexDirection: 'column',
      gap: 14,
      boxSizing: 'border-box',
      width: '100%',
      maxWidth: 920,
      minHeight: '100%',
      margin: '0 auto',
    }

    const barStyle = {
      position: 'sticky',
      bottom: 0,
      marginTop: 'auto',
      display: 'flex',
      alignItems: 'center',
      flexWrap: 'wrap',
      gap: 10,
      boxSizing: 'border-box',
      padding: '10px 12px',
      border: '1px solid var(--dsw-alias-border-l2)',
      borderRadius: 10,
      background: 'var(--dsw-alias-bg-layer-1)',
    }

    function Shell(props) {
      return React.createElement(
        'div',
        { style: pageStyle },
        React.createElement('div', { style: columnStyle }, props.children),
      )
    }

    function cardGridStyle() {
      return {
        boxSizing: 'border-box',
        display: 'flex',
        flexDirection: 'column',
        gap: 10,
        padding: 16,
        border: '1px solid var(--dsw-alias-border-l2)',
        borderRadius: 10,
        background: 'var(--dsw-alias-bg-layer-1)',
      }
    }

    function buttonStyle(primary) {
      return {
        height: 32,
        padding: '0 16px',
        borderRadius: 8,
        border: primary ? '1px solid transparent' : '1px solid var(--dsw-alias-border-l2)',
        background: primary ? 'var(--dsw-alias-brand-primary)' : 'var(--dsw-alias-bg-layer-2)',
        color: primary ? 'var(--dsw-alias-label-on-color)' : 'var(--dsw-alias-label-primary)',
        fontSize: 13,
        fontWeight: 500,
        fontFamily: 'inherit',
        cursor: 'pointer',
      }
    }

    function Field(props) {
      // A checkbox already owns its own label, so wrapping it in a second
      // <label> would nest labels and confuse assistive technology. Hints stay
      // outside the label so they do not become part of the accessible name.
      const control = React.createElement(
        props.group ? 'div' : 'label',
        { style: fieldStyle() },
        React.createElement('span', { style: labelStyle }, props.label),
        props.children,
      )
      return React.createElement(
        'div',
        { style: fieldStyle() },
        control,
        props.hint ? React.createElement('p', { style: hintStyle }, props.hint) : null,
      )
    }

    const fieldColumns = 'repeat(auto-fit, minmax(min(100%, 280px), 1fr))'

    function Section(props) {
      return React.createElement(
        'section',
        {
          style: {
            boxSizing: 'border-box',
            display: 'flex',
            flexDirection: 'column',
            gap: 12,
            padding: '14px 16px 16px',
            border: '1px solid var(--dsw-alias-border-l2)',
            borderRadius: 10,
            background: 'var(--dsw-alias-bg-layer-1)',
          },
        },
        React.createElement(
          'div',
          { style: { display: 'flex', flexDirection: 'column', gap: 2 } },
          React.createElement('h2', {
            style: { margin: 0, fontSize: 13, fontWeight: 600, color: 'var(--dsw-alias-label-primary)' },
          }, props.title),
          props.description
            ? React.createElement('p', { style: { ...hintStyle, margin: 0 } }, props.description)
            : null,
        ),
        React.createElement(
          'div',
          { style: { display: 'grid', gridTemplateColumns: fieldColumns, gap: 14 } },
          props.children,
        ),
      )
    }

    function StatusPill(props) {
      const tone = props.tone || 'stopped'
      const ready = tone === 'ready'
      const warning = tone === 'warning'
      const color = ready
        ? 'var(--dsw-alias-state-success-primary)'
        : warning
          ? 'var(--dsw-alias-state-warn-primary)'
          : 'var(--dsw-alias-label-secondary)'
      return React.createElement(
        'span',
        {
          style: {
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            padding: '2px 10px',
            borderRadius: 999,
            fontSize: 12,
            fontWeight: 500,
            background: ready
              ? 'color-mix(in srgb, var(--dsw-alias-state-success-primary) 14%, transparent)'
              : warning
                ? 'color-mix(in srgb, var(--dsw-alias-state-warn-primary) 14%, transparent)'
                : 'var(--dsw-alias-bg-layer-2)',
            color,
          },
        },
        React.createElement('span', {
          style: {
            width: 6,
            height: 6,
            borderRadius: 999,
            background: ready
              ? 'var(--dsw-alias-state-success-primary)'
              : warning
                ? 'var(--dsw-alias-state-warn-primary)'
                : 'var(--dsw-alias-state-idle-primary)',
          },
        }),
        ready ? '已就绪' : warning ? '需检查' : tone === 'connected' ? '待加载' : '未运行',
      )
    }

    /**
     * Global knobs only. Model-specific sampling knobs are declared by each
     * adapter's OPTIONS and rendered dynamically in the 模型 section.
     */
    const NUMBERS = [
      { key: 'port', label: '引擎端口', min: 1, max: 65535, step: 1, hint: '引擎 TCP 端口。改完保存，下一句会启动新端口的引擎。' },
      { key: 'subtitlePort', label: '字幕端口', min: 0, max: 65535, step: 1, hint: '鲸鱼挂件读的本地字幕流；0 关闭。' },
      { key: 'volume', label: '音量', range: [0, 1, 0.05], hint: '播放增益 0 到 1，写出的 wav 保持满电平。' },
      { key: 'speed', label: '语速', min: 0.5, max: 2, step: 0.05, hint: '1.0 是参考音色的语速，调大更急促。' },
      { key: 'partMin', label: '最短分段', min: 4, max: 60, step: 1, hint: '短于这么多字的片段会和上一句合并。' },
      { key: 'partMax', label: '最长分段', min: 8, max: 120, step: 1, hint: '英文按三倍字符数分段，最多 120 个字符。' },
    ]

    const STRINGS = ['engine', 'python', 'voice', 'backend', 'backendPython', 'model', 'weightsVersion', 'device', 'backendRoot', 'persona']

    /** The voice settings page opened from the sidebar. */
    function VoicePage() {
      const [state, setState] = React.useState({ phase: 'loading' })
      const [form, setForm] = React.useState(null)
      const [message, setMessage] = React.useState({ text: '', tone: 'info' })
      const [busy, setBusy] = React.useState('')
      const [dirty, setDirty] = React.useState(false)
      const [testText, setTestText] = React.useState('你好，我是大肥鱼，今天也在这里陪你。')
      const [testLang, setTestLang] = React.useState('auto')
      const [testSubtitle, setTestSubtitle] = React.useState('')
      const [testResult, setTestResult] = React.useState(null)
      const [testing, setTesting] = React.useState(false)

      const connection = React.useContext(ConnectionContext)

      const toForm = (settings, status) => {
        const next = {}
        for (const spec of NUMBERS) next[spec.key] = settings[spec.key]
        for (const field of STRINGS) next[field] = settings[field] || ''
        next.play = settings.play !== false
        next.autoStart = settings.autoStart !== false
        next.modelBackend = status?.engine?.model_options?.backend
        next.modelOptions = { ...(status?.engine?.model_options?.values || {}) }
        return next
      }

      const load = React.useCallback((signal) => {
        if (!signal) setBusy('reload')
        return call(connection, 'settings.get', {}, signal).then((value) => {
          if (signal?.aborted) return
          setTestResult(null)
          setState({ phase: 'ready', value })
          setForm(toForm(value.settings, value))
          setDirty(false)
        }).catch((error) => {
          if (signal?.aborted) return
          setState({ phase: 'error', error: error.message })
        }).finally(() => { if (!signal) setBusy('') })
      }, [connection])

      // Refresh engine/model status without replacing the editable form, so a
      // slow start or test cannot discard edits made while it was pending.
      const refreshStatus = React.useCallback(() => {
        return call(connection, 'settings.get', {}).then((value) => {
          setState((current) => (current.phase === 'ready' ? { phase: 'ready', value } : current))
          // On a first start the adapter schema only arrives now. Fill the
          // empty model-options form from that schema, without replacing edits
          // the user made to any other field while the engine was starting.
          const resolved = value.engine?.model_options?.values
          if (resolved) {
            setForm((current) => (current && current.modelBackend !== value.engine.model_options.backend
              ? { ...current, modelBackend: value.engine.model_options.backend, modelOptions: { ...resolved } }
              : current))
          }
        }).catch(() => {
          /* keep the last good status */
        })
      }, [connection])

      React.useEffect(() => {
        const controller = new AbortController()
        load(controller.signal)
        return () => controller.abort()
      }, [load])

      const update = (key) => (event) => {
        const target = event.target
        const value = target.type === 'checkbox' ? target.checked : target.value
        setForm((current) => ({ ...current, [key]: value }))
        setDirty(true)
        setMessage({ text: '', tone: 'info' })
      }

      const updateModel = (key) => (event) => {
        const target = event.target
        const value = target.type === 'checkbox' ? target.checked : target.value
        setForm((current) => ({
          ...current,
          modelOptions: { ...(current.modelOptions || {}), [key]: value },
        }))
        setDirty(true)
        setMessage({ text: '', tone: 'info' })
      }

      const save = () => {
        if (!form || busy || testing || !state.value.editable) return
        const invalid = NUMBERS.find((spec) => {
          const raw = form[spec.key]
          if (raw === '' || raw === null || typeof raw === 'undefined') return true
          const numeric = Number(raw)
          if (!Number.isFinite(numeric) || (spec.step === 1 && !Number.isInteger(numeric))) return true
          const min = spec.range ? spec.range[0] : spec.min
          const max = spec.range ? spec.range[1] : spec.max
          return numeric < min || numeric > max
        })
        if (invalid) {
          const min = invalid.range ? invalid.range[0] : invalid.min
          const max = invalid.range ? invalid.range[1] : invalid.max
          setMessage({
            text: `${invalid.label}需要是 ${min} 到 ${max} 之间的${invalid.step === 1 ? '整数' : '数字'}。`,
            tone: 'error',
          })
          return
        }
        if (Number(form.port) === Number(form.subtitlePort)) {
          setMessage({ text: '引擎端口和字幕端口不能相同。', tone: 'error' })
          return
        }
        if (Number(form.partMin) > Number(form.partMax)) {
          setMessage({ text: '最短分段不能大于最长分段。', tone: 'error' })
          return
        }
        const patch = {}
        for (const spec of NUMBERS) patch[spec.key] = Number(form[spec.key])
        for (const field of STRINGS) patch[field] = String(form[field] || '').trim()
        patch.play = Boolean(form.play)
        patch.autoStart = Boolean(form.autoStart)
        if (!schemaMismatch && modelSchema.length) {
          const options = {}
          const saved = value.engine.model_options.values
          for (const spec of modelSchema) {
            const raw = form.modelOptions[spec.key] ?? spec.default
            if (spec.type === 'int' || spec.type === 'float') {
              const n = Number(raw)
              if (raw === '' || !Number.isFinite(n) || (spec.type === 'int' && !Number.isInteger(n))
                || n < spec.min || n > spec.max) {
                const range = [spec.min, spec.max].filter((x) => x != null).join(' 到 ')
                setMessage({ text: `请检查「${spec.label}」${range ? `，范围为 ${range}` : ''}。`, tone: 'error' })
                return
              }
              options[spec.key] = n
            } else {
              options[spec.key] = raw
            }
          }
          if (Object.keys(options).some((key) => options[key] !== saved[key])) {
            patch.modelBackend = modelBackend
            patch.modelOptions = options
          }
        }
        setBusy('save')
        setMessage({ text: '', tone: 'info' })
        call(connection, 'settings.save', patch).then((next) => {
          setState({ phase: 'ready', value: next })
          setForm(toForm(next.settings, next))
          setTestResult(null)
          setDirty(false)
          const sourceMissing = next.engine_source === false && !next.engine
          setMessage({
            text: sourceMissing
              ? '设置已保存，但没有找到引擎源码，请检查引擎目录。'
              : '设置已保存，下一句就按新参数合成。',
            tone: sourceMissing ? 'warning' : 'success',
          })
        }).catch((error) => {
          setMessage({ text: error.message, tone: 'error' })
        }).finally(() => setBusy(''))
      }

      const warm = () => {
        if (busy || testing || dirty) return
        setBusy('start')
        setMessage({ text: '正在启动语音引擎，首次加载模型要等一会儿…', tone: 'info' })
        call(connection, 'daemon.warm', {}).then((value) => {
          setMessage({
            text: value.listening ? '语音引擎已就绪，现在可以说一句话试试。' : '语音引擎没有按时启动，看看日志。',
            tone: value.listening ? 'success' : 'warning',
          })
        }).catch((error) => {
          setMessage({ text: error.message, tone: 'error' })
        }).finally(async () => {
          await refreshStatus()
          setBusy('')
        })
      }

      const test = () => {
        const text = testText.trim()
        if (!text || testing || busy || dirty) return
        setTesting(true)
        setTestResult(null)
        setMessage({ text: '', tone: 'info' })
        call(connection, 'voice.test', { text, lang: testLang, subtitle: testSubtitle.trim() }).then((value) => {
          setTestResult(value)
          setMessage({ text: value.play ? '合成完成。' : '已生成 WAV，播放已关闭。', tone: 'success' })
        }).catch((error) => {
          setMessage({ text: error.message, tone: 'error' })
        }).finally(async () => {
          await refreshStatus()
          setTesting(false)
        })
      }

      const reload = () => {
        if (busy || testing) return
        if (dirty && typeof window !== 'undefined'
          && !window.confirm('有未保存的更改，确定放弃并重新读取吗？')) return
        setMessage({ text: '', tone: 'info' })
        load()
      }

      if (state.phase === 'loading') {
        return React.createElement(
          Shell,
          null,
          React.createElement('p', {
            style: { margin: 0, padding: '8px 2px', fontSize: 13, color: 'var(--dsw-alias-label-secondary)' },
          }, '正在读取语音设置…'),
        )
      }

      if (state.phase === 'error') {
        return React.createElement(
          Shell,
          null,
          React.createElement('section', { style: cardGridStyle() },
            React.createElement('div', {
              style: { fontSize: 13, fontWeight: 600, color: 'var(--dsw-alias-state-error-primary)' },
            }, '语音设置读取失败'),
            React.createElement('div', {
              style: { fontSize: 13, lineHeight: '20px', color: 'var(--dsw-alias-label-secondary)', overflowWrap: 'anywhere' },
            }, state.error),
            React.createElement('div', null,
              React.createElement('button', { type: 'button', style: buttonStyle(false), onClick: () => load() }, '重试'),
            ),
          ),
        )
      }

      const value = state.value
      const readOnly = !value.editable || busy === 'save' || busy === 'reload'
      const listedVoices = Array.isArray(value.voices) ? value.voices : []
      const masterVoice = listedVoices.find((item) => item.master)
      const selectedVoice = form.voice
        ? listedVoices.find((item) => item.id === form.voice)
        : masterVoice || listedVoices[0]
      const voiceIsAuto = !form.voice
      const voiceReady = selectedVoice
        ? (typeof selectedVoice.ready === 'boolean'
          ? selectedVoice.ready
          : Object.values(selectedVoice.samples || {}).some((sample) => sample?.exists))
        : false
      const missing = value.engine?.backend?.missing || []
      const engineError = value.sync_error || value.connection_error || value.engine?.voice_error
        || (value.settings.play && value.engine?.playback_error)
      const problem = engineError || value.last_error
        || missing.length || (value.listening && !value.engine?.voice?.ready)
      const statusTone = problem ? 'warning'
        : !value.listening ? 'stopped' : value.engine.backend?.loaded ? 'ready' : 'connected'
      const messageColor = message.tone === 'error'
        ? 'var(--dsw-alias-state-error-primary)'
        : message.tone === 'warning'
          ? 'var(--dsw-alias-state-warn-primary)'
          : message.tone === 'success'
            ? 'var(--dsw-alias-state-success-primary)'
            : 'var(--dsw-alias-label-secondary)'

      const numberField = (spec) => {
        const raw = form[spec.key]
        const numeric = Number(raw)
        const label = spec.range
          ? `${spec.label} ${(Number.isFinite(numeric) ? numeric : 0).toFixed(2)}`
          : spec.label
        const control = spec.range
          ? React.createElement('input', {
            type: 'range', min: spec.range[0], max: spec.range[1], step: spec.range[2],
            value: raw, disabled: readOnly, onChange: update(spec.key),
            style: { width: '100%', accentColor: 'var(--dsw-alias-brand-primary)' },
          })
          : React.createElement('input', {
            type: 'number', min: spec.min, max: spec.max, step: spec.step,
            value: raw, disabled: readOnly, onChange: update(spec.key), style: inputStyle(),
          })
        return React.createElement(Field, { key: spec.key, label, hint: spec.hint }, control)
      }

      const textField = (key, label, hint, placeholder) => React.createElement(
        Field,
        { key, label, hint },
        React.createElement('input', {
          type: 'text', value: form[key], disabled: readOnly, onChange: update(key), style: inputStyle(),
          spellCheck: false, placeholder: placeholder || '',
        }),
      )

      const checkField = (key, label, hint, text) => React.createElement(
        Field,
        { key, label, hint, group: true },
        React.createElement(
          'label',
          { style: { display: 'flex', alignItems: 'center', gap: 8, height: 32, fontSize: 13 } },
          React.createElement('input', { type: 'checkbox', checked: Boolean(form[key]), disabled: readOnly, onChange: update(key) }),
          text,
        ),
      )

      const selectField = (key, label, hint, options) => React.createElement(
        Field,
        { key, label, hint },
        React.createElement(
          'select',
          { value: form[key], disabled: readOnly, onChange: update(key), style: inputStyle() },
          options.map((option) => React.createElement('option', { key: option.value, value: option.value }, option.label)),
        ),
      )

      const modelField = (spec) => {
        const values = form.modelOptions || {}
        const value = values[spec.key] ?? spec.default
        if (spec.type === 'bool') {
          return React.createElement(
            Field,
            { key: spec.key, label: spec.label, hint: spec.help, group: true },
            React.createElement(
              'label',
              { style: { display: 'flex', alignItems: 'center', gap: 8, height: 32, fontSize: 13 } },
              React.createElement('input', {
                type: 'checkbox', checked: Boolean(value), disabled: readOnly, onChange: updateModel(spec.key),
              }),
              value ? '开启' : '关闭',
            ),
          )
        }
        if (spec.type === 'choice') {
          const choices = Array.isArray(spec.choices) ? spec.choices : []
          return React.createElement(
            Field,
            { key: spec.key, label: spec.label, hint: spec.help },
            React.createElement(
              'select',
              { value, disabled: readOnly, onChange: updateModel(spec.key), style: inputStyle() },
              choices.map((choice) => React.createElement(
                'option', { key: String(choice), value: choice }, String(choice),
              )),
            ),
          )
        }
        const numeric = spec.type === 'int' || spec.type === 'float'
        return React.createElement(
          Field,
          { key: spec.key, label: spec.label, hint: spec.help },
          React.createElement('input', {
            type: numeric ? 'number' : 'text',
            min: numeric ? spec.min : undefined,
            max: numeric ? spec.max : undefined,
            step: numeric ? spec.step : undefined,
            value,
            disabled: readOnly, onChange: updateModel(spec.key),
            style: inputStyle(),
          }),
        )
      }

      const wide = (child) => React.createElement('div', { style: { gridColumn: '1 / -1' } }, child)
      const pick = (...keys) => React.createElement(
        'div',
        {
          style: {
            display: 'grid',
            gridColumn: '1 / -1',
            gridTemplateColumns: fieldColumns,
            gap: 14,
          },
        },
        keys.map((key) => numberField(NUMBERS.find((spec) => spec.key === key))),
      )

      const voiceOptions = [{ value: '', label: 'auto：优先 master，其次任意已安装音色' }]
        .concat((Array.isArray(value.voices) ? value.voices : [])
          .map((item) => ({
            value: item.id,
            label: `${item.name || item.id} (${item.id})${item.master ? '（master）' : ''}`,
          })))
      if (!voiceOptions.some((option) => option.value === form.voice)) {
        voiceOptions.push({ value: form.voice, label: form.voice })
      }

      const adapterOptions = (Array.isArray(value.engine?.adapters) ? value.engine.adapters : [])
        .filter((item) => !item.error)
        .map((item) => ({ value: item.name, label: `${item.title || item.name} (${item.name})` }))
      const backendOptions = [{ value: 'auto', label: 'auto：跟随音色清单' }, ...adapterOptions]
      if (!backendOptions.some((option) => option.value === form.backend)) {
        backendOptions.push({ value: form.backend || 'auto', label: form.backend || 'auto' })
      }
      const versionOptions = [
        { value: 'auto', label: 'auto：有微调就用微调' },
        { value: 'finetuned', label: 'finetuned：必须用微调' },
        { value: 'pretrained', label: 'pretrained：官方底模' },
      ]
      const weightVersionOptions = [
        { value: 'v5turbo', label: 'v5 Turbo：48 kHz，默认 4 步' },
        { value: 'v2', label: 'v2：32 kHz，原权重' },
      ]
      const modelSchema = Array.isArray(value.engine?.model_options?.schema)
        ? value.engine.model_options.schema
        : []
      const modelBackend = value.engine?.model_options?.backend || value.engine?.backend?.name || 'gpt-sovits'
      const requestedBackend = form.backend === 'auto' ? selectedVoice?.backend : form.backend
      const schemaMismatch = form.engine.trim() !== value.settings.engine
        || (requestedBackend && requestedBackend !== modelBackend)
      const resetOptions = () => {
        const modelOptions = Object.fromEntries(modelSchema.map((spec) => [spec.key, spec.default]))
        setForm((current) => ({ ...current, modelOptions }))
        setDirty(true)
        setMessage({ text: '已填写模型默认值，保存后生效。', tone: 'info' })
      }
      const deviceOptions = [
        { value: 'cpu', label: 'cpu' },
        { value: 'cuda', label: 'cuda' },
      ]

      return React.createElement(
        Shell,
        null,
        React.createElement(
          'header',
          { style: { display: 'flex', flexDirection: 'column', gap: 4, padding: '2px 2px 0' } },
          React.createElement('div', { style: { display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' } },
            React.createElement('h1', { style: { margin: 0, fontSize: 18, fontWeight: 600 } }, '语音'),
            React.createElement(StatusPill, { tone: statusTone }),
            React.createElement('span', {
              style: { marginLeft: 'auto', fontSize: 12, color: 'var(--dsw-alias-label-secondary)' },
            }, `本地引擎，端口 ${value.port}`),
          ),
          React.createElement('p', { style: { margin: 0, fontSize: 12, lineHeight: '18px', color: 'var(--dsw-alias-label-secondary)' } },
            '在会话中使用 speak 朗读短句。保存后，下一句使用新设置。'),
          value.editable ? null : React.createElement('p', {
            style: { margin: 0, fontSize: 12, color: 'var(--dsw-alias-state-warn-primary)' },
          }, '这个 Harness 版本不允许从页面写回插件设置，改动请到「插件」页编辑配置。'),
          value.engine_source === false && !value.engine
            ? React.createElement('p', {
              style: { margin: 0, fontSize: 12, lineHeight: '18px', color: 'var(--dsw-alias-state-warn-primary)' },
            }, '没有找到可运行的引擎源码。请把「引擎目录」设置为包含 src/__init__.py 的 engine 文件夹。')
            : null,
        ),
        React.createElement(
          'section',
          { style: cardGridStyle() },
          React.createElement('div', { style: { display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: 12, color: 'var(--dsw-alias-label-secondary)' } },
            React.createElement('span', null, `音色 ${value.engine?.voice?.name || selectedVoice?.name || '未选择'}`),
            React.createElement('span', null, `模型 ${value.engine?.backend?.name || value.settings.backend}`),
            React.createElement('span', null, `设备 ${value.settings.device.toUpperCase()}`),
            React.createElement('span', null, value.settings.play ? '播放已开启' : '仅生成 WAV'),
          ),
          React.createElement('details', { style: { ...hintStyle, overflowWrap: 'anywhere' } },
            React.createElement('summary', { style: { cursor: 'pointer' } }, '引擎与路径'),
            React.createElement('div', null, `版本 ${value.version || '未连接'}`),
            React.createElement('div', null, `目录 ${value.root}`),
            React.createElement('div', null, `Python ${value.python}`),
            React.createElement('div', null, `日志 ${value.log}`),
          ),
          engineError
            ? React.createElement('div', {
              role: 'alert',
              style: { ...hintStyle, color: 'var(--dsw-alias-state-error-primary)', overflowWrap: 'anywhere' },
            }, engineError)
            : null,
          value.listening && value.settings.subtitlePort && value.engine?.subtitle_port === 0
            ? React.createElement('p', { style: hintStyle }, '字幕服务未启动，请检查字幕端口是否被占用。')
            : null,
          value.engine?.voice?.weights_fallback
            ? React.createElement('p', { style: hintStyle },
              `当前 ${form.weightsVersion || '所选'} 权重版本没有可用的微调权重，正在使用官方底模。`)
            : null,
          missing.length
            ? React.createElement('div', {
              style: { fontSize: 12, lineHeight: '18px', color: 'var(--dsw-alias-state-warn-primary)', overflowWrap: 'anywhere' },
            }, `后端还缺：${missing.join('；')}`)
            : null,
          value.voice_errors?.length
            ? React.createElement('div', {
              style: { fontSize: 12, lineHeight: '18px', color: 'var(--dsw-alias-state-warn-primary)', overflowWrap: 'anywhere' },
            }, value.voice_errors.join('；'))
            : null,
          value.last_error
            ? React.createElement('div', {
              role: 'alert',
              style: { fontSize: 12, lineHeight: '18px', color: 'var(--dsw-alias-state-error-primary)', overflowWrap: 'anywhere' },
            }, `后台语音错误：${value.last_error.message}`)
            : null,
        ),
        form === null ? null : React.createElement(
          React.Fragment,
          null,
          React.createElement(
            Section,
            {
              title: '引擎',
              description: '指定本地引擎目录和运行环境。',
            },
            wide(textField('engine', '引擎目录', '项目里的 engine 文件夹：src/ 代码、models/、voices/、config.json、out/。', '.../dsh-dafiyu-voice/engine')),
            wide(textField('python', '解释器', '留空依次查找引擎下的 env-gsv、.venv、env，最后使用系统 Python。')),
            pick('port', 'subtitlePort'),
            checkField('autoStart', '随 Harness 启动', '插件启用时自动拉起引擎。', '自动启动引擎'),
            checkField('play', '播放', '关掉以后只合成、不出声。', '合成后直接播放'),
          ),
          React.createElement(
            Section,
            {
              title: '音色',
              description: '选择参考音色，调整播放音量和语速。',
            },
            selectField('voice', '当前音色', '来自 <engine>/voices，目录即音色，无需注册；auto 优先 master。', voiceOptions),
            pick('volume', 'speed'),
            wide(selectedVoice
              ? React.createElement('p', { style: { ...hintStyle, margin: 0 } },
                `${voiceIsAuto ? 'auto → ' : ''}${selectedVoice.name || selectedVoice.id}`
                + `${selectedVoice.master ? '（master）' : ''}，${selectedVoice.languages.join(' / ')}，`
                + `${Object.keys(selectedVoice.samples || {}).length} 段参考，`
                + `${voiceReady ? '参考音频可读' : '参考音频缺失'}`)
              : listedVoices.length === 0
                ? React.createElement('div', { style: { display: 'flex', flexDirection: 'column', gap: 6 } },
                  React.createElement('p', { style: { ...hintStyle, margin: 0 } },
                    '还没有可用的音色。在引擎目录运行下面的命令导入，然后点「重新读取」：'),
                  React.createElement('code', { style: codeStyle },
                    'python -m src import-voice myvoice --sample zh <参考音频.wav> "<逐字稿>"'),
                  React.createElement('p', { style: { ...hintStyle, margin: 0 } },
                    '有微调权重时加 --weights；更多步骤见项目 README。'))
                : React.createElement('p', { style: { ...hintStyle, margin: 0 } },
                  `找不到当前音色「${form.voice}」，请检查 engine/voices 下的 voice.json。`)),
          ),
          React.createElement(
            Section,
            {
              title: '试听',
              description: value.settings.play ? '使用已保存的设置合成并播放。' : '播放已关闭，只生成 WAV 文件。',
            },
            wide(React.createElement(
              Field,
              { label: '测试文本', hint: '改动设置后请先保存。' },
              React.createElement('textarea', {
                value: testText,
                disabled: testing,
                onChange: (event) => { setTestText(event.target.value); setTestResult(null) },
                style: { ...textareaStyle(), minHeight: 72 },
                rows: 3,
                spellCheck: false,
              }),
            )),
            value.settings.play && value.settings.subtitlePort > 0 && wide(React.createElement(
              Field,
              { label: '字幕（可选）', hint: '留空时跟随原文。字幕不会被朗读。' },
              React.createElement('input', {
                'aria-label': '试听字幕',
                value: testSubtitle,
                placeholder: '日语试听时可填写中文翻译',
                disabled: testing,
                onChange: (event) => { setTestSubtitle(event.target.value); setTestResult(null) },
                style: inputStyle(),
              }),
            )),
            wide(React.createElement('div', { style: { display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' } },
              React.createElement('select', {
                'aria-label': '试听语言', value: testLang, disabled: testing,
                onChange: (event) => { setTestLang(event.target.value); setTestResult(null) },
                style: { ...inputStyle(), width: 'auto' },
              }, Object.entries({ auto: '自动识别', zh: '中文', ja: '日语', en: '英语' }).map(([lang, label]) =>
                React.createElement('option', { key: lang, value: lang }, label))),
              React.createElement('button', {
                type: 'button', style: buttonStyle(true), onClick: test,
                disabled: testing || Boolean(busy) || dirty || !testText.trim(),
              }, testing ? '合成中…' : value.settings.play ? '试听' : '生成 WAV'),
              testResult
                ? React.createElement('span', {
                  role: 'status',
                  style: { fontSize: 12, color: 'var(--dsw-alias-label-secondary)', overflowWrap: 'anywhere' },
                }, `${testResult.dur ?? '?'} 秒`
                  + `${testResult.parts ? `，${testResult.parts} 段` : ''}`
                  + `，${testResult.path || ''}`)
                : null,
            )),
          ),
          React.createElement(
            Section,
            {
              title: '模型',
              description: '选择推理模型和设备。每个模型单独保存参数。',
            },
            selectField('backend', '推理模型', '适配器来自 <engine>/models/adapters；auto 使用音色清单记录的模型。', backendOptions),
            wide(textField('backendPython', '模型专用解释器', 'F5 可使用独立 Python。GPT-SoVITS 推理使用上方的引擎解释器。', '.../python')),
            selectField('weightsVersion', 'GPT-SoVITS 权重版本', 'v5 Turbo 使用 48 kHz 和独立声码器；v2 继续用原来的 32 kHz 权重。两个版本的权重不能混用。', weightVersionOptions),
            selectField('model', '模型版本', 'auto 有微调就用微调；finetuned 强制微调；pretrained 用官方底模。', versionOptions),
            selectField('device', '运行设备', 'CPU 稳；CUDA 快，需要 CUDA 版 torch。', deviceOptions),
            wide(textField('backendRoot', '模型目录', '留空用 <engine>/models/<推理模型>；也可以指向已有的模型树。', '.../models/gpt-sovits')),
            wide(React.createElement('div', {
              style: { height: 1, background: 'var(--dsw-alias-border-l1)', margin: '2px 0' },
            })),
            wide(React.createElement('div', { style: { display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' } },
              React.createElement('strong', { style: { fontSize: 13 } }, `${modelBackend} 参数`),
              React.createElement('span', { style: { ...hintStyle, margin: 0 } },
                `由适配器声明，保存在 <engine>/models/adapters/${modelBackend}.json。`),
            )),
            schemaMismatch
              ? wide(React.createElement('p', { style: { ...hintStyle, margin: 0, color: 'var(--dsw-alias-state-warn-primary)' } },
                '引擎或模型已更改。保存后重新读取参数，原模型的改动不会写入新模型。'))
              : null,
            schemaMismatch ? null : modelSchema.length
              ? modelSchema.map((spec) => modelField(spec))
              : wide(React.createElement('p', { style: { ...hintStyle, margin: 0 } },
                value.engine ? '该模型没有可调参数。' : '启动引擎后可查看模型参数。')),
            !schemaMismatch && modelSchema.length ? wide(React.createElement('button', {
              type: 'button', style: buttonStyle(false), disabled: readOnly, onClick: resetOptions,
            }, '恢复模型默认值')) : null,
          ),
          React.createElement(
            Section,
            {
              title: '断句',
              description: '所有模型共用分段长度。',
            },
            pick('partMin', 'partMax'),
          ),
          React.createElement(
            Section,
            {
              title: '系统提示词',
              description: '保存后对所有会话生效。',
            },
            wide(React.createElement(
              Field,
              { label: '人设', hint: '简要描述说话风格和使用语音的场景。' },
              React.createElement('textarea', {
                value: form.persona,
                disabled: readOnly, onChange: update('persona'),
                style: textareaStyle(),
                rows: 10,
                spellCheck: false,
              }),
            )),
          ),
          React.createElement(
            'div',
            { style: barStyle },
            React.createElement('button', {
              type: 'button', style: buttonStyle(true), onClick: save,
              disabled: !value.editable || Boolean(busy) || testing || (!dirty && !value.sync_error),
            }, busy === 'save' ? '保存中…' : '保存'),
            React.createElement('button', {
              type: 'button', style: buttonStyle(false), onClick: warm,
              disabled: Boolean(busy) || testing || dirty,
            }, busy === 'start' ? '启动中…' : '启动引擎'),
            React.createElement('button', {
              type: 'button', style: buttonStyle(false), disabled: Boolean(busy) || testing,
              onClick: reload,
            }, '重新读取'),
            React.createElement('div', {
              style: { marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', minWidth: 0 },
            },
              dirty
                ? React.createElement('span', {
                  style: { fontSize: 12, color: 'var(--dsw-alias-state-warn-primary)' },
                }, '有未保存的更改')
                : null,
              React.createElement('span', {
                role: message.tone === 'error' ? 'alert' : 'status',
                style: { fontSize: 12, color: messageColor, overflowWrap: 'anywhere' },
              }, message.text),
            ),
          ),
        ),
      )
    }

    /** Left-rail icon for the voice page. */
    function SidebarIcon(props) {
      const size = props.size || 16
      return React.createElement(
        'svg',
        {
          width: size,
          height: size,
          viewBox: '0 0 16 16',
          fill: 'none',
          stroke: 'currentColor',
          strokeWidth: 1.4,
          strokeLinecap: 'round',
          strokeLinejoin: 'round',
          'aria-hidden': true,
        },
        React.createElement('path', { d: 'M3 6.2h2.2L8.6 3.4v9.2L5.2 9.8H3z' }),
        React.createElement('path', { d: 'M10.8 5.9a2.9 2.9 0 0 1 0 4.2' }),
        React.createElement('path', { d: 'M12.6 4.2a5.3 5.3 0 0 1 0 7.6' }),
      )
    }

    const ConnectionContext = React.createContext(null)

    exports.name = 'dafiyu-voice-settings'
    exports.inject = ['slots', 'connection']

    exports.apply = (ctx) => {
      const connection = ctx.connection

      function VoicePanel() {
        return React.createElement(
          ConnectionContext.Provider,
          { value: connection },
          React.createElement(VoicePage, null),
        )
      }

      const mount = (slot, register) => () => {
        const stop = ctx.slots.inject(slot, register)
        return () => {
          if (typeof stop === 'function') stop()
        }
      }

      ctx.effect(mount('sidebar.panellist', () => ctx.slots.register({
        name: 'sidebar.panellist',
        id: PANEL_ID,
        order: 15,
        label: '语音',
      }, SidebarIcon)), 'dafiyu-voice.sidebar()')

      ctx.effect(mount('main', () => ctx.slots.register({
        name: 'main',
        key: PANEL_ID,
      }, VoicePanel)), 'dafiyu-voice.page()')
    }

    return module.exports
  },
})

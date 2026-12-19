// Exercise the actual sidebar handlers without installing DSH or rendering a DOM.
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import { setImmediate } from 'node:timers/promises'

export async function checkClient(check, report) {
  const calls = []
  const connection = {
    rpc: {
      async call(_base, _path, request) {
        calls.push(request)
        return { ok: true, value: report }
      },
    },
  }
  const slots = []
  let cursor = 0
  let mounted = false
  const react = {
    createContext: () => ({ Provider: 'provider' }),
    useContext: () => connection,
    useCallback: (callback) => callback,
    useEffect: (callback) => {
      if (!mounted) callback()
      mounted = true
    },
    useState(initial) {
      const index = cursor++
      if (index >= slots.length) slots.push(initial)
      return [slots[index], (value) => {
        slots[index] = typeof value === 'function' ? value(slots[index]) : value
      }]
    },
    createElement(type, props, ...items) {
      const children = items.flat(Infinity).filter((item) => item != null)
      if (typeof type === 'function') return type({ ...props, children })
      return { type, props, children }
    },
  }

  let panel
  const window = { __ModuleLoader__: {
    load({ factory }) {
      factory(() => react).apply({
        connection,
        effect: (mount) => mount(),
        slots: {
          inject: (_slot, register) => register(),
          register: ({ name }, view) => { if (name === 'main') panel = view },
        },
      })
    },
  } }
  runInNewContext(readFileSync(new URL('../lib/client.js', import.meta.url), 'utf8'), { window, AbortController })
  function render() {
    cursor = 0
    const nodes = []
    function visit(node) {
      nodes.push(node)
      node.children?.forEach(visit)
    }
    visit(panel())
    return nodes
  }
  const button = (label) => render().find((node) => node.type === 'button' && node.children.includes(label))
  const input = (key) => render().find((node) => node.type === 'input' && node.props.onChange
    && node.props.value === key)
  const change = (before, value) => input(before).props.onChange({ target: { value } })
  const save = () => button('保存').props.onClick()
  report.engine = {
    backend: { name: 'gpt-sovits', loaded: true },
    voice: { ready: true },
    model_options: {
      backend: 'gpt-sovits',
      schema: [{ key: 'steps', label: '采样步数', type: 'int', min: 4, max: 64, default: 16 }],
      values: { steps: 24 },
    },
  }
  report.listening = true
  render()
  await setImmediate()
  check('editable page shows correct status', render().includes('已就绪') && !input(report.port).props.disabled)
  change(report.port, '2.5')
  save()
  check('page rejects fractional ports', calls.length === 1 && render().some((node) => node.props?.role === 'alert'))
  change('2.5', String(report.port))
  change(report.settings.speed, '1.5')
  save()
  check('protects form while saving', input('1.5').props.disabled)
  await setImmediate()
  check('speed-only edit leaves model options alone', calls.at(-1).payload.speed === 1.5 && !calls.at(-1).payload.modelOptions)
  change(24, '80')
  save()
  check('invalid sampling value rejected', calls.length === 2)
  button('恢复模型默认值').props.onClick()
  save()
  await setImmediate()
  check('reset submits numeric adapter defaults', calls.at(-1).payload.modelOptions?.steps === 16)
  change(report.settings.engine, 'another engine')
  save()
  await setImmediate()
  check('changing engine never copies model options', !calls.at(-1).payload.modelOptions)
  report.editable = false
  report.engine.voice.ready = false
  button('重新读取').props.onClick()
  await setImmediate()
  check('read-only page disables edits but keeps preview', input(report.port).props.disabled
    && button('保存').props.disabled && !button('试听').props.disabled && render().includes('需检查'))
}

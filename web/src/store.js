import { reactive } from 'vue'
import { api } from './api'

export const state = reactive({
  ready: false,
  authed: false,
  version: '',
  live: false,
  now: Date.now() / 1000,
  providers: [],
  channelKinds: [],
  sites: [],
  watches: [],
  channels: [],
  events: [],
  outbox: [],
  toasts: [],
  lit: {}, // "siteId:productKey" -> true while a port light is coming on
  fresh: new Set(), // ids of stock events that arrived while the page was open
  asking: null, // { title, message, action, resolve } for the confirm dialog
})

/** In-page confirmation for destructive actions. Resolves true when confirmed. */
export function ask(title, message, action = '删除') {
  return new Promise((resolve) => (state.asking = { title, message, action, resolve }))
}

setInterval(() => (state.now = Date.now() / 1000), 1000)

export async function loadMeta() {
  ;[state.providers, state.channelKinds] = await Promise.all([api('/providers'), api('/channel-kinds')])
}

export async function loadAll() {
  const [sites, watches, channels, events, outbox] = await Promise.all([
    api('/sites'),
    api('/watches'),
    api('/channels'),
    api('/stock-events?limit=500'),
    api('/outbox'),
  ])
  Object.assign(state, { sites, watches, channels, events, outbox })
}

export async function refreshSite(id) {
  try {
    const site = await api(`/sites/${id}`)
    const i = state.sites.findIndex((s) => s.id === id)
    if (i >= 0) {
      const before = new Map(state.sites[i].products.map((p) => [p.key, p.stock]))
      for (const p of site.products) {
        if (p.stock === 'in_stock' && before.get(p.key) !== 'in_stock') light(`${id}:${p.key}`)
      }
      state.sites[i] = site
    }
    else state.sites.push(site)
  } catch {
    state.sites = state.sites.filter((s) => s.id !== id)
  }
}

const timers = {}
/** Coalesce bursts of live messages into one reload per key. */
export function later(key, fn, ms = 600) {
  clearTimeout(timers[key])
  timers[key] = setTimeout(fn, ms)
}

export async function reloadHistory() {
  const known = new Set(state.events.map((e) => e.id))
  const [events, outbox] = await Promise.all([api('/stock-events?limit=500'), api('/outbox')])
  const fresh = new Set(state.fresh)
  for (const e of events) if (!known.has(e.id)) fresh.add(e.id)
  Object.assign(state, { events, outbox, fresh })
}

function light(id) {
  state.lit = { ...state.lit, [id]: true }
  setTimeout(() => {
    const { [id]: _, ...rest } = state.lit
    state.lit = rest
  }, 1500)
}

let toastId = 0
export function toast(message, tone = 'info', ms = 4200) {
  const id = ++toastId
  state.toasts.push({ id, message, tone })
  setTimeout(() => (state.toasts = state.toasts.filter((t) => t.id !== id)), ms)
}

export const providerOf = (kind) => state.providers.find((p) => p.kind === kind)
export const siteOf = (id) => state.sites.find((s) => s.id === id)
export const watchedKeys = (siteId) => {
  const keys = new Set()
  let all = false
  for (const w of state.watches) {
    if (w.site_id !== siteId || !w.enabled) continue
    if (!w.product_keys.length) all = true
    w.product_keys.forEach((k) => keys.add(k))
  }
  return { keys, all }
}

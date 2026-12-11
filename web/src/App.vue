<script setup>
import { computed, onMounted } from 'vue'
import { api, openStream, setCsrf, whenUnauthorized } from './api'
import { later, loadAll, loadMeta, refreshSite, reloadHistory, state, toast } from './store'
import { go, route } from './router'
import Icon from './components/Icon.vue'
import Login from './views/Login.vue'
import Overview from './views/Overview.vue'
import Sites from './views/Sites.vue'
import SiteDetail from './views/SiteDetail.vue'
import Watches from './views/Watches.vue'
import Channels from './views/Channels.vue'
import History from './views/History.vue'

const NAV = [
  { page: 'overview', label: '总览', icon: 'grid' },
  { page: 'sites', label: '站点', icon: 'server' },
  { page: 'watches', label: '关注', icon: 'eye' },
  { page: 'channels', label: '通知', icon: 'bell' },
  { page: 'history', label: '记录', icon: 'clock' },
]
const VIEWS = { overview: Overview, sites: Sites, watches: Watches, channels: Channels, history: History }
const view = computed(() => (route.value.page === 'sites' && route.value.id ? SiteDetail : VIEWS[route.value.page] || Overview))
const active = (page) => route.value.page === page
const problems = computed(() => state.sites.filter((s) => s.enabled && (s.status === 'error' || s.status === 'blocked')).length)

let closeStream = null
function onMessage(msg) {
  if (msg.type === 'site') {
    refreshSite(msg.id)
    later('history', reloadHistory)
  } else if (msg.type === 'event') {
    later('history', reloadHistory)
    if (msg.kind === 'restock' || msg.kind === 'order') toast(msg.title, 'lime', 8000)
    else if (msg.kind === 'site_error') toast(msg.title, 'warn', 6000)
  }
}

async function enter(csrf) {
  setCsrf(csrf)
  state.authed = true
  await Promise.all([loadMeta(), loadAll()])
  closeStream?.()
  closeStream = openStream(onMessage, (live) => (state.live = live))
}

async function logout() {
  await api('/logout', { method: 'POST' }).catch(() => {})
  closeStream?.()
  state.authed = false
  go('overview')
}

whenUnauthorized(() => {
  closeStream?.()
  state.authed = false
})

onMounted(async () => {
  try {
    const s = await api('/session')
    state.version = s.version
    if (s.authenticated) await enter(s.csrf)
  } catch (e) {
    toast(e.message, 'warn')
  } finally {
    state.ready = true
  }
})
</script>

<template>
  <div v-if="!state.ready" class="splash" aria-busy="true" />
  <Login v-else-if="!state.authed" @done="enter" />
  <div v-else class="shell">
    <aside class="side">
      <a class="brand" href="#/overview" aria-label="VPS Watch 总览">
        <img src="/favicon.svg" width="28" height="28" alt="" />
        <span>VPS Watch</span>
      </a>
      <nav class="nav" aria-label="主导航">
        <a
          v-for="n in NAV"
          :key="n.page"
          :href="`#/${n.page}`"
          :class="{ on: active(n.page) }"
          :aria-current="active(n.page) ? 'page' : undefined"
        >
          <Icon :name="n.icon" />
          <span>{{ n.label }}</span>
          <b v-if="n.page === 'sites' && problems" class="badge num" :aria-label="`${problems} 个站点异常`">{{ problems }}</b>
        </a>
      </nav>
      <div class="side-foot">
        <span class="live" :class="{ on: state.live }" role="status">
          <i />{{ state.live ? '实时连接' : '正在重连' }}
        </span>
        <button class="btn ghost small" type="button" @click="logout"><Icon name="out" :size="16" />退出</button>
        <span class="label num">v{{ state.version }}</span>
      </div>
    </aside>
    <main class="main">
      <component :is="view" :key="route.page + (route.id || '')" />
    </main>
    <div class="toasts" aria-live="polite">
      <TransitionGroup name="toast">
        <div v-for="t in state.toasts" :key="t.id" class="toast" :class="t.tone">
          <Icon :name="t.tone === 'lime' ? 'bolt' : t.tone === 'warn' ? 'x' : 'check'" :size="16" />
          <span>{{ t.message }}</span>
        </div>
      </TransitionGroup>
    </div>
  </div>
</template>

<style scoped>
.splash {
  min-height: 100dvh;
}
.shell {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  min-height: 100dvh;
}
.side {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  gap: 24px;
  height: 100dvh;
  padding: 24px 16px;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 8px;
  font-weight: 600;
  font-size: 15px;
  text-decoration: none;
}
.nav {
  display: grid;
  gap: 4px;
}
.nav a {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  height: 42px;
  padding: 0 14px;
  border-radius: var(--pill);
  color: var(--ink-2);
  font-weight: 500;
  text-decoration: none;
  transition:
    background var(--dur) var(--ease),
    color var(--dur);
}
.nav a:hover {
  color: var(--ink);
  background: rgba(255, 255, 255, 0.5);
}
.nav a.on {
  color: var(--ink);
  background: var(--card);
  box-shadow: var(--shadow);
}
.badge {
  margin-left: auto;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--danger);
  color: #fff;
  font-size: 11px;
  line-height: 20px;
  text-align: center;
}
.side-foot {
  display: grid;
  gap: 8px;
  justify-items: start;
  margin-top: auto;
  padding: 0 8px;
}
.live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--ink-2);
}
.live i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ink-3);
}
.live.on i {
  background: var(--accent-1);
  box-shadow: 0 0 0 4px rgba(61, 196, 90, 0.18);
}
.main {
  min-width: 0;
  padding: 28px 28px 40px 4px;
}
.toasts {
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 50;
  display: grid;
  gap: 8px;
  justify-items: end;
}
.toast {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: min(420px, calc(100vw - 40px));
  padding: 12px 16px;
  border-radius: 18px;
  background: var(--card);
  box-shadow: var(--shadow-lift);
  font-size: 13px;
}
.toast.lime {
  background: var(--dark);
  color: #fff;
}
.toast.lime svg {
  color: var(--accent-2);
}
.toast.warn svg {
  color: var(--warn);
}
.toast-enter-active,
.toast-leave-active {
  transition: all var(--dur) var(--ease);
}
.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

@media (max-width: 900px) {
  .shell {
    grid-template-columns: minmax(0, 1fr);
  }
  .side {
    position: fixed;
    inset: auto 0 0 0;
    z-index: 40;
    height: auto;
    padding: 8px 10px calc(8px + env(safe-area-inset-bottom));
    background: var(--card);
    box-shadow: 0 -8px 24px rgba(0, 0, 0, 0.06);
  }
  .brand,
  .side-foot {
    display: none;
  }
  .nav {
    grid-template-columns: repeat(5, 1fr);
  }
  .nav a {
    flex-direction: column;
    justify-content: center;
    gap: 2px;
    height: 52px;
    padding: 0;
    border-radius: 16px;
    font-size: 11px;
  }
  .nav a.on {
    box-shadow: none;
    background: var(--well);
  }
  .badge {
    position: absolute;
    top: 4px;
    right: calc(50% - 22px);
    margin: 0;
  }
  .main {
    padding: 20px 14px 96px;
  }
  .toasts {
    right: 12px;
    bottom: 84px;
  }
}
</style>

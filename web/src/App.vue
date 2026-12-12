<script setup>
import { computed, onMounted } from 'vue'
import { api, openStream, setCsrf, whenUnauthorized } from './api'
import { later, loadAll, loadMeta, refreshSite, reloadHistory, state, toast } from './store'
import { go, route } from './router'
import Icon from './components/Icon.vue'
import Modal from './components/Modal.vue'
import ThemeSwitch from './components/ThemeSwitch.vue'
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
function answer(yes) {
  state.asking?.resolve(yes)
  state.asking = null
}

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
          <Icon :name="n.icon" :size="18" />
          <span>{{ n.label }}</span>
          <b v-if="n.page === 'sites' && problems" class="badge mono" :aria-label="`${problems} 个站点异常`">{{ problems }}</b>
        </a>
      </nav>
      <div class="side-foot">
        <span class="live" :class="{ on: state.live }" role="status">
          <i />{{ state.live ? '实时连接' : '重连中…' }}<span class="mono ver">v{{ state.version }}</span>
        </span>
        <div class="foot-row">
          <button class="btn quiet" type="button" @click="logout">退出登录</button>
          <ThemeSwitch />
        </div>
      </div>
    </aside>
    <main class="main">
      <component :is="view" :key="route.page + (route.id || '')" />
      <footer class="main-foot">
        <span class="live" :class="{ on: state.live }">
          <i />{{ state.live ? '实时连接' : '重连中…' }}<span class="mono ver">v{{ state.version }}</span>
        </span>
        <div class="foot-row">
          <button class="btn quiet" type="button" @click="logout">退出登录</button>
          <ThemeSwitch />
        </div>
      </footer>
    </main>
    <Modal v-if="state.asking" :title="state.asking.title" @close="answer(false)">
      <p class="muted">{{ state.asking.message }}</p>
      <template #footer>
        <button class="btn" type="button" @click="answer(false)">取消</button>
        <button class="btn primary danger-fill" type="button" @click="answer(true)">{{ state.asking.action }}</button>
      </template>
    </Modal>
    <div class="toasts" aria-live="polite">
      <TransitionGroup name="toast">
        <div v-for="t in state.toasts" :key="t.id" class="toast" :class="t.tone">
          <i v-if="t.tone === 'lime'" class="led in_stock" />
          <Icon v-else :name="t.tone === 'warn' ? 'x' : 'check'" :size="16" />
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
  grid-template-columns: 208px minmax(0, 1fr);
  min-height: 100dvh;
}
.side {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  gap: 32px;
  height: 100dvh;
  padding: 28px 16px 20px 24px;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 600;
  font-size: 15px;
  text-decoration: none;
}
.nav {
  display: grid;
  gap: 2px;
}
.nav a {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  height: 40px;
  padding: 0 12px;
  color: var(--ink-2);
  font-weight: 500;
  text-decoration: none;
  transition: color var(--dur) var(--ease);
}
.nav a::before {
  content: '';
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 2px;
  border-radius: 2px;
  background: var(--ink);
  transform: scaleY(0);
  transition: transform var(--dur) var(--ease);
}
.nav a:hover {
  color: var(--ink);
}
.nav a.on {
  color: var(--ink);
}
.nav a.on::before {
  transform: scaleY(1);
}
.badge {
  margin-left: auto;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 10px;
  background: var(--danger);
  color: #fff;
  font-size: 11px;
  line-height: 20px;
  text-align: center;
}
.foot-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  padding-right: 8px;
}
/* phones: the sidebar becomes a tab bar, so its foot moves to the end of the page */
.main-foot {
  display: none;
}
.side-foot {
  display: grid;
  gap: 2px;
  justify-items: start;
  margin-top: auto;
  padding: 16px 0 0 12px;
  border-top: 1px solid var(--line);
  font-size: 12px;
  color: var(--ink-2);
}
.live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.ver {
  margin-left: 4px;
  color: var(--ink-2);
}
.live i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--ink-3);
}
.live.on i {
  background: var(--accent);
}
.main {
  justify-self: center;
  width: 100%;
  min-width: 0;
  max-width: 1520px; /* wide screens: centred in the space right of the sidebar, never left-hugging */
  padding: 32px 40px 48px 16px;
}
.toasts {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 50;
  display: grid;
  gap: 8px;
  justify-items: end;
}
.toast {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: min(420px, calc(100vw - 32px));
  padding: 12px 16px;
  border-radius: 16px;
  background: var(--card);
  box-shadow: var(--shadow-lift);
  font-size: 13px;
}
.toast.lime {
  background: var(--dark);
  color: #fff;
}
.toast.warn svg {
  color: var(--warn);
}
.toast-enter-active,
.toast-leave-active {
  transition:
    opacity var(--dur) var(--ease),
    transform var(--dur) var(--ease);
}
.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(16px);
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
    padding: 4px 8px calc(4px + env(safe-area-inset-bottom));
    background: var(--card);
    box-shadow: 0 -1px 0 var(--line);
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
    height: 56px;
    padding: 0;
    font-size: 12px;
  }
  .nav a::before {
    left: 30%;
    right: 30%;
    top: 0;
    bottom: auto;
    width: auto;
    height: 2px;
    transform: scaleX(0);
  }
  .nav a.on::before {
    transform: scaleX(1);
  }
  .badge {
    position: absolute;
    top: 6px;
    left: calc(50% + 4px);
    margin: 0;
  }
  .main {
    padding: 24px 16px 96px;
  }
  .main-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    margin-top: 32px;
    padding-top: 16px;
    border-top: 1px solid var(--line);
    font-size: 12px;
    color: var(--ink-2);
  }
  .main-foot {
    flex-wrap: wrap;
  }
  .main-foot .foot-row {
    width: auto;
    padding-right: 0;
  }
  .main-foot .btn {
    min-height: 44px; /* finger-sized */
  }
  .toasts {
    right: 12px;
    bottom: 80px;
  }
}
</style>

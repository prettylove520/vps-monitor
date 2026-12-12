<script setup>
// The stock wall as a server rack: one 1U unit per site, one port per product, a light per port.
// The only toy on the page is each unit's "检查" key, which really runs a check.
import { computed, ref } from 'vue'
import { api } from '../api'
import { STATUS, STOCK, siteHost } from '../format'
import { refreshSite, state, toast, watchedKeys } from '../store'
import Ring from './Ring.vue'

const emit = defineEmits(['add'])
// sample: fake sites drawn as a non-interactive preview (used by the empty overview)
const props = defineProps({ sample: { type: Array, default: null } })
const checking = ref(new Set())
const ORDER = { in_stock: 0, unknown: 1, out_of_stock: 2 }

const units = computed(() =>
  (props.sample || state.sites).map((site, i) => {
    const { keys, all } = watchedKeys(site.id)
    const ports = [...site.products]
      .sort((a, b) => ORDER[a.stock] - ORDER[b.stock] || a.name.localeCompare(b.name))
      .map((p) => ({ ...p, watched: all || keys.has(p.key), lit: !!state.lit[`${site.id}:${p.key}`] }))
    return { site, ports, u: String(i + 1).padStart(2, '0'), inStock: ports.filter((p) => p.stock === 'in_stock').length }
  }),
)
const lit = computed(() => units.value.reduce((n, u) => n + u.inStock, 0))
const total = computed(() => units.value.reduce((n, u) => n + u.ports.length, 0))

function progress(site) {
  if (!site.enabled || !site.next_check || !site.last_check) return 0
  const span = site.next_check - site.last_check
  return span > 0 ? (state.now - site.last_check) / span : 1
}
const amount = (p) => {
  const first = p.prices?.[0]
  return first ? `${first.amount} ${first.currency}` : '—'
}

async function check(site) {
  checking.value = new Set(checking.value).add(site.id)
  try {
    const r = await api(`/sites/${site.id}/check`, { method: 'POST' })
    if (!r.ok) toast(`${site.name}：${r.error}`, 'warn')
  } catch (e) {
    toast(e.message, 'warn')
  } finally {
    const next = new Set(checking.value)
    next.delete(site.id)
    checking.value = next
    refreshSite(site.id)
  }
}
</script>

<template>
  <section
    class="rack"
    :class="{ sample }"
    :aria-labelledby="sample ? undefined : 'rack-title'"
    :aria-hidden="sample ? 'true' : undefined"
    :inert="sample ? true : undefined"
  >
    <header class="rack-head">
      <h2 :id="sample ? undefined : 'rack-title'" class="tag">{{ sample ? '示例机柜' : '机柜' }} · {{ units.length }} 台设备</h2>
      <span class="tag">{{ lit }} / {{ total }} 端口亮灯</span>
    </header>

    <ol v-if="units.length" class="units">
      <li v-for="u in units" :key="u.site.id" class="unit" :class="{ paused: !u.site.enabled }">
        <span class="ear" aria-hidden="true"><i /><b class="tag">U{{ u.u }}</b><i /></span>

        <a class="plate" :href="`#/sites/${u.site.id}`">
          <span class="name ellipsis">{{ u.site.name }}</span>
          <span class="tag ellipsis">{{ siteHost(u.site) }} · {{ u.site.interval }}S</span>
          <span v-if="u.site.enabled && u.site.last_error && u.site.status !== 'ok'" class="fault ellipsis" :class="u.site.status">
            {{ u.site.last_error }}
          </span>
        </a>

        <ul v-if="u.ports.length" class="ports" :aria-label="`${u.site.name} 的商品`">
          <li v-for="p in u.ports" :key="p.key" class="port" :class="[p.stock, { watched: p.watched }]">
            <i class="led" :class="[p.stock, { lit: p.lit }]" />
            <span class="grow">
              <span class="pname ellipsis" :title="p.name">{{ p.name }}</span>
              <span class="pmeta mono ellipsis">{{ amount(p) }}<template v-if="p.quantity"> · ×{{ p.quantity }}</template></span>
            </span>
            <span class="sr-only">{{ STOCK[p.stock] }}{{ p.watched ? '，已关注' : '' }}</span>
          </li>
        </ul>
        <p v-else class="ports none tag">{{ u.site.last_check ? '没有读到商品' : '等待第一次检查' }}</p>

        <div class="ctl">
          <span class="tag status">{{ u.site.enabled ? STATUS[u.site.status] : '已暂停' }}</span>
          <Ring v-if="u.site.enabled" :progress="progress(u.site)" :size="24" />
          <button
            class="key"
            type="button"
            :disabled="checking.has(u.site.id) || !u.site.enabled"
            :aria-label="`立即检查 ${u.site.name}`"
            @click="check(u.site)"
          >
            <span v-if="checking.has(u.site.id)" class="spin" />
            <span v-else class="mono">检查</span>
          </button>
        </div>
        <span class="ear" aria-hidden="true"><i /><i /></span>
      </li>
    </ol>

    <div v-else class="vacant">
      <div v-for="n in 3" :key="n" class="slot" aria-hidden="true"><span class="tag">U0{{ n }} · 空槽位</span></div>
      <p>机柜还是空的。添加一个站点，它会作为一台设备装进来，每款商品一个端口灯。</p>
      <button class="btn on-dark" type="button" @click="emit('add')">添加站点</button>
    </div>

    <footer v-if="units.length" class="legend tag" aria-hidden="true">
      <span><i class="led in_stock" />有货</span>
      <span><i class="led" />缺货</span>
      <span><i class="led unknown" />未知</span>
      <span><i class="fold" />已关注</span>
    </footer>
  </section>
</template>

<style scoped>
.rack {
  --rail: #1b1b1e;
  --port: #202024;
  display: flex;
  flex-direction: column;
  padding: 16px;
  border-radius: var(--radius-card);
  background: var(--dark);
  color: var(--on-dark);
  box-shadow:
    var(--shadow),
    inset 0 0 0 1px var(--line);
}
.rack .tag {
  color: var(--on-dark-2);
}
:global(html[data-theme='dark']) .rack {
  /* on a dark page the rack is a recessed panel, not a black hole: one shade below the cards, edged */
  --rail: #1d1d21;
  --port: #25252a;
  box-shadow:
    var(--shadow),
    inset 0 0 0 1px rgba(255, 255, 255, 0.1);
}
.rack-head,
.legend {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 4px 8px 12px;
}
.rack-head h2 {
  margin: 0;
}
.units {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.unit {
  display: grid;
  grid-template-columns: 28px minmax(120px, 200px) minmax(0, 1fr) auto 28px;
  align-items: center;
  gap: 16px;
  min-height: 76px;
  padding: 10px 0;
  border-radius: var(--radius-ctl);
  background: var(--rail);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}
.unit.paused > :not(.ear) {
  opacity: 0.45;
}
.ear {
  display: grid;
  justify-items: center;
  align-content: space-between;
  align-self: stretch;
  padding: 2px 0;
}
.ear i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #2c2c31;
  box-shadow: inset 0 1px 1px rgba(0, 0, 0, 0.6);
}
.ear b {
  font-size: 9px;
  letter-spacing: 0.08em;
  writing-mode: vertical-rl;
}
.plate {
  display: grid;
  gap: 2px;
  min-width: 0;
  text-decoration: none;
}
.name {
  font-weight: 600;
  font-size: 15px;
}
.plate:hover .name {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.fault {
  font-size: 12px;
  color: #ff8a5c;
}
.fault.blocked {
  color: #ff7b7b;
}
.ports {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 6px;
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}
.ports.none {
  align-self: center;
}
.port {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 9px 12px;
  border-radius: 8px;
  background: var(--port);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.04);
}
/* a folded corner marks a watched port */
.port.watched::after,
.fold {
  content: '';
  position: absolute;
  top: 0;
  right: 0;
  width: 0;
  height: 0;
  border-top: 9px solid var(--on-dark-2);
  border-left: 9px solid transparent;
  border-top-right-radius: 8px;
}
.pname,
.pmeta {
  display: block;
}
.pname {
  font-size: 13px;
  font-weight: 500;
  color: var(--on-dark-2);
}
.pmeta {
  font-size: 11px;
  color: #8e9096; /* 5.1:1 on the port */
}
.port.in_stock .pname {
  color: var(--on-dark);
}
.port.in_stock .pmeta {
  color: var(--on-dark-2);
}
.led {
  position: relative;
  background: #2f2f35;
  box-shadow: inset 0 1px 1px rgba(0, 0, 0, 0.6);
}
.led.unknown {
  background: transparent;
  box-shadow: inset 0 0 0 1.5px #4a4b51;
}
.led.in_stock {
  background: var(--accent);
  box-shadow: 0 0 10px rgba(110, 224, 79, 0.55);
}
/* coming on: one ring of light spreads and fades, once */
.led.lit::after {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: 50%;
  border: 2px solid var(--accent-2);
  animation: light-on 750ms var(--ease) both;
}
@keyframes light-on {
  from {
    transform: scale(0.6);
    opacity: 1;
  }
  to {
    transform: scale(2.4);
    opacity: 0;
  }
}
.ctl {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--on-dark-2);
}
.status {
  min-width: 4.5em;
  text-align: right;
}
.key {
  display: grid;
  place-items: center;
  width: 52px;
  height: 36px;
  border: 0;
  border-radius: 8px;
  background: #2a2a2f;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.08),
    0 2px 0 #050506;
  color: var(--on-dark);
  font-size: 12px;
  cursor: pointer;
  transition: transform 120ms var(--ease);
}
.key:hover:not(:disabled) {
  background: #323238;
}
.key:active:not(:disabled) {
  transform: translateY(2px);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}
.key:disabled {
  opacity: 0.5;
  cursor: default;
}
.key:focus-visible {
  outline-color: var(--on-dark);
}
.legend {
  justify-content: flex-start;
  gap: 20px;
  margin-top: auto; /* sits at the bottom when the rack is stretched beside a taller board */
  padding: 14px 8px 2px;
}
.legend span {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.legend .fold {
  position: relative;
  border-top-right-radius: 2px;
}
.vacant {
  display: grid;
  gap: 6px;
}
.slot {
  display: flex;
  align-items: center;
  min-height: 56px;
  padding: 0 16px;
  border-radius: var(--radius-ctl);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.08);
}
.vacant p {
  max-width: 44ch;
  margin: 14px 8px 0;
  color: var(--on-dark-2);
}
.btn.on-dark {
  justify-self: start;
  margin: 0 8px 4px;
  color: var(--on-dark);
}
.btn.on-dark:focus-visible {
  outline-color: var(--on-dark);
}

@media (max-width: 760px) {
  .unit {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 12px;
    padding: 14px;
  }
  .ear {
    display: none;
  }
  .ports {
    grid-column: 1 / -1;
    grid-row: 2;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .status {
    display: none;
  }
  .legend {
    flex-wrap: wrap;
    gap: 8px 16px;
  }
}
</style>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { CHANGE, EVENT_KIND, ORDER, OUTBOX, datetime, price } from '../format'
import { siteOf, state } from '../store'
import EmptyState from '../components/EmptyState.vue'

const TABS = [
  { id: 'stock', label: '库存变化' },
  { id: 'outbox', label: '通知' },
  { id: 'orders', label: '锁单' },
  { id: 'logs', label: '日志' },
]
const tab = ref('stock')
const siteId = ref(0)
const orders = ref(null) // null until loaded, so the empty state does not flash
const logs = ref([])

const stock = computed(() => state.events.filter((e) => !siteId.value || e.site_id === siteId.value))
const productName = (o) =>
  siteOf(o.site_id)?.products.find((p) => p.key === o.product_key)?.name || o.product_key
const EMPTY = {
  stock: {
    title: '还没有库存变化',
    text: '站点每次检查后，商品从缺货变有货（补货）、从有货变缺货（售罄），都会按时间记在这里。',
    rows: [
      ['补货', 'HK Lite 1C1G', '29.00 CNY', '12/11 23:33', true],
      ['售罄', 'LAX Std 2C2G', '45.00 CNY', '12/11 21:02', false],
      ['补货', 'LAX Std 2C2G', '45.00 CNY', '12/10 09:47', true],
    ],
  },
  outbox: {
    title: '还没有发送过通知',
    text: '关注规则命中后，每个启用的渠道各投递一次；失败会自动重试，每次结果都在这里。',
    rows: [
      ['已发送', 'HK Lite 1C1G 补货', 'Telegram', '12/11 23:33', true],
      ['已发送', 'HK Lite 1C1G 补货', 'Bark', '12/11 23:33', true],
      ['重试中', 'LAX Std 2C2G 补货', 'Webhook', '12/10 09:47', false],
    ],
  },
  orders: {
    title: '还没有锁单记录',
    text: '在关注规则里打开「自动锁单」后，补货时会自动下单占住机器，但永远不会替你付款。',
    rows: [
      ['已锁单', 'HK Lite 1C1G', '待付款', '12/11 23:33', true],
      ['失败', 'LAX Std 2C2G', '已售罄', '12/10 09:47', false],
    ],
  },
}
const empty = computed(() => {
  if (tab.value === 'stock') return !stock.value.length
  if (tab.value === 'outbox') return !state.outbox.length
  if (tab.value === 'orders') return orders.value !== null && !orders.value.length
  return false
})
const channelName = (id) => state.channels.find((c) => c.id === id)?.name || '已删除渠道'

async function load() {
  if (tab.value === 'orders') orders.value = await api('/orders').catch(() => [])
  if (tab.value === 'logs') logs.value = await api(`/logs?limit=300${siteId.value ? `&site_id=${siteId.value}` : ''}`).catch(() => [])
}
onMounted(load)
watch([tab, siteId], load)
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>记录</h1>
        <p class="muted">库存变化、通知投递、锁单结果和运行日志。</p>
      </div>
      <label v-if="tab === 'stock' || tab === 'logs'" class="field filter">
        <span class="sr-only">按站点筛选</span>
        <select v-model="siteId" class="input">
          <option :value="0">全部站点</option>
          <option v-for="s in state.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select>
      </label>
    </header>

    <div class="tabs" role="tablist" aria-label="记录类型">
      <button
        v-for="t in TABS"
        :key="t.id"
        type="button"
        role="tab"
        :aria-selected="tab === t.id"
        :class="{ on: tab === t.id }"
        @click="tab = t.id"
      >
        {{ t.label }}
      </button>
    </div>

    <EmptyState v-if="empty" role="tabpanel" :title="EMPTY[tab].title" :text="EMPTY[tab].text">
      <template #art>
        <div v-for="r in EMPTY[tab].rows" :key="r.join()" class="mock">
          <div class="mock-line">
            <i class="mock-dot" :class="{ on: r[4] }" /><span class="label">{{ r[0] }}</span><b class="grow">{{ r[1] }}</b>
            <span class="mono label">{{ r[2] }}</span>
          </div>
          <div class="mock-line mono label"><span class="grow" />{{ r[3] }}</div>
        </div>
      </template>
    </EmptyState>

    <section v-else class="card" role="tabpanel">
      <ul v-if="tab === 'stock'" class="rows">
        <li v-for="e in stock" :key="e.id" class="row">
          <span class="kind" :class="e.kind">{{ CHANGE[e.kind] }}</span>
          <div class="grow">
            <p class="ellipsis">{{ e.product.name }}</p>
            <p class="label">{{ siteOf(e.site_id)?.name || '已删除站点' }}</p>
          </div>
          <span class="mono muted small hide-s">{{ price(e.product) }}</span>
          <span class="tag">{{ datetime(e.created) }}</span>
        </li>
      </ul>

      <ul v-else-if="tab === 'outbox'" class="rows">
        <li v-for="o in state.outbox" :key="o.id" class="row">
          <span class="state kind" :class="{ ok: o.status === 'sent', error: o.status === 'failed' }">{{ OUTBOX[o.status] }}</span>
          <div class="grow">
            <p class="ellipsis">{{ o.event.title }}</p>
            <p class="label ellipsis">
              {{ EVENT_KIND[o.event.kind] }} · {{ channelName(o.channel_id) }}<template v-if="o.attempts > 1"> · 第 {{ o.attempts }} 次</template
              ><template v-if="o.error"> · {{ o.error }}</template>
            </p>
          </div>
          <span class="tag">{{ datetime(o.created) }}</span>
        </li>
      </ul>

      <ul v-else-if="tab === 'orders'" class="rows">
        <li v-for="o in orders" :key="o.id" class="row">
          <span class="state kind" :class="{ ok: o.status === 'locked', error: o.status === 'failed' }">{{ ORDER[o.status] }}</span>
          <div class="grow">
            <p class="ellipsis">{{ o.site_name || '已删除站点' }} · {{ productName(o) }}</p>
            <p class="label">{{ o.message }}</p>
          </div>
          <span v-if="o.total" class="mono price">{{ o.total }}</span>
          <a v-if="o.invoice_url && o.status === 'locked'" class="btn" :href="o.invoice_url" target="_blank" rel="noopener noreferrer">去付款</a>
          <span class="tag">{{ datetime(o.created) }}</span>
        </li>
      </ul>

      <ol v-else class="log mono">
        <li v-if="!logs.length" class="muted">暂无日志。</li>
        <li v-for="l in logs" :key="l.id" :class="{ warn: l.level === 'warning' }">
          <time>{{ datetime(l.created) }}</time><span>{{ l.message }}</span>
        </li>
      </ol>
    </section>
  </div>
</template>

<style scoped>
.filter {
  min-width: 200px;
}
.tabs {
  display: flex;
  gap: 24px;
  margin-bottom: var(--gap);
  box-shadow: inset 0 -1px 0 var(--line);
  overflow-x: auto;
  overflow-y: hidden;
}
.tabs button {
  position: relative;
  min-height: 40px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--ink-2);
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: color var(--dur) var(--ease);
}
.tabs button::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 2px;
  background: var(--ink);
  transform: scaleX(0);
  transform-origin: left;
  transition: transform var(--dur) var(--ease);
}
.tabs button:hover,
.tabs button.on {
  color: var(--ink);
}
.tabs button.on::after {
  transform: scaleX(1);
}
.kind {
  min-width: 5em;
  font-size: 13px;
  font-weight: 500;
}
.kind.soldout,
.kind.removed {
  color: var(--ink-2);
  font-weight: 400;
}
.small {
  font-size: 12px;
}
.price {
  font-size: 12px;
  color: var(--ink-2);
  white-space: nowrap;
}
.grow p:first-child {
  font-weight: 500;
}
.log {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
  line-height: 1.5;
}
.log li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 16px;
}
.log time {
  color: var(--ink-2);
}
.log .warn span {
  color: var(--warn);
}
@media (max-width: 640px) {
  .hide-s {
    display: none;
  }
}
</style>

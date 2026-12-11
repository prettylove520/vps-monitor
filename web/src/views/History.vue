<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { CHANGE, EVENT_KIND, ORDER, OUTBOX, datetime, price } from '../format'
import { siteOf, state } from '../store'

const TABS = [
  { id: 'stock', label: '库存变化' },
  { id: 'outbox', label: '通知' },
  { id: 'orders', label: '锁单' },
  { id: 'logs', label: '日志' },
]
const tab = ref('stock')
const siteId = ref(0)
const orders = ref([])
const logs = ref([])

const stock = computed(() => state.events.filter((e) => !siteId.value || e.site_id === siteId.value))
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

    <section class="card" role="tabpanel">
      <ul v-if="tab === 'stock'" class="rows">
        <li v-if="!stock.length" class="muted">暂无记录。</li>
        <li v-for="e in stock" :key="e.id" class="row">
          <span class="pill" :class="{ in: e.kind === 'restock' }">{{ CHANGE[e.kind] }}</span>
          <div class="grow">
            <p class="ellipsis">{{ e.product.name }}</p>
            <p class="label">{{ siteOf(e.site_id)?.name || '已删除站点' }}</p>
          </div>
          <span class="num muted hide-s">{{ price(e.product) }}</span>
          <span class="label num">{{ datetime(e.created) }}</span>
        </li>
      </ul>

      <ul v-else-if="tab === 'outbox'" class="rows">
        <li v-if="!state.outbox.length" class="muted">还没有发送过通知。</li>
        <li v-for="o in state.outbox" :key="o.id" class="row">
          <span class="pill" :class="{ ok: o.status === 'sent', error: o.status === 'failed' }"><i class="dot" />{{ OUTBOX[o.status] }}</span>
          <div class="grow">
            <p class="ellipsis">{{ o.event.title }}</p>
            <p class="label ellipsis">
              {{ EVENT_KIND[o.event.kind] }} · {{ channelName(o.channel_id) }}<template v-if="o.attempts > 1"> · 第 {{ o.attempts }} 次</template
              ><template v-if="o.error"> · {{ o.error }}</template>
            </p>
          </div>
          <span class="label num">{{ datetime(o.created) }}</span>
        </li>
      </ul>

      <ul v-else-if="tab === 'orders'" class="rows">
        <li v-if="!orders.length" class="muted">还没有锁单记录。</li>
        <li v-for="o in orders" :key="o.id" class="row">
          <span class="pill" :class="{ in: o.status === 'locked', error: o.status === 'failed' }">{{ ORDER[o.status] }}</span>
          <div class="grow">
            <p class="ellipsis">{{ siteOf(o.site_id)?.name || '已删除站点' }} · {{ o.product_key }}</p>
            <p class="label ellipsis">{{ o.message }}</p>
          </div>
          <a v-if="o.invoice_url" class="btn small" :href="o.invoice_url" target="_blank" rel="noopener noreferrer">去付款</a>
          <span class="label num">{{ datetime(o.created) }}</span>
        </li>
      </ul>

      <ul v-else class="rows">
        <li v-if="!logs.length" class="muted">暂无日志。</li>
        <li v-for="l in logs" :key="l.id" class="row log">
          <span class="label num">{{ datetime(l.created) }}</span>
          <span class="grow" :class="{ warn: l.level === 'warning' }">{{ l.message }}</span>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.filter {
  min-width: 200px;
}
.tabs {
  display: inline-flex;
  gap: 4px;
  margin-bottom: var(--gap);
  padding: 4px;
  border-radius: 999px;
  background: var(--bg-deep);
}
.tabs button {
  min-height: 34px;
  padding: 0 16px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  font-weight: 500;
  cursor: pointer;
  transition: background var(--dur) var(--ease);
}
.tabs button.on {
  background: var(--card);
  color: var(--ink);
  box-shadow: var(--shadow);
}
.log {
  align-items: flex-start;
  font-size: 13px;
}
.warn {
  color: var(--warn);
}
@media (max-width: 640px) {
  .hide-s {
    display: none;
  }
  .tabs {
    display: flex;
    overflow-x: auto;
  }
}
</style>

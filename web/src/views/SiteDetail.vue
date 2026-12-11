<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { CHANGE, STATUS, STOCK, ago, datetime, price, siteHost } from '../format'
import { go, route } from '../router'
import { ask, loadAll, providerOf, state, toast } from '../store'
import AccountCard from '../components/AccountCard.vue'
import Icon from '../components/Icon.vue'
import SiteEditor from './SiteEditor.vue'
import WatchEditor from './WatchEditor.vue'

const site = computed(() => state.sites.find((s) => s.id === route.value.id))
const watches = computed(() => state.watches.filter((w) => w.site_id === route.value.id))
const events = computed(() => state.events.filter((e) => e.site_id === route.value.id).slice(0, 30))
const logs = ref([])
const editing = ref(false)
const addingWatch = ref(false)

async function loadLogs() {
  logs.value = await api(`/logs?site_id=${route.value.id}&limit=50`).catch(() => [])
}
onMounted(loadLogs)
watch(() => site.value?.last_check, loadLogs)

async function remove() {
  if (!(await ask(`删除站点「${site.value.name}」？`, '它的关注规则、补货记录和日志会一起删除，不能恢复。'))) return
  try {
    await api(`/sites/${site.value.id}`, { method: 'DELETE' })
    await loadAll()
    toast('站点已删除')
    go('sites')
  } catch (e) {
    toast(e.message, 'warn')
  }
}
</script>

<template>
  <div v-if="!site" class="card empty">
    <h2>站点不存在</h2>
    <a class="btn" href="#/sites">返回站点列表</a>
  </div>
  <div v-else>
    <header class="page-head">
      <div>
        <a class="btn quiet back" href="#/sites"><Icon name="back" :size="14" />站点</a>
        <h1>{{ site.name }}</h1>
        <p class="meta">
          <span class="tag">{{ providerOf(site.provider)?.label }} · {{ siteHost(site) }} · 每 {{ site.interval }}S</span>
          <span class="state" :class="site.enabled ? site.status : ''">{{ site.enabled ? STATUS[site.status] : '已暂停' }}</span>
        </p>
      </div>
      <div class="actions">
        <button class="btn" type="button" @click="editing = true">编辑</button>
        <button class="btn danger" type="button" @click="remove">删除站点</button>
      </div>
    </header>

    <div class="layout">
      <section class="card" aria-labelledby="p-title">
        <div class="card-head">
          <h2 id="p-title">商品 <span class="mono muted">{{ site.products.length }}</span></h2>
          <span class="tag">上次检查 {{ ago(site.last_check, state.now) }}</span>
        </div>
        <p v-if="site.enabled && site.last_error && site.status !== 'ok'" class="error-box">{{ site.last_error }}</p>
        <p v-if="!site.products.length" class="muted">还没有成功检查过。</p>
        <ul class="rows">
          <li v-for="p in site.products" :key="p.key" class="row">
            <i class="led" :class="p.stock" />
            <div class="grow">
              <a v-if="p.url" class="pname ellipsis" :href="p.url" target="_blank" rel="noopener noreferrer">{{ p.name }}</a>
              <span v-else class="pname ellipsis">{{ p.name }}</span>
              <span class="tag ellipsis">{{ p.key }}<template v-if="p.note"> · {{ p.note }}</template></span>
            </div>
            <span class="mono price">{{ price(p) }}</span>
            <span class="stock" :class="p.stock">{{ STOCK[p.stock] }}<template v-if="p.quantity"> ×{{ p.quantity }}</template></span>
          </li>
        </ul>
      </section>

      <div class="stack">
        <section class="card" aria-labelledby="w-title">
          <div class="card-head">
            <h2 id="w-title">关注规则</h2>
            <button class="btn" type="button" @click="addingWatch = true">添加关注</button>
          </div>
          <p v-if="!watches.length" class="muted">没有关注规则时，补货只记录、不提醒。</p>
          <ul class="rows">
            <li v-for="w in watches" :key="w.id" class="row">
              <a class="grow ellipsis plain" href="#/watches">{{ w.name }}</a>
              <span v-if="w.auto_order" class="tag">自动锁单</span>
              <span class="tag">{{ w.product_keys.length ? `${w.product_keys.length} 款` : '全部商品' }}</span>
            </li>
          </ul>
        </section>

        <AccountCard v-if="providerOf(site.provider)?.can_order" :site="site" :watches="watches" />

        <section class="card" aria-labelledby="e-title">
          <h2 id="e-title" class="card-head">库存变化</h2>
          <p v-if="!events.length" class="muted">暂无变化。</p>
          <ul class="rows">
            <li v-for="e in events" :key="e.id" class="row">
              <span class="kind" :class="e.kind">{{ CHANGE[e.kind] }}</span>
              <span class="grow ellipsis">{{ e.product.name }}</span>
              <span class="mono tag">{{ datetime(e.created) }}</span>
            </li>
          </ul>
        </section>

        <section class="card" aria-labelledby="l-title">
          <h2 id="l-title" class="card-head">日志</h2>
          <ol class="log mono">
            <li v-if="!logs.length" class="muted">暂无日志。</li>
            <li v-for="l in logs" :key="l.id" :class="{ warn: l.level === 'warning' }">
              <time>{{ datetime(l.created) }}</time><span>{{ l.message }}</span>
            </li>
          </ol>
        </section>
      </div>
    </div>

    <SiteEditor v-if="editing" :site="site" @close="editing = false" />
    <WatchEditor v-if="addingWatch" :preset-site="site.id" @close="addingWatch = false" />
  </div>
</template>

<style scoped>
.back {
  margin-bottom: 4px;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 16px;
}
.layout {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
  gap: var(--gap);
  align-items: start;
}
.grow {
  display: grid;
}
.pname {
  display: block;
  font-weight: 500;
  text-decoration: none;
}
a.pname:hover,
.plain:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.plain {
  text-decoration: none;
}
.price {
  font-size: 12px;
  color: var(--ink-2);
  white-space: nowrap;
}
.stock {
  min-width: 4em;
  font-size: 13px;
  text-align: right;
  white-space: nowrap;
  color: var(--ink-2);
}
.stock.in_stock {
  color: var(--ink);
  font-weight: 600;
}
.kind {
  min-width: 4.5em;
  font-size: 13px;
  font-weight: 500;
}
.kind.soldout,
.kind.removed {
  color: var(--ink-2);
}
.log {
  display: grid;
  gap: 6px;
  max-height: 360px;
  margin: 0;
  padding: 14px 16px;
  overflow: auto;
  border-radius: var(--radius-ctl);
  background: var(--well);
  list-style: none;
  font-size: 12px;
  line-height: 1.5;
}
.log li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 12px;
}
.log time {
  color: var(--ink-2);
}
.log .warn span {
  color: var(--warn);
}
@media (max-width: 1000px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 640px) {
  .price {
    display: none;
  }
}
</style>

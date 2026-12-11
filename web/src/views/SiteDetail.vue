<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import { CHANGE, STATUS, STOCK, ago, datetime, price, siteHost } from '../format'
import { go, route } from '../router'
import { loadAll, providerOf, state, toast } from '../store'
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
  if (!confirm(`删除站点「${site.value.name}」？它的关注规则和补货记录会一起删除，不能恢复。`)) return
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
    <h3>站点不存在</h3>
    <a class="btn" href="#/sites">返回站点列表</a>
  </div>
  <div v-else>
    <header class="page-head">
      <div>
        <a class="back label" href="#/sites"><Icon name="back" :size="14" />站点</a>
        <h1>{{ site.name }}</h1>
        <p class="muted">
          {{ providerOf(site.provider)?.label }} · {{ siteHost(site) }} · 每 {{ site.interval }} 秒 ·
          <span class="pill" :class="site.status"><i class="dot" />{{ site.enabled ? STATUS[site.status] : '已暂停' }}</span>
        </p>
      </div>
      <div class="head-actions">
        <button class="btn" type="button" @click="editing = true"><Icon name="edit" :size="16" />编辑</button>
        <button class="btn danger ghost" type="button" @click="remove"><Icon name="trash" :size="16" />删除</button>
      </div>
    </header>

    <div class="layout">
      <section class="card products" aria-labelledby="p-title">
        <div class="card-head">
          <h2 id="p-title">商品（{{ site.products.length }}）</h2>
          <span class="label">上次检查 {{ ago(site.last_check, state.now) }}</span>
        </div>
        <p v-if="site.last_error && site.status !== 'ok'" class="error-box">{{ site.last_error }}</p>
        <p v-if="!site.products.length" class="muted">还没有成功检查过。</p>
        <ul class="rows">
          <li v-for="p in site.products" :key="p.key" class="row">
            <div class="grow">
              <p class="ellipsis">
                <a v-if="p.url" :href="p.url" target="_blank" rel="noopener noreferrer">{{ p.name }}</a>
              </p>
              <p class="label ellipsis">{{ p.key }}<template v-if="p.note"> · {{ p.note }}</template></p>
            </div>
            <span class="num muted">{{ price(p) }}</span>
            <span class="pill" :class="{ in: p.stock === 'in_stock' }">
              <i class="dot" />{{ STOCK[p.stock] }}<template v-if="p.quantity"> · {{ p.quantity }}</template>
            </span>
          </li>
        </ul>
      </section>

      <div class="stack">
        <section class="card" aria-labelledby="w-title">
          <div class="card-head">
            <h2 id="w-title">关注规则</h2>
            <button class="btn small" type="button" @click="addingWatch = true"><Icon name="plus" :size="14" />添加</button>
          </div>
          <p v-if="!watches.length" class="muted">没有关注规则时，补货不会提醒。</p>
          <a v-for="w in watches" :key="w.id" class="row link" href="#/watches">
            <span class="grow ellipsis">{{ w.name }}</span>
            <span class="label">{{ w.product_keys.length ? `${w.product_keys.length} 款` : '全部商品' }}</span>
          </a>
        </section>

        <section class="card" aria-labelledby="e-title">
          <h2 id="e-title" class="card-head">库存变化</h2>
          <p v-if="!events.length" class="muted">暂无变化。</p>
          <ul class="rows">
            <li v-for="e in events" :key="e.id" class="row">
              <span class="pill" :class="{ in: e.kind === 'restock' }">{{ CHANGE[e.kind] }}</span>
              <span class="grow ellipsis">{{ e.product.name }}</span>
              <span class="label num">{{ datetime(e.created) }}</span>
            </li>
          </ul>
        </section>

        <section class="card" aria-labelledby="l-title">
          <h2 id="l-title" class="card-head">日志</h2>
          <ul class="rows">
            <li v-for="l in logs" :key="l.id" class="row log">
              <span class="label num">{{ datetime(l.created) }}</span>
              <span class="grow" :class="{ warn: l.level === 'warning' }">{{ l.message }}</span>
            </li>
          </ul>
        </section>
      </div>
    </div>

    <SiteEditor v-if="editing" :site="site" @close="editing = false" />
    <WatchEditor v-if="addingWatch" :preset-site="site.id" @close="addingWatch = false" />
  </div>
</template>

<style scoped>
.back {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 6px;
  text-decoration: none;
}
.head-actions {
  display: flex;
  gap: 8px;
}
.layout {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
  gap: var(--gap);
  align-items: start;
}
.products a {
  text-decoration: none;
}
.products a:hover {
  text-decoration: underline;
}
.link {
  text-decoration: none;
}
.log {
  align-items: flex-start;
  font-size: 13px;
}
.log .warn {
  color: var(--warn);
}
@media (max-width: 1000px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

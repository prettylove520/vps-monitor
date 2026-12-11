<script setup>
import { ref } from 'vue'
import { api } from '../api'
import { STATUS, ago, siteHost, until } from '../format'
import { providerOf, refreshSite, state, toast } from '../store'
import Icon from '../components/Icon.vue'
import Ring from '../components/Ring.vue'
import Toggle from '../components/Toggle.vue'
import SiteEditor from './SiteEditor.vue'

const editing = ref(null) // null: closed, {}: new, site: edit
const checking = ref(new Set())

function progress(site) {
  if (!site.enabled || !site.next_check || !site.last_check) return 0
  const span = site.next_check - site.last_check
  return span > 0 ? (state.now - site.last_check) / span : 1
}

async function check(site) {
  checking.value = new Set(checking.value).add(site.id)
  try {
    const r = await api(`/sites/${site.id}/check`, { method: 'POST' })
    toast(r.ok ? `${site.name}：读到 ${r.products.length} 款商品` : `${site.name}：${r.error}`, r.ok ? 'info' : 'warn')
  } catch (e) {
    toast(e.message, 'warn')
  } finally {
    const next = new Set(checking.value)
    next.delete(site.id)
    checking.value = next
    refreshSite(site.id)
  }
}

async function setEnabled(site, on) {
  try {
    await api(`/sites/${site.id}/${on ? 'enable' : 'disable'}`, { method: 'POST' })
    await refreshSite(site.id)
  } catch (e) {
    toast(e.message, 'warn')
  }
}
const inStock = (site) => site.products.filter((p) => p.stock === 'in_stock').length
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>站点</h1>
        <p class="muted">每个站点一次抓取整站商品，圆环走满即开始下一次检查。</p>
      </div>
      <button class="btn primary" type="button" @click="editing = {}"><Icon name="plus" :size="16" />添加站点</button>
    </header>

    <div v-if="!state.sites.length" class="card empty">
      <h3>还没有站点</h3>
      <p class="muted">支持 WHMCS、JSON 接口和通用网页规则。</p>
      <button class="btn primary" type="button" @click="editing = {}">添加站点</button>
    </div>

    <div class="grid">
      <article v-for="s in state.sites" :key="s.id" class="card site" :class="{ paused: !s.enabled }">
        <div class="top">
          <Ring :progress="progress(s)" />
          <div class="grow">
            <a :href="`#/sites/${s.id}`" class="title ellipsis">{{ s.name }}</a>
            <p class="label ellipsis">{{ providerOf(s.provider)?.label || s.provider }} · {{ siteHost(s) }}</p>
          </div>
          <Toggle :model-value="s.enabled" :label="`${s.name} 启用监控`" @update:model-value="setEnabled(s, $event)" />
        </div>

        <dl class="facts">
          <div>
            <dt class="label">状态</dt>
            <dd><span class="pill" :class="s.status"><i class="dot" />{{ s.enabled ? STATUS[s.status] : '已暂停' }}</span></dd>
          </div>
          <div>
            <dt class="label">有货</dt>
            <dd class="num">{{ inStock(s) }} / {{ s.products.length }}</dd>
          </div>
          <div>
            <dt class="label">上次</dt>
            <dd>{{ ago(s.last_check, state.now) }}</dd>
          </div>
          <div>
            <dt class="label">下次</dt>
            <dd>{{ s.enabled ? until(s.next_check, state.now) : '—' }}</dd>
          </div>
        </dl>

        <p v-if="s.last_error && s.status !== 'ok'" class="err">{{ s.last_error }}</p>

        <div class="actions">
          <button class="btn small" type="button" :disabled="checking.has(s.id)" @click="check(s)">
            <span v-if="checking.has(s.id)" class="spin" /><Icon v-else name="refresh" :size="14" />检查一次
          </button>
          <button class="btn small ghost" type="button" @click="editing = s"><Icon name="edit" :size="14" />编辑</button>
          <a class="btn small ghost" :href="`#/sites/${s.id}`">详情</a>
        </div>
      </article>
    </div>

    <SiteEditor v-if="editing" :site="editing.id ? editing : null" @close="editing = null" />
  </div>
</template>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: var(--gap);
}
.site {
  display: grid;
  gap: 16px;
  align-content: start;
  transition: box-shadow var(--dur) var(--ease);
}
.site:hover {
  box-shadow: var(--shadow-lift);
}
.site.paused .top,
.site.paused .facts {
  opacity: 0.6;
}
.top {
  display: flex;
  align-items: center;
  gap: 12px;
}
.title {
  display: block;
  font-size: 15px;
  font-weight: 600;
  text-decoration: none;
}
.title:hover {
  text-decoration: underline;
}
.facts {
  display: grid;
  grid-template-columns: repeat(4, auto);
  justify-content: space-between;
  gap: 8px;
  margin: 0;
}
.facts dd {
  margin: 2px 0 0;
  font-size: 13px;
  font-weight: 500;
}
.err {
  padding: 8px 12px;
  border-radius: 12px;
  background: var(--well);
  color: var(--ink-2);
  font-size: 12px;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
@media (max-width: 640px) {
  .grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

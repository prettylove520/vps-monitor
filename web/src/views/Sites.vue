<script setup>
import { ref } from 'vue'
import { api } from '../api'
import { STATUS, ago, datetime, siteHost, until } from '../format'
import { providerOf, refreshSite, state, toast } from '../store'
import EmptyState from '../components/EmptyState.vue'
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
        <h1>站点<span v-if="state.sites.length" class="count">{{ state.sites.length }}</span></h1>
        <p class="muted">每个站点一次读完整站商品。圆环走满就开始下一次检查。</p>
      </div>
      <button class="btn primary" type="button" @click="editing = {}"><Icon name="plus" :size="16" />添加站点</button>
    </header>

    <EmptyState
      v-if="!state.sites.length"
      title="还没有站点"
      text="一个站点就是一家商店。填好地址后会先试读一次，确认能读到商品才保存；之后按间隔自动检查整站库存。"
      :points="[
        { title: 'WHMCS 商家', text: '大多数 VPS 商家用的系统，填商店首页地址即可。' },
        { title: 'JSON 接口', text: '商家提供库存接口时用它，最快也最稳。' },
        { title: '通用网页规则', text: '其他网站：用 CSS 选择器指出商品名、价格和库存。' },
      ]"
    >
      <template #art>
        <div class="mock">
          <div class="mock-line"><b class="grow">香港 CN2</b><i class="mock-dot on" /><span class="label">正常</span></div>
          <div class="mock-line mono label"><span class="grow">WHMCS 商家 · 每 60S</span><span>有货 2 / 5</span></div>
        </div>
        <div class="mock">
          <div class="mock-line"><b class="grow">洛杉矶 9929</b><i class="mock-dot on" /><span class="label">正常</span></div>
          <div class="mock-line mono label"><span class="grow">JSON 接口 · 每 30S</span><span>有货 0 / 3</span></div>
        </div>
        <div class="mock">
          <div class="mock-line"><b class="grow">东京 IIJ</b><i class="mock-dot" /><span class="label">已暂停</span></div>
          <div class="mock-line mono label"><span class="grow">通用网页 · 每 300S</span><span>有货 1 / 4</span></div>
        </div>
      </template>
    </EmptyState>

    <div class="grid">
      <article v-for="s in state.sites" :key="s.id" class="card site" :class="{ paused: !s.enabled }">
        <header class="top">
          <div class="grow">
            <a :href="`#/sites/${s.id}`" class="title ellipsis">{{ s.name }}</a>
            <span class="state" :class="s.enabled ? s.status : ''">{{ s.enabled ? STATUS[s.status] : '已暂停' }}</span>
          </div>
          <Toggle :model-value="s.enabled" :label="`${s.name} 启用监控`" @update:model-value="setEnabled(s, $event)" />
        </header>

        <dl class="plate">
          <div class="wide"><dt class="tag">系统</dt><dd class="mono ellipsis">{{ providerOf(s.provider)?.label || s.provider }}</dd></div>
          <div class="wide"><dt class="tag">地址</dt><dd class="mono ellipsis">{{ siteHost(s) || '—' }}</dd></div>
          <div><dt class="tag">间隔</dt><dd class="mono">{{ s.interval }}S</dd></div>
          <div><dt class="tag">有货</dt><dd class="mono">{{ inStock(s) }} / {{ s.products.length }}</dd></div>
          <div><dt class="tag">上次</dt><dd class="mono" :title="s.last_check ? datetime(s.last_check) : ''">{{ ago(s.last_check, state.now) }}</dd></div>
          <div class="next">
            <dt class="tag">下次</dt>
            <dd class="mono">
              <Ring v-if="s.enabled" :progress="progress(s)" :size="16" />{{ s.enabled ? until(s.next_check, state.now) : '—' }}
            </dd>
          </div>
        </dl>

        <p v-if="s.enabled && s.last_error && s.status !== 'ok'" class="err" :class="s.status">{{ s.last_error }}</p>

        <div class="actions">
          <button class="btn" type="button" :disabled="checking.has(s.id) || !s.enabled" @click="check(s)">
            <span v-if="checking.has(s.id)" class="spin" />{{ checking.has(s.id) ? '正在检查' : '立即检查' }}
          </button>
          <button class="btn" type="button" @click="editing = s">编辑</button>
          <a class="btn" :href="`#/sites/${s.id}`">详情</a>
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
}
.site.paused .plate,
.site.paused .title {
  opacity: 0.5;
}
.top {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.top .grow {
  display: grid;
  gap: 4px;
}
.title {
  display: block;
  font-size: 17px;
  font-weight: 600;
  text-decoration: none;
}
.title:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}
/* the nameplate: engraved fields on a recessed panel */
.plate {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px 10px;
  margin: 0;
  padding: 14px 16px;
  border-radius: var(--radius-ctl);
  background: var(--well);
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.05);
}
.plate .wide {
  grid-column: span 2;
}
.plate div {
  min-width: 0;
}
.plate dd {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 2px 0 0;
  font-size: 13px;
  white-space: nowrap;
}
.err {
  font-size: 13px;
  color: var(--warn);
}
.err.blocked {
  color: var(--danger);
}
@media (max-width: 640px) {
  .grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .plate {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

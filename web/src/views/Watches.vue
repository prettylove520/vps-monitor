<script setup>
import { ref } from 'vue'
import { api } from '../api'
import { ask, loadAll, siteOf, state, toast } from '../store'
import EmptyState from '../components/EmptyState.vue'
import Icon from '../components/Icon.vue'
import Toggle from '../components/Toggle.vue'
import WatchEditor from './WatchEditor.vue'

const editing = ref(null)

function conditions(w) {
  const site = siteOf(w.site_id)
  const names = w.product_keys.map((k) => site?.products.find((p) => p.key === k)?.name || k)
  const list = [names.length ? (names.length > 2 ? `${names.slice(0, 2).join('、')} 等 ${names.length} 款` : names.join('、')) : '全部商品']
  if (w.name_contains) list.push(`名称含「${w.name_contains}」`)
  if (w.max_price !== null) list.push(`≤ ${w.max_price}${w.currency ? ' ' + w.currency : ''}`)
  if (w.cycle) list.push(w.cycle)
  return list
}

function hits(w) {
  const site = siteOf(w.site_id)
  return (site?.products || []).filter(
    (p) =>
      p.stock === 'in_stock' &&
      (!w.product_keys.length || w.product_keys.includes(p.key)) &&
      (!w.name_contains || p.name.toLowerCase().includes(w.name_contains.toLowerCase())),
  ).length
}

async function setEnabled(w, enabled) {
  try {
    await api(`/watches/${w.id}`, { method: 'PUT', body: { ...w, id: undefined, enabled } })
    await loadAll()
  } catch (e) {
    toast(e.message, 'warn')
  }
}

async function remove(w) {
  if (!(await ask(`删除关注规则「${w.name}」？`, '删除后这些商品补货不再提醒。'))) return
  await api(`/watches/${w.id}`, { method: 'DELETE' }).catch((e) => toast(e.message, 'warn'))
  await loadAll()
}
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>关注规则<span v-if="state.watches.length" class="count">{{ state.watches.length }}</span></h1>
        <p class="muted">商品从「不满足」变成「有货且满足规则」时提醒一次。改了规则会重新判断。</p>
      </div>
      <button class="btn primary" type="button" :disabled="!state.sites.length" @click="editing = {}">
        <Icon name="plus" :size="16" />添加关注
      </button>
    </header>

    <EmptyState
      v-if="!state.watches.length"
      title="还没有关注规则"
      text="规则决定哪些补货值得提醒你。没有规则时，补货只记在「记录」里，不会推送。"
      :points="[
        { title: '选商品', text: '指定几款，或用名称关键字匹配，留空就是整站。' },
        { title: '设条件', text: '价格上限、币种、付款周期，不满足的补货不提醒。' },
        { title: '只提醒一次', text: '从「不满足」变成「有货且满足」时推送，不会刷屏。' },
      ]"
    >
      <template #action>
        <a v-if="!state.sites.length" class="btn" href="#/sites">规则要挂在站点上，先去添加站点</a>
      </template>
      <template #art>
        <div class="mock">
          <div class="mock-line"><i class="mock-dot on" /><b class="grow">香港 2C2G 补货</b><b class="num">2</b></div>
          <div class="mock-line"><span class="mock-chip">≤ 50 CNY</span><span class="mock-chip">月付</span><span class="label grow">款现在有货</span></div>
        </div>
        <div class="mock">
          <div class="mock-line"><i class="mock-dot" /><b class="grow">洛杉矶任意套餐</b><b class="num">0</b></div>
          <div class="mock-line"><span class="mock-chip">整站</span><span class="mock-chip">年付</span><span class="label grow">款现在有货</span></div>
        </div>
      </template>
    </EmptyState>

    <ul class="card rows list" v-if="state.watches.length">
      <li v-for="w in state.watches" :key="w.id" class="row watch" :class="{ off: !w.enabled }">
        <Toggle :model-value="w.enabled" :label="`${w.name} 启用`" @update:model-value="setEnabled(w, $event)" />
        <div class="grow">
          <h2 class="ellipsis">{{ w.name }}</h2>
          <p class="label ellipsis">{{ siteOf(w.site_id)?.name || '已删除站点' }}</p>
          <p class="cond">
            <span v-for="c in conditions(w)" :key="c">{{ c }}</span>
            <span v-if="w.auto_order" class="order">自动锁单 · 最多 {{ w.max_orders }} 次</span>
          </p>
        </div>
        <div class="now">
          <b class="num">{{ hits(w) }}</b>
          <span class="label">款现在有货</span>
        </div>
        <div class="actions">
          <button class="btn" type="button" @click="editing = w">编辑</button>
          <button class="btn danger" type="button" @click="remove(w)">删除</button>
        </div>
      </li>
    </ul>

    <WatchEditor v-if="editing" :watch="editing.id ? editing : null" @close="editing = null" />
  </div>
</template>

<style scoped>
.list {
  padding-top: 8px;
  padding-bottom: 8px;
}
.watch {
  gap: 20px;
  padding: 16px 0;
}
.watch.off .grow,
.watch.off .now {
  opacity: 0.5;
}
.cond {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 0;
  margin-top: 6px;
  font-size: 13px;
  color: var(--ink-2);
}
.cond span + span::before {
  content: '·';
  margin: 0 8px;
  color: var(--ink-3);
}
.order {
  color: var(--ink);
  font-weight: 500;
}
.now {
  display: grid;
  justify-items: end;
  min-width: 84px;
}
.now b {
  font-size: 28px;
  font-weight: 600;
  line-height: 1.1;
  letter-spacing: -0.02em;
}
@media (max-width: 640px) {
  .watch {
    flex-wrap: wrap;
    gap: 12px;
  }
  .grow {
    flex-basis: calc(100% - 64px);
  }
  .now {
    justify-items: start;
  }
  .actions {
    margin-left: auto;
  }
}
</style>

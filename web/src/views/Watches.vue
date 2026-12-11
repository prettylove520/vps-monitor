<script setup>
import { ref } from 'vue'
import { api } from '../api'
import { loadAll, siteOf, state, toast } from '../store'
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
  if (!confirm(`删除关注规则「${w.name}」？`)) return
  await api(`/watches/${w.id}`, { method: 'DELETE' }).catch((e) => toast(e.message, 'warn'))
  await loadAll()
}
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>关注规则</h1>
        <p class="muted">商品从「不满足」变为「有货且满足规则」时提醒一次；规则修改后重新判断。</p>
      </div>
      <button class="btn primary" type="button" :disabled="!state.sites.length" @click="editing = {}">
        <Icon name="plus" :size="16" />添加关注
      </button>
    </header>

    <div v-if="!state.watches.length" class="card empty">
      <h3>还没有关注规则</h3>
      <p class="muted">没有规则时，补货只记录、不提醒。{{ state.sites.length ? '' : '请先添加站点。' }}</p>
    </div>

    <div class="list">
      <article v-for="w in state.watches" :key="w.id" class="card watch" :class="{ off: !w.enabled }">
        <Toggle :model-value="w.enabled" :label="`${w.name} 启用`" @update:model-value="setEnabled(w, $event)" />
        <div class="grow">
          <h2 class="ellipsis">{{ w.name }}</h2>
          <p class="label">{{ siteOf(w.site_id)?.name || '已删除站点' }}</p>
          <div class="tags">
            <span v-for="c in conditions(w)" :key="c" class="pill">{{ c }}</span>
            <span v-if="w.auto_order" class="pill dark">自动锁单 × {{ w.max_orders }}</span>
          </div>
        </div>
        <div class="now">
          <span class="num">{{ hits(w) }}</span>
          <span class="label">款现在有货</span>
        </div>
        <div class="actions">
          <button class="btn icon ghost" type="button" :aria-label="`编辑 ${w.name}`" @click="editing = w"><Icon name="edit" :size="16" /></button>
          <button class="btn icon ghost danger" type="button" :aria-label="`删除 ${w.name}`" @click="remove(w)"><Icon name="trash" :size="16" /></button>
        </div>
      </article>
    </div>

    <WatchEditor v-if="editing" :watch="editing.id ? editing : null" @close="editing = null" />
  </div>
</template>

<style scoped>
.list {
  display: grid;
  gap: 10px;
}
.watch {
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 16px 20px;
}
.watch.off .grow,
.watch.off .now {
  opacity: 0.55;
}
.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.pill.dark {
  background: var(--dark);
  color: #fff;
}
.now {
  display: grid;
  justify-items: end;
  min-width: 84px;
}
.now .num {
  font-size: 24px;
  font-weight: 600;
  line-height: 1.1;
}
.actions {
  display: flex;
}
@media (max-width: 640px) {
  .watch {
    flex-wrap: wrap;
    gap: 12px;
  }
  .grow {
    flex-basis: calc(100% - 60px);
  }
  .now {
    justify-items: start;
  }
  .actions {
    margin-left: auto;
  }
}
</style>

<script setup>
// One promise: which machine can be bought right now, and hear about a restock first.
// One hero: the rack. Everything else is either the restock board or a single line of text.
import { computed, ref } from 'vue'
import { state } from '../store'
import Board from '../components/Board.vue'
import Icon from '../components/Icon.vue'
import Rack from '../components/Rack.vue'
import SiteEditor from './SiteEditor.vue'

const adding = ref(false)
const DAY = 86400
const products = computed(() => state.sites.flatMap((s) => s.products))
const inStock = computed(() => products.value.filter((p) => p.stock === 'in_stock').length)
const week = computed(() => state.events.filter((e) => e.kind === 'restock' && e.created > state.now - 7 * DAY).length)
const troubled = computed(() => state.sites.filter((s) => s.enabled && ['error', 'blocked'].includes(s.status)).length)
const silent = computed(() => !state.channels.some((c) => c.enabled))
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <span class="tag">总览</span>
        <h1 class="hero">
          <b class="num">{{ inStock }}</b><span>款现在能买</span>
        </h1>
        <p class="muted">
          {{ state.sites.length }} 个站点 · <span class="num">{{ products.length }}</span> 款商品 · 近 7 天补货
          <span class="num">{{ week }}</span> 次
          <template v-if="troubled">
            · <a class="alert" href="#/sites">{{ troubled }} 个站点检查异常</a>
          </template>
        </p>
        <p v-if="silent" class="alert-line">
          还没有启用的通知渠道，补货时不会提醒你。<a class="btn" href="#/channels">添加渠道</a>
        </p>
      </div>
      <button class="btn primary" type="button" @click="adding = true"><Icon name="plus" :size="16" />添加站点</button>
    </header>

    <div class="layout">
      <Rack @add="adding = true" />
      <Board />
    </div>

    <SiteEditor v-if="adding" @close="adding = false" />
  </div>
</template>

<style scoped>
.hero {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 14px;
}
.hero b {
  font-size: clamp(44px, 7vw, 80px);
  line-height: 1;
  font-weight: 600;
  letter-spacing: -0.04em;
}
.hero span {
  font-size: clamp(20px, 2.4vw, 28px);
  letter-spacing: -0.01em;
}
.alert {
  color: var(--warn);
  text-underline-offset: 3px;
}
.alert-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0 14px;
  color: var(--warn);
}
.layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: var(--gap);
  align-items: start;
}
@media (max-width: 1280px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

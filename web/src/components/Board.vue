<script setup>
// Restocks as a departures board. A restock that arrives while the page is open flips in letter by letter.
import { computed } from 'vue'
import { state } from '../store'
import Flap from './Flap.vue'

const DAY = 86400
const restocks = computed(() => state.events.filter((e) => e.kind === 'restock'))
const rows = computed(() => restocks.value.slice(0, 8))
const siteName = (id) => state.sites.find((s) => s.id === id)?.name || '已删除站点'

const pad = (n) => String(n).padStart(2, '0')
function clock(t) {
  const d = new Date(t * 1000)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}
function day(t) {
  const d = new Date(t * 1000)
  const today = new Date()
  if (d.toDateString() === today.toDateString()) return '今天'
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())}`
}
const amount = (p) => {
  const first = p.prices?.[0]
  return first ? `${first.amount} ${first.currency}` : ''
}

// 30 days of restocks as a tick scale: one tick per day, height by count.
const days = computed(() => {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  const today = start.getTime() / 1000
  const ticks = Array.from({ length: 30 }, (_, i) => ({ t: today - (29 - i) * DAY, n: 0 }))
  for (const e of restocks.value) {
    const i = 29 - Math.floor((today + DAY - 1 - e.created) / DAY)
    if (i >= 0 && i < 30) ticks[i].n++
  }
  const max = Math.max(1, ...ticks.map((b) => b.n))
  return { ticks, max, total: ticks.reduce((a, b) => a + b.n, 0) }
})
</script>

<template>
  <section class="card board" aria-labelledby="board-title">
    <div class="card-head">
      <h2 id="board-title">补货</h2>
      <a class="btn quiet" href="#/history">全部记录</a>
    </div>

    <ol v-if="rows.length" class="rows departures">
      <li v-for="(e, i) in rows" :key="e.id" class="row">
        <span class="when">
          <Flap :text="clock(e.created)" :flip="state.fresh.has(e.id)" />
          <span class="tag">{{ day(e.created) }}</span>
        </span>
        <i class="led" :class="{ in_stock: i === 0 }" :aria-label="i === 0 ? '最新' : undefined" />
        <span class="grow">
          <span class="what ellipsis">{{ e.product.name }}</span>
          <span class="label ellipsis">{{ siteName(e.site_id) }}</span>
        </span>
        <span class="mono price">{{ amount(e.product) }}</span>
      </li>
    </ol>
    <p v-else class="muted none">还没有补货。第一次检查只记下现状，之后每次补货都会在这里翻出一行。</p>

    <figure class="scale">
      <div class="ticks" role="img" :aria-label="`近 30 天共补货 ${days.total} 次`">
        <span
          v-for="(b, i) in days.ticks"
          :key="b.t"
          :class="{ has: b.n, today: i === 29 }"
          :style="{ transform: `scaleY(${b.n ? 0.25 + (b.n / days.max) * 0.75 : 0.12})` }"
          :title="`${new Date(b.t * 1000).toLocaleDateString('zh-CN')}：${b.n} 次`"
        />
      </div>
      <figcaption class="tag">
        <span>30 天前</span><span>近 30 天 {{ days.total }} 次</span><span>今天</span>
      </figcaption>
    </figure>
  </section>
</template>

<style scoped>
.board {
  display: flex;
  flex-direction: column;
}
.departures .row {
  gap: 14px;
}
.when {
  display: grid;
  justify-items: start;
  gap: 4px;
  width: 92px;
  flex: none;
}
.what,
.grow .label {
  display: block;
}
.what {
  font-weight: 500;
}
.price {
  font-size: 12px;
  color: var(--ink-2);
  white-space: nowrap;
}
.none {
  max-width: 40ch;
  padding: 8px 0 24px;
}
.scale {
  margin: auto 0 0;
  padding-top: 20px;
}
.ticks {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  height: 48px;
}
.ticks span {
  flex: 1;
  height: 100%;
  border-radius: 2px;
  background: var(--well-2);
  transform-origin: bottom;
}
.ticks span.has {
  background: var(--ink);
}
.ticks span.today {
  outline: 1px solid var(--ink-3);
  outline-offset: 2px;
}
figcaption {
  display: flex;
  justify-content: space-between;
  margin-top: 8px;
}
@media (max-width: 640px) {
  .price {
    display: none;
  }
  .when {
    width: 84px;
  }
}
</style>

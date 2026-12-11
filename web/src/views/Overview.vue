<script setup>
import { computed, ref } from 'vue'
import { state, watchedKeys } from '../store'
import { CHANGE, STOCK, ago, price } from '../format'
import Icon from '../components/Icon.vue'
import SiteEditor from './SiteEditor.vue'

const adding = ref(false)
const DAY = 86400

// The stock wall: every product of every site, in-stock first. This is the one thing the page is for.
const wall = computed(() =>
  state.sites
    .filter((s) => s.products.length)
    .map((site) => {
      const { keys, all } = watchedKeys(site.id)
      const order = { in_stock: 0, unknown: 1, out_of_stock: 2 }
      const products = [...site.products]
        .sort((a, b) => order[a.stock] - order[b.stock] || a.name.localeCompare(b.name))
        .map((p) => ({ ...p, watched: all || keys.has(p.key) }))
      return { site, products, inStock: products.filter((p) => p.stock === 'in_stock').length }
    }),
)
const totals = computed(() => {
  const products = state.sites.flatMap((s) => s.products)
  return { products: products.length, inStock: products.filter((p) => p.stock === 'in_stock').length }
})
const restocks = computed(() => state.events.filter((e) => e.kind === 'restock'))
const week = computed(() => restocks.value.filter((e) => e.created > state.now - 7 * DAY).length)
const siteName = (id) => state.sites.find((s) => s.id === id)?.name || '已删除站点'

const health = computed(() => {
  const count = { ok: 0, pending: 0, error: 0, blocked: 0, paused: 0 }
  for (const s of state.sites) count[s.enabled ? s.status : 'paused']++
  return count
})
const troubled = computed(() => state.sites.filter((s) => s.enabled && ['error', 'blocked'].includes(s.status)))

// 30 days of restocks, one bar per day; today and the busiest day carry the accent.
const days = computed(() => {
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  const today = start.getTime() / 1000
  const bars = Array.from({ length: 30 }, (_, i) => ({ t: today - (29 - i) * DAY, n: 0 }))
  for (const e of restocks.value) {
    const i = 29 - Math.floor((today + DAY - 1 - e.created) / DAY)
    if (i >= 0 && i < 30) bars[i].n++
  }
  const max = Math.max(1, ...bars.map((b) => b.n))
  return { bars, max, total: bars.reduce((a, b) => a + b.n, 0) }
})

const delivery = computed(() => {
  const c = { sent: 0, failed: 0, expired: 0, pending: 0 }
  for (const r of state.outbox) c[r.status] = (c[r.status] || 0) + 1
  return c
})
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>
          <span class="num">{{ totals.inStock }}</span> 款有货
        </h1>
        <p class="muted">
          共监控 {{ state.sites.length }} 个站点、<span class="num">{{ totals.products }}</span> 款商品，近 7 天补货
          <span class="num">{{ week }}</span> 次
        </p>
      </div>
      <button class="btn primary" type="button" @click="adding = true"><Icon name="plus" :size="16" />添加站点</button>
    </header>

    <div class="bento">
      <section class="card wall" aria-labelledby="wall-title">
        <div class="card-head">
          <h2 id="wall-title">库存墙</h2>
          <span class="label">绿色为当前有货 · 书签为已关注</span>
        </div>
        <div v-if="!wall.length" class="empty">
          <h3>还没有商品</h3>
          <p class="muted">添加一个站点，预览能读到的商品后保存，库存会出现在这里。</p>
          <button class="btn primary" type="button" @click="adding = true">添加第一个站点</button>
        </div>
        <div v-for="g in wall" :key="g.site.id" class="shelf">
          <a class="shelf-head" :href="`#/sites/${g.site.id}`">
            <h3>{{ g.site.name }}</h3>
            <span class="label num">{{ g.inStock }} / {{ g.products.length }} 有货</span>
          </a>
          <ul class="tiles">
            <li v-for="p in g.products" :key="p.key" class="tile" :class="p.stock">
              <div class="tile-top">
                <span class="name" :title="p.name">{{ p.name }}</span>
                <svg v-if="p.watched" class="mark" width="14" height="14" viewBox="0 0 24 24" aria-label="已关注">
                  <path d="M6 3h12v18l-6-4-6 4z" fill="currentColor" />
                </svg>
              </div>
              <div class="tile-foot">
                <span class="stock">{{ STOCK[p.stock] }}<template v-if="p.quantity"> · {{ p.quantity }}</template></span>
                <span class="num muted">{{ price(p) }}</span>
              </div>
            </li>
          </ul>
        </div>
      </section>

      <section class="card dark feed" aria-labelledby="feed-title">
        <h2 id="feed-title" class="label">最近补货</h2>
        <p class="big num">{{ week }}</p>
        <p class="muted">次，过去 7 天</p>
        <ol class="ticker">
          <li v-for="e in restocks.slice(0, 6)" :key="e.id">
            <i />
            <div class="grow">
              <p class="ellipsis">{{ e.product.name }}</p>
              <p class="label">{{ siteName(e.site_id) }} · {{ ago(e.created, state.now) }}</p>
            </div>
          </li>
          <li v-if="!restocks.length" class="label">还没有补货记录。首次检查只建立基线，之后的变化会出现在这里。</li>
        </ol>
      </section>

      <section class="card health" aria-labelledby="health-title">
        <div class="card-head">
          <h2 id="health-title">站点状态</h2>
          <a class="label" href="#/sites">全部</a>
        </div>
        <dl class="counts">
          <div><dt class="label">正常</dt><dd class="num">{{ health.ok }}</dd></div>
          <div><dt class="label">异常</dt><dd class="num" :class="{ warn: health.error }">{{ health.error }}</dd></div>
          <div><dt class="label">受限</dt><dd class="num" :class="{ bad: health.blocked }">{{ health.blocked }}</dd></div>
          <div><dt class="label">暂停</dt><dd class="num">{{ health.paused }}</dd></div>
        </dl>
        <a v-for="s in troubled.slice(0, 3)" :key="s.id" class="trouble" :href="`#/sites/${s.id}`">
          <b>{{ s.name }}</b>
          <span class="muted ellipsis">{{ s.last_error }}</span>
        </a>
      </section>

      <section class="card freq" aria-labelledby="freq-title">
        <div class="card-head">
          <h2 id="freq-title">近 30 天补货</h2>
          <span class="label num">共 {{ days.total }} 次</span>
        </div>
        <div class="bars" role="img" :aria-label="`近 30 天共补货 ${days.total} 次`">
          <span
            v-for="(b, i) in days.bars"
            :key="b.t"
            :class="{ hot: b.n && (b.n === days.max || i === 29) }"
            :style="{ height: `${8 + (b.n / days.max) * 92}%` }"
            :title="`${new Date(b.t * 1000).toLocaleDateString('zh-CN')}：${b.n} 次`"
          />
        </div>
        <div class="axis label"><span>30 天前</span><span>今天</span></div>
      </section>

      <section class="card notify" aria-labelledby="notify-title">
        <div class="card-head">
          <h2 id="notify-title">通知</h2>
          <a class="label" href="#/channels">管理</a>
        </div>
        <template v-if="state.channels.length">
          <p>
            <span class="num">{{ state.channels.filter((c) => c.enabled).length }}</span> 个渠道启用
          </p>
          <p class="label">
            最近 {{ state.outbox.length }} 条：送达 {{ delivery.sent }} · 失败 {{ delivery.failed }} · 过期 {{ delivery.expired }}
          </p>
        </template>
        <template v-else>
          <p class="warn-text">还没有通知渠道，补货时不会提醒你。</p>
          <a class="btn small" href="#/channels">添加渠道</a>
        </template>
      </section>
    </div>

    <SiteEditor v-if="adding" @close="adding = false" />
  </div>
</template>

<style scoped>
.bento {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  grid-auto-flow: dense;
  gap: var(--gap);
}
.wall {
  grid-column: span 3;
  grid-row: span 3;
}
.feed {
  grid-row: span 2;
}
.freq {
  grid-column: span 3;
}
.shelf + .shelf {
  margin-top: 20px;
}
.shelf-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
  text-decoration: none;
}
.shelf-head:hover h3 {
  text-decoration: underline;
}
.tiles {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.tile {
  display: grid;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 18px;
  background: var(--well);
  transition: transform var(--dur) var(--ease);
}
.tile.in_stock {
  background: var(--accent);
  color: #0b2a12;
  box-shadow: 0 6px 18px rgba(61, 196, 90, 0.25);
}
.tile.in_stock .muted {
  color: #24502c;
}
.tile.unknown {
  background: repeating-linear-gradient(135deg, var(--well) 0 8px, var(--bg-deep) 8px 9px);
}
.tile-top,
.tile-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.name {
  overflow: hidden;
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mark {
  flex: none;
  color: var(--ink);
}
.stock {
  font-size: 12px;
  font-weight: 600;
}
.tile.out_of_stock .stock {
  color: var(--ink-2);
  font-weight: 500;
}
.tile-foot .num {
  font-size: 12px;
}
.big {
  margin-top: 12px;
  font-size: 56px;
  line-height: 1;
  font-weight: 600;
  letter-spacing: -0.03em;
}
.ticker {
  display: grid;
  gap: 12px;
  margin: 24px 0 0;
  padding: 0;
  list-style: none;
}
.ticker li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
}
.ticker i {
  flex: none;
  width: 8px;
  height: 8px;
  margin-top: 7px;
  border-radius: 50%;
  background: var(--accent-2);
}
.counts {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  margin: 0 0 12px;
}
.counts div {
  padding: 8px 0;
}
.counts dd {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
}
.counts .warn {
  color: var(--warn);
}
.counts .bad {
  color: var(--danger);
}
.trouble {
  display: grid;
  padding: 8px 12px;
  border-radius: 14px;
  background: var(--well);
  font-size: 13px;
  text-decoration: none;
}
.trouble + .trouble {
  margin-top: 6px;
}
.bars {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  height: 96px;
}
.bars span {
  flex: 1;
  border-radius: 4px;
  background: var(--bg-deep);
}
.bars span.hot {
  background: var(--accent);
}
.axis {
  display: flex;
  justify-content: space-between;
  margin-top: 8px;
}
.notify p + p {
  margin-top: 4px;
}
.warn-text {
  margin-bottom: 12px;
  color: var(--warn);
}

@media (max-width: 1180px) {
  .bento {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .wall {
    grid-column: span 2;
    grid-row: auto;
  }
  .feed {
    grid-row: span 2;
  }
  .freq {
    grid-column: span 2;
  }
}
@media (max-width: 640px) {
  .bento {
    grid-template-columns: minmax(0, 1fr);
  }
  .wall,
  .freq {
    grid-column: auto;
  }
  .feed {
    grid-row: auto;
  }
  .tiles {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

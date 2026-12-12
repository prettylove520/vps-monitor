<script setup>
// One promise: which machine can be bought right now, and hear about a restock first.
// With sites: the rack is the hero, the restock board beside it. Without: one card with the three steps to start.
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
const unwatched = computed(() => state.sites.length && !state.watches.some((w) => w.enabled))

// A faded example rack under the start card, so an empty dashboard still shows what it is for.
const SAMPLE = computed(() => {
  const t = state.now
  const site = (id, name, url, interval, products, extra = {}) => ({
    id, name, interval, enabled: true, status: 'ok', options: { base_url: url },
    last_check: t - interval / 3, next_check: t + (interval * 2) / 3, products, ...extra,
  })
  const p = (key, name, stock, amount, quantity = 0) => ({ key, name, stock, quantity, prices: [{ amount, currency: 'CNY' }] })
  return [
    site(-1, '香港 CN2', 'https://hk.example.com', 60, [
      p('a', 'HK Lite 1C1G', 'in_stock', '29.00', 3),
      p('b', 'HK Pro 2C2G', 'out_of_stock', '59.00'),
    ]),
    site(-2, '洛杉矶 9929', 'https://lax.example.com', 30, [
      p('c', 'LAX Mini', 'in_stock', '19.00', 12),
      p('d', 'LAX Std 2C2G', 'out_of_stock', '45.00'),
      p('e', 'LAX Max 4C8G', 'unknown', '99.00'),
    ]),
    site(-3, '东京 IIJ', 'https://tyo.example.com', 300, [p('f', 'TYO Basic', 'out_of_stock', '35.00')], { enabled: false }),
  ]
})

const steps = computed(() => [
  { title: '添加一个商店', text: '填商家系统和地址，先预览能读到哪些商品，再保存。', done: state.sites.length > 0 },
  { title: '设一条关注规则', text: '选商品、价格上限；只在「没货 → 有货」时提醒一次。', done: state.watches.length > 0, href: '#/watches' },
  { title: '接上通知渠道', text: 'Telegram、Bark、Server 酱或 Webhook，先发一条测试。', done: !silent.value, href: '#/channels' },
])
</script>

<template>
  <div>
    <template v-if="!state.sites.length">
      <section class="start card" aria-labelledby="start-title">
        <div class="intro">
          <h1 id="start-title">先接上第一个商店</h1>
          <p class="muted">哪台机器现在能买，一眼看到；一补货，第一时间知道。三步就能开始。</p>
          <button class="btn primary" type="button" @click="adding = true"><Icon name="plus" :size="16" />添加站点</button>
        </div>
        <ol class="steps">
          <li v-for="(s, i) in steps" :key="s.title" :class="{ done: s.done }">
            <span class="no mono" aria-hidden="true">
              <Icon v-if="s.done" name="check" :size="14" /><template v-else>{{ i + 1 }}</template>
            </span>
            <div>
              <h2>
                <a v-if="s.href && !s.done" :href="s.href" class="plain">{{ s.title }}</a>
                <template v-else>{{ s.title }}</template>
                <span v-if="s.done" class="sr-only">（已完成）</span>
              </h2>
              <p class="muted">{{ s.done ? '已完成' : s.text }}</p>
            </div>
          </li>
        </ol>
      </section>
      <section class="preview" aria-hidden="true">
        <p class="tag">预览 · 加上站点后，总览会是这样（示例数据）</p>
        <Rack :sample="SAMPLE" />
      </section>
    </template>

    <template v-else>
      <header class="page-head">
        <div>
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
          <p v-else-if="unwatched" class="alert-line">
            还没有启用的关注规则，补货只记录、不提醒。<a class="btn" href="#/watches">添加关注</a>
          </p>
        </div>
        <button class="btn primary" type="button" @click="adding = true"><Icon name="plus" :size="16" />添加站点</button>
      </header>

      <div class="layout">
        <Rack @add="adding = true" />
        <Board />
      </div>
    </template>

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
  grid-template-columns: minmax(0, 1fr) 380px;
  gap: var(--gap);
  align-items: stretch; /* rack and board end on one line */
}

.start {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr);
  gap: 48px;
  align-items: center;
  max-width: 1120px;
  margin: clamp(0px, 6vh, 64px) auto 0;
  padding: 48px;
}
.preview {
  max-width: 1120px;
  margin: 32px auto 0;
  pointer-events: none;
  /* fades out downwards: a glimpse, not a second dashboard */
  -webkit-mask-image: linear-gradient(to bottom, #000 45%, transparent);
  mask-image: linear-gradient(to bottom, #000 45%, transparent);
}
.preview > .tag {
  margin: 0 0 12px 8px;
}
.intro {
  display: grid;
  gap: 14px;
  justify-items: start;
}
.intro p {
  max-width: 36ch;
  font-size: 15px;
}
.intro .btn.primary {
  margin-top: 10px;
}
.steps {
  display: grid;
  margin: 0;
  padding: 0;
  list-style: none;
}
.steps li {
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr);
  gap: 16px;
  padding: 18px 0;
  border-top: 1px solid var(--line);
}
.steps li:first-child {
  border-top: 0;
}
.no {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--well);
  font-size: 13px;
  font-weight: 600;
}
.done .no {
  background: var(--well-2);
  color: var(--ink);
}
.steps h2 {
  margin-bottom: 2px;
}
.done h2 {
  color: var(--ink-2);
}
.plain {
  text-decoration: underline;
  text-decoration-color: var(--line);
  text-underline-offset: 4px;
}
.plain:hover {
  text-decoration-color: currentColor;
}

@media (max-width: 1280px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 900px) {
  .start {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
    padding: 28px var(--pad);
  }
}
</style>

<script setup>
import { computed, reactive, ref } from 'vue'
import { api } from '../api'
import { EVENT_KIND } from '../format'
import { clean, initial } from '../schema'
import { ask, loadAll, state, toast } from '../store'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import SchemaForm from '../components/SchemaForm.vue'
import Toggle from '../components/Toggle.vue'

const results = ref({}) // id -> { ok, error } | 'busy'
const editor = ref(null) // { channel?, kind, name, config, events, enabled, replace }
const error = ref('')
const busy = ref(false)
const kinds = computed(() => state.channelKinds.filter((k) => k.kind !== 'memory'))
const kindOf = (kind) => state.channelKinds.find((k) => k.kind === kind)
// Delivery of the recent notifications, per channel.
const delivery = computed(() => {
  const by = {}
  for (const o of state.outbox) {
    const c = (by[o.channel_id] ||= { sent: 0, failed: 0, expired: 0, pending: 0 })
    c[o.status] = (c[o.status] || 0) + 1
  }
  return by
})

function open(channel = null) {
  const kind = channel?.kind || kinds.value[0]?.kind
  error.value = ''
  editor.value = reactive({
    channel,
    kind,
    name: channel?.name || kindOf(kind)?.label || '',
    config: initial(kindOf(kind).schema),
    events: new Set(channel?.events || []),
    enabled: channel?.enabled ?? true,
    replace: !channel,
  })
}
function pickKind(kind) {
  Object.assign(editor.value, { kind, name: kindOf(kind).label, config: initial(kindOf(kind).schema) })
}
function toggleEvent(e) {
  const next = new Set(editor.value.events)
  next.has(e) ? next.delete(e) : next.add(e)
  editor.value.events = next
}

async function save() {
  const e = editor.value
  busy.value = true
  error.value = ''
  const body = { kind: e.kind, name: e.name.trim(), events: [...e.events], enabled: e.enabled, config: e.replace ? clean(e.config) : null }
  try {
    if (e.channel) await api(`/channels/${e.channel.id}`, { method: 'PUT', body })
    else await api('/channels', { method: 'POST', body })
    await loadAll()
    editor.value = null
    toast('通知渠道已保存，可以点「测试」确认能收到')
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}

async function test(c) {
  results.value = { ...results.value, [c.id]: 'busy' }
  const r = await api(`/channels/${c.id}/test`, { method: 'POST' }).catch((e) => ({ ok: false, error: e.message }))
  results.value = { ...results.value, [c.id]: r }
}
async function testAll() {
  const busyAll = Object.fromEntries(state.channels.map((c) => [c.id, 'busy']))
  results.value = busyAll
  try {
    const list = await api('/channels/test-all', { method: 'POST' })
    results.value = Object.fromEntries(list.map((r) => [r.id, r]))
  } catch (e) {
    results.value = {}
    toast(e.message, 'warn')
  }
}
async function setEnabled(c, enabled) {
  await api(`/channels/${c.id}`, { method: 'PUT', body: { kind: c.kind, name: c.name, events: c.events, enabled, config: null } }).catch(
    (e) => toast(e.message, 'warn'),
  )
  await loadAll()
}
async function remove(c) {
  if (!(await ask(`删除通知渠道「${c.name}」？`, '已保存的密钥会一起删除。'))) return
  await api(`/channels/${c.id}`, { method: 'DELETE' }).catch((e) => toast(e.message, 'warn'))
  await loadAll()
}
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>通知渠道<span v-if="state.channels.length" class="count">{{ state.channels.length }}</span></h1>
        <p class="muted">密钥加密保存，页面不再显示。发送失败会自动重试；补货消息 30 分钟内没送达就放弃，免得过时。</p>
      </div>
      <div class="actions">
        <button class="btn" type="button" :disabled="!state.channels.length" @click="testAll">全部测试</button>
        <button class="btn primary" type="button" @click="open()"><Icon name="plus" :size="16" />添加渠道</button>
      </div>
    </header>

    <div v-if="!state.channels.length" class="card empty">
      <h2>还没有通知渠道</h2>
      <p class="muted">支持 Telegram、Bark（iPhone 紧急提醒）、Server 酱（微信）和 Webhook。</p>
    </div>

    <div class="grid">
      <article v-for="c in state.channels" :key="c.id" class="card channel" :class="{ off: !c.enabled }">
        <header class="top">
          <div class="grow">
            <h2 class="ellipsis">{{ c.name }}</h2>
            <p class="label">{{ kindOf(c.kind)?.label || c.kind }}</p>
          </div>
          <Toggle :model-value="c.enabled" :label="`${c.name} 启用`" @update:model-value="setEnabled(c, $event)" />
        </header>
        <dl class="facts">
          <div>
            <dt class="tag">接收</dt>
            <dd>{{ c.events.length ? c.events.map((e) => EVENT_KIND[e]).join('、') : '全部事件' }}</dd>
          </div>
          <div>
            <dt class="tag">最近投递</dt>
            <dd class="mono">
              <template v-if="delivery[c.id]">送达 {{ delivery[c.id].sent }} · 失败 {{ delivery[c.id].failed }} · 过期 {{ delivery[c.id].expired }}</template>
              <template v-else>—</template>
            </dd>
          </div>
        </dl>
        <p v-if="results[c.id] && results[c.id] !== 'busy'" class="result" :class="{ ok: results[c.id].ok }" role="status">
          <Icon :name="results[c.id].ok ? 'check' : 'x'" :size="14" />{{ results[c.id].ok ? '测试消息已送达' : results[c.id].error }}
        </p>
        <div class="actions">
          <button class="btn" type="button" :disabled="results[c.id] === 'busy'" @click="test(c)">
            <span v-if="results[c.id] === 'busy'" class="spin" />{{ results[c.id] === 'busy' ? '正在发送' : '发送测试' }}
          </button>
          <button class="btn" type="button" @click="open(c)">编辑</button>
          <button class="btn danger" type="button" @click="remove(c)">删除</button>
        </div>
      </article>
    </div>

    <Modal v-if="editor" :title="editor.channel ? `编辑：${editor.channel.name}` : '添加通知渠道'" @close="editor = null">
      <form id="channel-form" class="stack" @submit.prevent="save">
        <fieldset v-if="!editor.channel">
          <legend class="label">类型</legend>
          <div class="seg" role="radiogroup" aria-label="渠道类型">
            <label v-for="k in kinds" :key="k.kind" class="chip" :class="{ on: editor.kind === k.kind }">
              <input type="radio" name="kind" :checked="editor.kind === k.kind" @change="pickKind(k.kind)" />{{ k.label }}
            </label>
          </div>
        </fieldset>
        <label class="field">
          <span>名称<b class="req"> *</b></span>
          <input v-model="editor.name" class="input" required maxlength="60" />
        </label>
        <Toggle v-if="editor.channel" v-model="editor.replace">重新填写密钥和配置</Toggle>
        <SchemaForm v-if="editor.replace" :schema="kindOf(editor.kind).schema" :model="editor.config" />
        <fieldset>
          <legend class="label">接收哪些事件（不选表示全部）</legend>
          <div class="seg">
            <label v-for="(label, e) in EVENT_KIND" v-show="e !== 'test'" :key="e" class="chip" :class="{ on: editor.events.has(e) }">
              <input type="checkbox" :checked="editor.events.has(e)" @change="toggleEvent(e)" />{{ label }}
            </label>
          </div>
        </fieldset>
        <Toggle v-model="editor.enabled">启用</Toggle>
        <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      </form>
      <template #footer>
        <button class="btn" type="button" @click="editor = null">取消</button>
        <button class="btn primary" type="submit" form="channel-form" :disabled="busy">
          <span v-if="busy" class="spin" />保存
        </button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: var(--gap);
}
.channel {
  display: grid;
  gap: 16px;
  align-content: start;
}
.channel.off .facts,
.channel.off h2 {
  opacity: 0.5;
}
.top {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.facts {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 14px 16px;
  border-radius: var(--radius-ctl);
  background: var(--well);
}
.facts dd {
  margin: 2px 0 0;
  font-size: 13px;
}
.seg {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.result {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--danger);
}
.result.ok {
  color: var(--ink);
}
</style>

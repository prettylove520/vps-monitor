<script setup>
// Add or edit a site. Saving requires a successful preview of exactly the settings being saved.
import { computed, reactive, ref } from 'vue'
import { api } from '../api'
import { clean, initial } from '../schema'
import { STOCK, price } from '../format'
import { loadAll, providerOf, state, toast } from '../store'
import Modal from '../components/Modal.vue'
import SchemaForm from '../components/SchemaForm.vue'
import Toggle from '../components/Toggle.vue'

const props = defineProps({ site: { type: Object, default: null } })
const emit = defineEmits(['close', 'saved'])

const editing = !!props.site
const kind = ref(props.site?.provider || '')
const form = reactive({
  name: props.site?.name || '',
  interval: props.site?.interval || '',
  proxy: '',
  clearProxy: false,
  enabled: props.site?.enabled ?? true,
  options: props.site ? JSON.parse(JSON.stringify(props.site.options)) : {},
})
const preview = ref(null) // { signature, products }
const picked = ref(new Set())
const error = ref('')
const busy = ref('')

const provider = computed(() => providerOf(kind.value))
const choices = computed(() => state.providers.filter((p) => p.kind !== 'fake'))
function choose(p) {
  kind.value = p.kind
  form.options = initial(p.schema)
  preview.value = null
  detected.value = null
}

// Paste an address, let the server guess the system and fill the form; a confident guess is previewed at once.
const address = ref('')
const detected = ref(null) // { provider, confidence, reasons, hint }
async function detect() {
  busy.value = 'detect'
  error.value = ''
  try {
    const r = await api('/detect', { method: 'POST', body: { url: address.value.trim() } })
    const meta = providerOf(r.provider)
    if (!meta) throw new Error('识别结果不是可用的系统，请手动选择')
    kind.value = r.provider
    form.options = { ...initial(meta.schema), ...r.options }
    if (!form.name.trim()) form.name = r.name || ''
    preview.value = null
    detected.value = r
    busy.value = ''
    if (r.confidence === 'high') await runPreview()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = ''
  }
}
const CONFIDENCE = { high: '很可能是', medium: '可能是', low: '猜测是' }

const keepProxy = computed(() => editing && props.site.has_proxy && !form.proxy && !form.clearProxy)
const request = computed(() => ({
  provider: kind.value,
  options: clean(form.options),
  proxy: form.proxy.trim(),
  ...(keepProxy.value ? { site_id: props.site.id } : {}),
}))
const signature = computed(() => JSON.stringify(request.value))
const previewed = computed(() => preview.value?.signature === signature.value)

async function runPreview() {
  busy.value = 'preview'
  error.value = ''
  try {
    const r = await api('/preview', { method: 'POST', body: request.value })
    preview.value = { signature: signature.value, products: r.products }
    if (!editing) picked.value = new Set(r.products.filter((p) => p.stock !== 'unknown').map((p) => p.key))
  } catch (e) {
    preview.value = null
    error.value = e.message
  } finally {
    busy.value = ''
  }
}

function toggle(key) {
  const next = new Set(picked.value)
  next.has(key) ? next.delete(key) : next.add(key)
  picked.value = next
}

async function save() {
  busy.value = 'save'
  error.value = ''
  const body = {
    name: form.name.trim(),
    provider: kind.value,
    options: request.value.options,
    interval: form.interval === '' ? null : Number(form.interval),
    enabled: form.enabled,
    proxy: editing ? (form.clearProxy ? '' : form.proxy.trim() || null) : form.proxy.trim(),
  }
  try {
    const site = editing
      ? await api(`/sites/${props.site.id}`, { method: 'PUT', body })
      : await api('/sites', { method: 'POST', body })
    if (!editing && picked.value.size) {
      await api('/watches', {
        method: 'POST',
        body: { site_id: site.id, name: `${body.name} 补货`, product_keys: [...picked.value] },
      })
    }
    await loadAll()
    toast(editing ? '站点已更新，关注状态已重置' : `站点已添加${picked.value.size ? `，并关注了 ${picked.value.size} 款商品` : ''}`)
    emit('saved', site)
    emit('close')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = ''
  }
}
</script>

<template>
  <Modal :title="editing ? `编辑：${site.name}` : '添加站点'" wide @close="emit('close')">
    <div v-if="!kind" class="choices">
      <form class="detect" @submit.prevent="detect">
        <div class="field">
          <label for="detect-url">贴商店网址，自动识别</label>
          <span class="detect-row">
            <input
              id="detect-url"
              v-model="address"
              class="input"
              type="url"
              required
              inputmode="url"
              autocomplete="off"
              spellcheck="false"
              placeholder="https://商家网址/  或者购买页、下单链接"
            />
            <button class="btn primary" type="submit" :disabled="!!busy || !address.trim()">
              <span v-if="busy === 'detect'" class="spin" />{{ busy === 'detect' ? '识别中' : '识别' }}
            </button>
          </span>
          <small>会打开这个网址看一眼：认出系统后自动填好设置并预览，不会保存任何东西。</small>
        </div>
        <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      </form>
      <p class="muted or">或者自己选商家用的系统：</p>
      <button v-for="p in choices" :key="p.kind" type="button" class="choice" @click="choose(p)">
        <b>{{ p.label }}</b>
        <span class="muted">{{ p.description }}</span>
      </button>
    </div>

    <form v-else id="site-form" class="stack" @submit.prevent="previewed ? save() : runPreview()">
      <div class="form-grid">
        <label class="field">
          <span>名称<b class="req"> *</b></span>
          <input v-model="form.name" class="input" required maxlength="60" placeholder="如：VMISS 洛杉矶" />
        </label>
        <label class="field">
          <span>检查间隔（秒）</span>
          <input
            v-model="form.interval"
            class="input num"
            type="number"
            :min="provider?.min_interval"
            max="86400"
            :placeholder="`默认 ${provider?.default_interval}，最少 ${provider?.min_interval}`"
          />
        </label>
      </div>

      <div v-if="detected" class="detected" role="status">
        <p>
          <b>{{ CONFIDENCE[detected.confidence] }}「{{ provider?.label }}」</b>
          <span class="muted"> · {{ detected.reasons.join('；') }}</span>
        </p>
        <p v-if="detected.hint" class="muted">{{ detected.hint }}</p>
      </div>

      <div class="well section">
        <div class="section-head">
          <h3>{{ provider?.label }}</h3>
          <button v-if="!editing" type="button" class="btn" @click="(kind = ''), (detected = null)">换一种</button>
        </div>
        <SchemaForm v-if="provider" :schema="provider.schema" :model="form.options" />
      </div>

      <div class="form-grid">
        <label class="field wide">
          <span>出口代理（可选）</span>
          <input
            v-model="form.proxy"
            class="input"
            autocomplete="off"
            spellcheck="false"
            :placeholder="editing && site.has_proxy ? '已设置代理，留空保持不变' : 'socks5://用户:密码@主机:端口 或 http://主机:端口'"
          />
          <small>网站按 IP 拦截机房出口时使用，只对这个站点生效，加密保存。</small>
        </label>
        <Toggle v-if="editing && site.has_proxy" v-model="form.clearProxy">清除已保存的代理</Toggle>
        <Toggle v-model="form.enabled">保存后启用监控</Toggle>
      </div>

      <p v-if="error" class="error-box" role="alert">{{ error }}</p>

      <section v-if="preview" class="preview" aria-live="polite">
        <div class="section-head">
          <h3>读到 {{ preview.products.length }} 款商品</h3>
          <span v-if="!previewed" class="label">设置已改动，请重新预览</span>
          <span v-else-if="!editing" class="label">勾选的商品会自动建一条关注规则</span>
        </div>
        <ul class="rows">
          <li v-for="p in preview.products" :key="p.key" class="row">
            <label v-if="!editing" class="chip" :class="{ on: picked.has(p.key) }">
              <input type="checkbox" :checked="picked.has(p.key)" :aria-label="`关注 ${p.name}`" @change="toggle(p.key)" />
              {{ picked.has(p.key) ? '已关注' : '关注' }}
            </label>
            <i class="led" :class="p.stock" />
            <div class="grow">
              <p class="ellipsis">{{ p.name }}</p>
              <p class="tag ellipsis">{{ p.key }}<template v-if="p.note"> · {{ p.note }}</template></p>
            </div>
            <span class="mono muted small">{{ price(p) }}</span>
            <span class="stock">{{ STOCK[p.stock] }}</span>
          </li>
        </ul>
      </section>
    </form>

    <template v-if="kind" #footer>
      <span class="label hint">{{ previewed ? '预览通过，可以保存' : '保存前先预览，确认能读到商品' }}</span>
      <!-- one solid button at a time: preview until the exact settings have been read, then save -->
      <button class="btn" :class="{ primary: !previewed }" type="button" :disabled="!!busy" @click="runPreview">
        <span v-if="busy === 'preview'" class="spin" />{{ busy === 'preview' ? '正在读取' : previewed ? '重新预览' : '预览' }}
      </button>
      <button v-if="previewed" class="btn primary" type="submit" form="site-form" :disabled="!!busy || !form.name.trim()">
        <span v-if="busy === 'save'" class="spin" />保存
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.choices {
  display: grid;
  gap: 10px;
}
.detect {
  display: grid;
  gap: 10px;
  padding-bottom: 18px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--line);
}
.detect-row {
  display: flex;
  gap: 10px;
}
.detect-row .input {
  flex: 1;
  min-width: 0;
}
.or {
  margin: 4px 0 0;
}
.detected {
  display: grid;
  gap: 4px;
  padding: 12px 16px;
  border-left: 3px solid var(--ink);
  border-radius: 0 var(--radius-ctl) var(--radius-ctl) 0;
  background: var(--well);
}
.detected p {
  margin: 0;
}
.choice {
  display: grid;
  gap: 4px;
  padding: 16px 18px;
  border: 0;
  border-radius: var(--radius-ctl);
  background: var(--well);
  text-align: left;
  cursor: pointer;
  transition:
    background var(--dur) var(--ease),
    transform var(--dur) var(--ease);
}
.small {
  font-size: 12px;
}
.stock {
  min-width: 3em;
  font-size: 13px;
  text-align: right;
}
.choice:hover {
  background: var(--well-2);
}
.choice b {
  font-size: 15px;
}
.section {
  padding: 16px;
}
.section :deep(.input) {
  background: var(--card);
}
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.preview {
  padding-top: 4px;
}
.hint {
  margin-right: auto;
}
@media (max-width: 640px) {
  .hint {
    display: none;
  }
}
</style>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../api'
import { ago } from '../format'
import { ask, state, toast } from '../store'
import Modal from './Modal.vue'
import Toggle from './Toggle.vue'

const props = defineProps({ site: { type: Object, required: true }, watches: { type: Array, required: true } })

const account = ref(null)
const editing = ref(false)
const checking = ref(false)
const saving = ref(false)
const error = ref('')
const form = reactive({ username: '', password: '', cookies: '', accept_tos: false })
const test = reactive({ watch: 0, product: '', busy: false, result: null })

const configured = computed(() => account.value && account.value.configured !== false)
const ordering = computed(() => props.watches.filter((w) => w.auto_order))
const STATE = { unchecked: ['', '未验证'], ok: ['ok', '登录正常'], error: ['error', '登录失败'] }

async function load() {
  account.value = await api(`/sites/${props.site.id}/account`).catch(() => null)
}
onMounted(load)
watch(() => props.site.id, load)

function edit() {
  const a = configured.value ? account.value : {}
  Object.assign(form, { username: a.username || '', password: '', cookies: '', accept_tos: !!a.accept_tos })
  error.value = ''
  editing.value = true
}

async function save() {
  saving.value = true
  error.value = ''
  try {
    const body = { username: form.username.trim(), accept_tos: form.accept_tos }
    if (form.password || !configured.value) body.password = form.password
    if (form.cookies.trim()) body.cookies = form.cookies.trim()
    account.value = await api(`/sites/${props.site.id}/account`, { method: 'PUT', body })
    editing.value = false
    toast('商家账号已保存，正在验证登录')
    await check()
  } catch (e) {
    error.value = e.message
  } finally {
    saving.value = false
  }
}

async function check() {
  checking.value = true
  try {
    const r = await api(`/sites/${props.site.id}/account/check`, { method: 'POST' })
    account.value = r.account
    toast(r.ok ? '登录正常，会话已保存' : r.message, r.ok ? 'info' : 'warn')
  } catch (e) {
    toast(e.message, 'warn')
  } finally {
    checking.value = false
  }
}

async function remove() {
  if (!(await ask('删除商家账号？', '保存的密码和登录 Cookie 会一起删除，之后补货不会再自动锁单。'))) return
  await api(`/sites/${props.site.id}/account`, { method: 'DELETE' }).catch((e) => toast(e.message, 'warn'))
  await load()
}

function openTest() {
  test.watch = ordering.value[0]?.id || 0
  const inStock = props.site.products.find((p) => p.stock === 'in_stock')
  test.product = (inStock || props.site.products[0])?.key || ''
  test.result = null
}

async function runTest() {
  test.busy = true
  test.result = null
  try {
    test.result = await api(`/watches/${test.watch}/order-test`, { method: 'POST', body: { product_key: test.product } })
  } catch (e) {
    test.result = { ok: false, message: e.message }
  } finally {
    test.busy = false
  }
}
</script>

<template>
  <section class="card" aria-labelledby="a-title">
    <div class="card-head">
      <h2 id="a-title">锁单账号</h2>
      <button v-if="configured" class="btn" type="button" @click="edit">修改</button>
    </div>

    <div v-if="!configured" class="intro">
      <p>有货时用这个账号自动下单，停在<strong>未付款账单</strong>，付款由你自己完成。</p>
      <button class="btn" type="button" @click="edit">添加商家账号</button>
    </div>

    <template v-else>
      <dl class="facts">
        <dt>状态</dt>
        <dd>
          <span class="state" :class="STATE[account.status]?.[0]">{{ STATE[account.status]?.[1] }}</span>
          <span class="tag">验证于 {{ ago(account.checked, state.now) }}</span>
        </dd>
        <dt>账号</dt>
        <dd class="mono ellipsis">{{ account.username || '—' }}</dd>
        <dt>凭据</dt>
        <dd>{{ [account.has_password && '密码', account.has_cookies && '登录 Cookie'].filter(Boolean).join(' + ') }}</dd>
        <dt>服务条款</dt>
        <dd>{{ account.accept_tos ? '允许代为勾选' : '不代勾选' }}</dd>
      </dl>
      <p v-if="account.status === 'error' && account.last_error" class="error-box">{{ account.last_error }}</p>
      <div class="actions">
        <button class="btn" type="button" :disabled="checking" @click="check">
          <span v-if="checking" class="spin" />验证登录
        </button>
        <button class="btn" type="button" :disabled="!ordering.length || !site.products.length" @click="openTest">
          试运行
        </button>
        <button class="btn danger" type="button" @click="remove">删除</button>
      </div>
      <p v-if="!ordering.length" class="label">这个站点还没有开启「自动锁单」的关注规则。</p>
    </template>

    <Modal v-if="editing" title="商家账号" @close="editing = false">
      <form id="account-form" class="form" @submit.prevent="save">
        <p class="label">账号只用于锁单：加密保存在你的服务器上，不会发给商家以外的地址。登录页有人机验证或开启了两步验证时，请在浏览器登录后粘贴 Cookie。</p>
        <label class="field">
          <span>登录邮箱</span>
          <input v-model="form.username" class="input" autocomplete="off" maxlength="200" />
        </label>
        <label class="field">
          <span>密码</span>
          <input
            v-model="form.password"
            class="input"
            type="password"
            autocomplete="new-password"
            maxlength="300"
            :placeholder="configured && account.has_password ? '已保存，留空不修改' : ''"
          />
        </label>
        <label class="field">
          <span>登录 Cookie（可选）</span>
          <textarea
            v-model="form.cookies"
            class="input mono"
            rows="3"
            maxlength="8000"
            :placeholder="configured && account.has_cookies ? '已保存，留空不修改' : 'WHMCSxxxx=...; 其他=...'"
          />
        </label>
        <Toggle v-model="form.accept_tos">商家要求时，允许代为勾选「我已阅读服务条款」</Toggle>
        <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      </form>
      <template #footer>
        <button class="btn" type="button" @click="editing = false">取消</button>
        <button class="btn primary" type="submit" form="account-form" :disabled="saving">
          <span v-if="saving" class="spin" />保存并验证
        </button>
      </template>
    </Modal>

    <Modal v-if="test.watch" title="试运行锁单" @close="test.watch = 0">
      <div class="form">
        <p class="label">登录、加入购物车、用优惠码、核对价格上限，然后清空购物车。不会提交订单。</p>
        <label class="field">
          <span>关注规则</span>
          <select v-model="test.watch" class="input">
            <option v-for="w in ordering" :key="w.id" :value="w.id">{{ w.name }}</option>
          </select>
        </label>
        <label class="field">
          <span>商品</span>
          <select v-model="test.product" class="input">
            <option v-for="p in site.products" :key="p.key" :value="p.key">{{ p.name }}</option>
          </select>
        </label>
        <p v-if="test.result" :class="test.result.ok ? 'ok-box' : 'error-box'" role="status">{{ test.result.message }}</p>
      </div>
      <template #footer>
        <button class="btn" type="button" @click="test.watch = 0">关闭</button>
        <button class="btn primary" type="button" :disabled="test.busy || !test.product" @click="runTest">
          <span v-if="test.busy" class="spin" />开始试运行
        </button>
      </template>
    </Modal>
  </section>
</template>

<style scoped>
.intro {
  display: grid;
  gap: 12px;
  justify-items: start;
}
.intro p {
  margin: 0;
  color: var(--ink-2);
}
.intro strong {
  color: var(--ink);
  font-weight: 600;
}
.facts {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px 20px;
  margin: 0 0 16px;
}
.facts dt {
  color: var(--ink-2);
  font-size: 13px;
}
.facts dd {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  margin: 0;
  min-width: 0;
}
.form {
  display: grid;
  gap: 16px;
}
textarea.input {
  height: auto;
  padding-top: 10px;
  padding-bottom: 10px;
  resize: vertical;
  font-size: 12px;
}
.ok-box {
  margin: 0;
  padding: 12px 14px;
  border-radius: var(--radius-ctl);
  background: var(--well);
  color: var(--ink);
}
</style>

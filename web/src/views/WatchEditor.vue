<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../api'
import { STOCK } from '../format'
import { loadAll, providerOf, state, toast } from '../store'
import Modal from '../components/Modal.vue'
import Toggle from '../components/Toggle.vue'

const props = defineProps({ watch: { type: Object, default: null }, presetSite: { type: Number, default: null } })
const emit = defineEmits(['close'])
const w = props.watch
const form = reactive({
  site_id: w?.site_id ?? props.presetSite ?? state.sites[0]?.id ?? null,
  name: w?.name ?? '',
  product_keys: new Set(w?.product_keys ?? []),
  name_contains: w?.name_contains ?? '',
  max_price: w?.max_price ?? '',
  currency: w?.currency ?? '',
  cycle: w?.cycle ?? '',
  auto_order: w?.auto_order ?? false,
  coupon: w?.coupon ?? '',
  max_orders: w?.max_orders ?? 1,
  enabled: w?.enabled ?? true,
})
const error = ref('')
const busy = ref(false)

const site = computed(() => state.sites.find((s) => s.id === form.site_id))
const canOrder = computed(() => !!providerOf(site.value?.provider)?.can_order)
watch(
  () => form.site_id,
  (now, before) => {
    if (before !== undefined && now !== before) form.product_keys = new Set()
  },
)
watch(canOrder, (ok) => {
  if (!ok) form.auto_order = false
})

function toggle(key) {
  const next = new Set(form.product_keys)
  next.has(key) ? next.delete(key) : next.add(key)
  form.product_keys = next
}

async function save() {
  busy.value = true
  error.value = ''
  const body = {
    site_id: form.site_id,
    name: form.name.trim(),
    product_keys: [...form.product_keys],
    name_contains: form.name_contains.trim(),
    max_price: form.max_price === '' || form.max_price === null ? null : String(form.max_price),
    currency: form.currency.trim(),
    cycle: form.cycle.trim(),
    auto_order: form.auto_order,
    coupon: form.coupon.trim(),
    max_orders: Number(form.max_orders),
    enabled: form.enabled,
  }
  try {
    if (w) await api(`/watches/${w.id}`, { method: 'PUT', body })
    else await api('/watches', { method: 'POST', body })
    await loadAll()
    toast(w ? '关注规则已更新，会按新规则重新判断' : '关注规则已添加')
    emit('close')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Modal :title="w ? '编辑关注规则' : '添加关注规则'" wide @close="emit('close')">
    <p v-if="!state.sites.length" class="muted">请先添加站点。</p>
    <form v-else id="watch-form" class="stack" @submit.prevent="save">
      <div class="form-grid">
        <label class="field">
          <span>站点<b class="req"> *</b></span>
          <select v-model="form.site_id" class="input" required>
            <option v-for="s in state.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
          </select>
        </label>
        <label class="field">
          <span>规则名称<b class="req"> *</b></span>
          <input v-model="form.name" class="input" required maxlength="60" placeholder="如：洛杉矶 年付 ≤ 30" />
        </label>
      </div>

      <fieldset class="field">
        <legend class="label">商品（不选表示全部商品）</legend>
        <p v-if="!site?.products.length" class="label">该站点还没检查过，没有商品可选。可先用下面的名称关键字。</p>
        <div class="chips">
          <label v-for="p in site?.products || []" :key="p.key" class="chip" :class="{ on: form.product_keys.has(p.key) }">
            <input type="checkbox" :checked="form.product_keys.has(p.key)" @change="toggle(p.key)" />
            {{ p.name }}<span class="label">{{ STOCK[p.stock] }}</span>
          </label>
        </div>
      </fieldset>

      <div class="form-grid three">
        <label class="field">
          <span>名称包含</span>
          <input v-model="form.name_contains" class="input" maxlength="100" placeholder="如：Los Angeles" />
        </label>
        <label class="field">
          <span>价格上限</span>
          <input v-model="form.max_price" class="input num" type="number" min="0" step="0.01" placeholder="不限" />
        </label>
        <label class="field">
          <span>币种</span>
          <input v-model="form.currency" class="input" maxlength="8" placeholder="如 USD" />
        </label>
        <label class="field">
          <span>付款周期</span>
          <input v-model="form.cycle" class="input" maxlength="30" placeholder="如 annually" />
        </label>
        <label class="field">
          <span>优惠码</span>
          <input v-model="form.coupon" class="input" maxlength="60" />
        </label>
        <label class="field">
          <span>最多锁单次数</span>
          <input v-model="form.max_orders" class="input num" type="number" min="1" max="5" :disabled="!form.auto_order" />
        </label>
      </div>

      <div class="toggles">
        <Toggle v-model="form.auto_order" :disabled="!canOrder">
          有货时自动锁单（只生成未付款账单）
        </Toggle>
        <p v-if="!canOrder" class="label">该站点的商家类型暂不支持自动锁单。</p>
        <p v-else-if="form.auto_order" class="label">需要在站点详情页添加商家账号。价格上限会和购物车的应付金额比对，超过就不下单。</p>
        <Toggle v-model="form.enabled">启用这条规则</Toggle>
      </div>
      <p class="label">没有价格的商品不受价格上限限制，提醒里会注明「页面未提供价格」。</p>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
    </form>
    <template #footer>
      <button class="btn" type="button" @click="emit('close')">取消</button>
      <button class="btn primary" type="submit" form="watch-form" :disabled="busy || !form.name.trim() || !form.site_id">
        <span v-if="busy" class="spin" />保存
      </button>
    </template>
  </Modal>
</template>

<style scoped>
fieldset {
  margin: 0;
  padding: 0;
  border: 0;
}
legend {
  margin-bottom: 8px;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.chip .label {
  font-size: 11px;
}
.chip.on .label {
  color: inherit;
  opacity: 0.7;
}
.three {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
.toggles {
  display: grid;
  gap: 10px;
}
@media (max-width: 640px) {
  .three {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

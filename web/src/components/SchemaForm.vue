<script setup>
import { computed } from 'vue'
import { fieldsOf, initial } from '../schema'
import Toggle from './Toggle.vue'

const props = defineProps({
  schema: { type: Object, required: true },
  model: { type: Object, required: true },
  node: { type: Object, default: null },
  compact: Boolean,
})
const fields = computed(() => fieldsOf(props.schema, props.node || props.schema))
const lines = (v) => (Array.isArray(v) ? v.join('\n') : '')
const toLines = (text) =>
  text
    .split(/[\n,]/)
    .map((x) => x.trim())
    .filter(Boolean)
const typeOf = (f) => (/(^|_)(token|key)$/i.test(f.name) && f.kind === 'text' ? 'password' : f.kind === 'number' ? 'number' : 'text')
</script>

<template>
  <div class="form-grid" :class="{ compact }">
    <template v-for="f in fields" :key="f.name">
      <div v-if="f.kind === 'rows'" class="wide field">
        <span>{{ f.label }}<b v-if="f.required" class="req"> *</b></span>
        <div class="repeat">
          <div v-for="(row, i) in model[f.name]" :key="i" class="repeat-row">
            <SchemaForm :schema="schema" :node="f.items" :model="row" compact />
            <button
              type="button"
              class="btn icon ghost"
              :aria-label="`删除第 ${i + 1} 项`"
              :disabled="model[f.name].length <= (f.prop.minItems || 0)"
              @click="model[f.name].splice(i, 1)"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
            </button>
          </div>
          <button
            type="button"
            class="btn"
            :disabled="f.prop.maxItems && model[f.name].length >= f.prop.maxItems"
            @click="model[f.name].push(initial(schema, f.items))"
          >
            + 添加一项
          </button>
        </div>
        <small v-if="f.hint && f.hint !== f.label">{{ f.hint }}</small>
      </div>
      <div v-else-if="f.kind === 'bool'" class="field">
        <Toggle v-model="model[f.name]">{{ f.label }}</Toggle>
        <small v-if="f.hint && f.hint !== f.label">{{ f.hint }}</small>
      </div>
      <label v-else-if="f.kind === 'lines'" class="field wide">
        <span>{{ f.label }}<b v-if="f.required" class="req"> *</b></span>
        <textarea
          class="input"
          :aria-label="f.label"
          :value="lines(model[f.name])"
          placeholder="每行一个"
          @input="model[f.name] = toLines($event.target.value)"
        />
        <small v-if="f.hint && f.hint !== f.label">{{ f.hint }}</small>
      </label>
      <label v-else class="field" :class="{ wide: !compact && (f.prop.maxLength || 0) !== 8 && f.kind === 'text' && !/field|currency/.test(f.name) }">
        <span>{{ f.label }}<b v-if="f.required" class="req"> *</b></span>
        <input
          v-model="model[f.name]"
          :aria-label="f.label"
          class="input"
          :type="typeOf(f)"
          :required="f.required"
          :min="f.prop.minimum"
          :max="f.prop.maximum"
          :maxlength="f.prop.maxLength"
          :placeholder="f.prop.default !== undefined && f.prop.default !== '' ? `默认 ${f.prop.default}` : ''"
          :autocomplete="typeOf(f) === 'password' ? 'off' : undefined"
          spellcheck="false"
        />
        <small v-if="f.hint && f.hint !== f.label && !compact">{{ f.hint }}</small>
      </label>
    </template>
  </div>
</template>

<style scoped>
.compact {
  flex: 1;
}
.repeat {
  display: grid;
  gap: 10px;
  justify-items: start;
}
.repeat-row {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  width: 100%;
  padding: 12px;
  border-radius: var(--radius-ctl);
  background: var(--well);
}
.repeat-row :deep(.input) {
  background: var(--card);
}
</style>

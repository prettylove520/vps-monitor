<script setup>
defineProps({ modelValue: Boolean, label: { type: String, default: '' }, disabled: Boolean })
defineEmits(['update:modelValue'])
</script>

<template>
  <label class="toggle" :class="{ disabled }">
    <input
      type="checkbox"
      role="switch"
      :checked="modelValue"
      :disabled="disabled"
      :aria-label="label || undefined"
      @change="$emit('update:modelValue', $event.target.checked)"
    />
    <span class="track"><span class="knob" /></span>
    <span v-if="$slots.default"><slot /></span>
  </label>
</template>

<style scoped>
.toggle {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  font-size: 13px;
}
.toggle.disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
input {
  position: absolute;
  opacity: 0;
  width: 1px;
  height: 1px;
}
.track {
  position: relative;
  flex: none;
  width: 40px;
  height: 24px;
  border-radius: 999px;
  background: var(--bg-deep);
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.08);
  transition: background var(--dur) var(--ease);
}
.knob {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.2);
  transition: transform var(--dur) var(--ease);
}
input:checked + .track {
  background: var(--accent);
}
input:checked + .track .knob {
  transform: translateX(16px);
}
input:focus-visible + .track {
  outline: 2px solid var(--accent-1);
  outline-offset: 2px;
}
</style>

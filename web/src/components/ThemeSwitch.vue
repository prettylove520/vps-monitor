<script setup>
// Three-way theme switch: system / light / dark. Icons only; the names are in aria-label and title.
import { setTheme, theme } from '../theme'
import Icon from './Icon.vue'

const OPTIONS = [
  { value: 'auto', icon: 'monitor', label: '跟随系统' },
  { value: 'light', icon: 'sun', label: '浅色' },
  { value: 'dark', icon: 'moon', label: '深色' },
]
</script>

<template>
  <div class="switch" role="radiogroup" aria-label="外观">
    <button
      v-for="o in OPTIONS"
      :key="o.value"
      type="button"
      role="radio"
      :aria-checked="theme === o.value"
      :aria-label="o.label"
      :title="o.label"
      :class="{ on: theme === o.value }"
      @click="setTheme(o.value)"
    >
      <Icon :name="o.icon" :size="15" />
    </button>
  </div>
</template>

<style scoped>
.switch {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  border-radius: 999px;
  background: var(--well);
}
button {
  display: grid;
  place-items: center;
  width: 30px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--ink-2);
  cursor: pointer;
  transition:
    background var(--dur) var(--ease),
    color var(--dur) var(--ease);
}
button:hover {
  color: var(--ink);
}
button.on {
  background: var(--card);
  color: var(--ink);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.12);
}
button:focus-visible {
  outline: 2px solid var(--ink);
  outline-offset: 2px;
}
@media (max-width: 900px) {
  button {
    width: 40px;
    height: 38px;
  }
}
</style>

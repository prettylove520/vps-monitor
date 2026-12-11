<script setup>
// Fills up while a site waits for its next check: real time passing, not decoration. Uses currentColor.
import { computed } from 'vue'
const props = defineProps({ progress: { type: Number, default: 0 }, size: { type: Number, default: 28 } })
const R = 13
const C = 2 * Math.PI * R
const offset = computed(() => C * (1 - Math.min(1, Math.max(0, props.progress))))
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" class="ring" aria-hidden="true">
    <circle cx="16" cy="16" :r="R" class="track" />
    <circle cx="16" cy="16" :r="R" class="fill" :stroke-dasharray="C" :stroke-dashoffset="offset" transform="rotate(-90 16 16)" />
  </svg>
</template>

<style scoped>
.ring {
  flex: none;
}
.ring circle {
  fill: none;
  stroke-width: 3;
}
.track {
  stroke: currentColor;
  opacity: 0.15;
}
.fill {
  stroke: currentColor;
  stroke-linecap: round;
  transition: stroke-dashoffset 1s linear;
}
</style>

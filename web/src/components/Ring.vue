<script setup>
// Fills up while a site waits for its next check: time passing, made visible.
import { computed } from 'vue'
const props = defineProps({ progress: { type: Number, default: 0 }, size: { type: Number, default: 34 } })
const R = 13
const C = 2 * Math.PI * R
const offset = computed(() => C * (1 - Math.min(1, Math.max(0, props.progress))))
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" class="ring" aria-hidden="true">
    <defs>
      <linearGradient id="ring-lime" x1="0" x2="1">
        <stop offset="0" stop-color="#3DC45A" />
        <stop offset="1" stop-color="#B8E636" />
      </linearGradient>
    </defs>
    <circle cx="16" cy="16" :r="R" class="track" />
    <circle
      cx="16"
      cy="16"
      :r="R"
      class="fill"
      :stroke-dasharray="C"
      :stroke-dashoffset="offset"
      transform="rotate(-90 16 16)"
    />
  </svg>
</template>

<style scoped>
.ring circle {
  fill: none;
  stroke-width: 4;
}
.track {
  stroke: var(--well);
}
.fill {
  stroke: url(#ring-lime);
  stroke-linecap: round;
  transition: stroke-dashoffset 1s linear;
}
</style>

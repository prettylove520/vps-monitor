<script setup>
// Split-flap characters. Cells flip in one after another only when `flip` is set (a restock that just arrived).
import { computed } from 'vue'
const props = defineProps({ text: { type: String, required: true }, flip: Boolean })
const chars = computed(() => [...props.text])
</script>

<template>
  <span class="flap mono" :aria-label="text">
    <span
      v-for="(c, i) in chars"
      :key="i + c"
      class="cell"
      :class="{ sep: c === ':' || c === ' ', go: flip }"
      :style="flip ? { animationDelay: `${Math.min(i * 40, 600)}ms` } : null"
      aria-hidden="true"
      >{{ c }}</span
    >
  </span>
</template>

<style scoped>
.flap {
  display: inline-flex;
  gap: 2px;
}
.cell {
  position: relative;
  display: inline-grid;
  place-items: center;
  width: 1.35em;
  height: 1.8em;
  border-radius: 4px;
  background: var(--dark);
  color: var(--on-dark);
  font-size: 13px;
  font-weight: 500;
  line-height: 1;
}
/* the hinge line across the middle of every flap */
.cell::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  top: 50%;
  height: 1px;
  background: rgba(255, 255, 255, 0.12);
}
.cell.sep {
  width: 0.6em;
  background: none;
  color: var(--ink-2);
}
.cell.sep::after {
  display: none;
}
.go {
  animation: flip 360ms var(--ease) both;
  transform-origin: 50% 50%;
}
@keyframes flip {
  from {
    transform: perspective(200px) rotateX(-90deg);
    opacity: 0;
  }
  to {
    transform: none;
    opacity: 1;
  }
}
</style>

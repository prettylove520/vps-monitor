<script setup>
// A page with nothing in it yet: say what the page is for, what goes in it, the one way to start,
// and show a faded example of how it will look. The example is decoration (aria-hidden).
defineProps({
  title: { type: String, required: true },
  text: { type: String, default: '' },
  points: { type: Array, default: () => [] },
})
</script>

<template>
  <section class="card empty-state">
    <div class="copy">
      <h2>{{ title }}</h2>
      <p v-if="text" class="muted">{{ text }}</p>
      <ul v-if="points.length" class="points">
        <li v-for="p in points" :key="p.title">
          <b>{{ p.title }}</b>
          <span class="muted">{{ p.text }}</span>
        </li>
      </ul>
      <div v-if="$slots.action" class="action"><slot name="action" /></div>
    </div>
    <div v-if="$slots.art" class="art" aria-hidden="true" inert>
      <span class="tag">示例</span>
      <slot name="art" />
    </div>
  </section>
</template>

<style scoped>
.empty-state {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 40px;
  align-items: center;
  padding: 40px;
}
.copy {
  display: grid;
  gap: 12px;
  justify-items: start;
}
.copy > p {
  max-width: 40ch;
}
.points {
  display: grid;
  gap: 0;
  width: 100%;
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
}
.points li {
  display: grid;
  gap: 2px;
  padding: 12px 0;
  border-top: 1px solid var(--line);
}
.points b {
  font-weight: 500;
}
.action {
  margin-top: 8px;
}
.art {
  position: relative;
  display: grid;
  gap: 8px;
  padding: 20px;
  border-radius: var(--radius-card);
  background: var(--well);
  opacity: 0.85;
  user-select: none;
}
.art > .tag {
  position: absolute;
  top: -10px;
  right: 20px;
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--card);
  box-shadow: var(--shadow);
}
/* building blocks for the example, used from the slot */
:slotted(.mock) {
  display: grid;
  gap: 6px;
  padding: 14px 16px;
  border-radius: 16px;
  background: var(--card);
  box-shadow: var(--shadow);
}
:slotted(.mock-line) {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  white-space: nowrap;
}
:slotted(.mock-line .grow) {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
:slotted(.mock-dot) {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--ink-3);
}
:slotted(.mock-dot.on) {
  background: var(--accent);
}
:slotted(.mock-chip) {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--well);
  color: var(--ink-2);
  font-size: 12px;
}

@media (max-width: 900px) {
  .empty-state {
    grid-template-columns: minmax(0, 1fr);
    gap: 28px;
    padding: 28px var(--pad);
  }
}
</style>

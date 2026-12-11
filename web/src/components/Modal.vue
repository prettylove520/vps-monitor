<script setup>
import { nextTick, onMounted, ref } from 'vue'
const props = defineProps({ title: { type: String, required: true }, wide: Boolean })
const emit = defineEmits(['close'])
const dialog = ref(null)
onMounted(async () => {
  dialog.value.showModal()
  await nextTick()
  dialog.value.querySelector('input:not([type=hidden]),select,textarea')?.focus()
})
function onCancel(e) {
  e.preventDefault()
  emit('close')
}
</script>

<template>
  <dialog ref="dialog" class="modal" :class="{ wide: props.wide }" @cancel="onCancel" @click.self="emit('close')">
    <div class="panel">
      <header class="head">
        <h2>{{ title }}</h2>
        <button class="btn icon ghost" type="button" aria-label="关闭" @click="emit('close')">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
      </header>
      <div class="body"><slot /></div>
      <footer v-if="$slots.footer" class="foot"><slot name="footer" /></footer>
    </div>
  </dialog>
</template>

<style scoped>
.modal {
  width: min(560px, calc(100vw - 24px));
  max-height: calc(100dvh - 24px);
  padding: 0;
  border: 0;
  border-radius: var(--radius-panel);
  background: var(--card);
  color: var(--ink);
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.25);
  overflow: clip; /* hidden still lets focus() scroll the dialog itself */
  animation: rise var(--dur) var(--ease);
}
.modal[open] {
  display: flex;
  flex-direction: column;
}
.modal.wide {
  width: min(760px, calc(100vw - 24px));
}
.modal::backdrop {
  background: rgba(17, 17, 17, 0.32);
  backdrop-filter: blur(2px);
}
.panel {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}
.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20px 20px 8px 24px;
}
.body {
  flex: 1;
  min-height: 0;
  padding: 8px 24px 20px;
  overflow: auto;
}
.foot {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
  padding: 14px 20px;
  background: var(--well);
}
@keyframes rise {
  from {
    opacity: 0;
    transform: translateY(8px) scale(0.98);
  }
}
</style>

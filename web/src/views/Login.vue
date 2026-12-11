<script setup>
import { ref } from 'vue'
import { api } from '../api'

const emit = defineEmits(['done'])
const password = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  busy.value = true
  error.value = ''
  try {
    const r = await api('/login', { method: 'POST', body: { password: password.value } })
    password.value = ''
    emit('done', r.csrf)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login">
    <form class="card box" @submit.prevent="submit">
      <img src="/favicon.svg" width="40" height="40" alt="" />
      <div>
        <h1>VPS Watch</h1>
        <p class="muted">补货监控 · 管理员登录</p>
      </div>
      <label class="field">
        <span>管理员密码</span>
        <input v-model="password" class="input" type="password" autocomplete="current-password" required autofocus />
      </label>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      <button class="btn primary big" type="submit" :disabled="busy || !password">
        <span v-if="busy" class="spin" />{{ busy ? '正在登录' : '登录' }}
      </button>
    </form>
  </main>
</template>

<style scoped>
.login {
  display: grid;
  place-items: center;
  min-height: 100dvh;
  padding: 20px;
}
.box {
  display: grid;
  gap: 20px;
  width: min(380px, 100%);
  padding: 32px;
  border-radius: var(--radius-panel);
}
.big {
  min-height: 44px;
}
</style>

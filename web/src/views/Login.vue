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
    <div class="intro">
      <span class="tag">VPS Watch · v1</span>
      <h1>哪台机器现在能买，<br />一眼看到。</h1>
      <p class="muted">一补货，第一时间知道。</p>
    </div>
    <form class="card box" @submit.prevent="submit">
      <h2>管理员登录</h2>
      <label class="field">
        <span>密码</span>
        <input v-model="password" class="input" type="password" autocomplete="current-password" required autofocus />
      </label>
      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      <button class="btn primary" type="submit" :disabled="busy || !password">
        <span v-if="busy" class="spin" />{{ busy ? '正在登录' : '登录' }}
      </button>
    </form>
  </main>
</template>

<style scoped>
.login {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 380px);
  align-items: center;
  gap: 48px;
  max-width: 1080px;
  min-height: 100dvh;
  margin: 0 auto;
  padding: 32px;
}
.intro {
  display: grid;
  gap: 16px;
}
.intro h1 {
  font-size: clamp(36px, 5vw, 60px);
  line-height: 1.08;
  letter-spacing: -0.03em;
}
.intro p {
  font-size: 17px;
}
.box {
  display: grid;
  gap: 20px;
  padding: 32px;
  border-radius: var(--radius-panel);
}
.box .btn {
  justify-self: start;
}
@media (max-width: 760px) {
  .login {
    grid-template-columns: minmax(0, 1fr);
    align-content: center;
    gap: 32px;
    padding: 24px 16px;
  }
}
</style>

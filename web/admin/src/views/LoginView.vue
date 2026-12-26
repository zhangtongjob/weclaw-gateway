<script setup lang="ts">
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { authStore } from "../stores/auth";

const router = useRouter();
const route = useRoute();

const token = ref("");
const remember = ref(true);
const showPassword = ref(false);
const loading = ref(false);
const errorMsg = ref("");

async function handleSubmit() {
  const trimmed = token.value.trim();
  if (!trimmed) {
    errorMsg.value = "请输入管理员密钥";
    return;
  }
  errorMsg.value = "";
  loading.value = true;
  try {
    await authStore.login(trimmed, remember.value);
    const redirect = typeof route.query.redirect === "string" ? route.query.redirect : "/overview";
    await router.replace(redirect);
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : "登录失败，请重试";
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login-page">
    <aside class="login-brand-panel">
      <div class="brand-row">
        <span class="brand-mark" aria-hidden="true">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 2L2 7l10 5 10-5-10-5z" />
            <path d="M2 17l10 5 10-5" />
            <path d="M2 12l10 5 10-5" />
          </svg>
        </span>
        WeClaw Gateway
      </div>

      <div class="login-hero-copy">
        <h1>集中管控微信多租户计费与路由</h1>
        <p>统一管理扫码租户、预冻结点数账务、卡密库存以及 Webhook 与 OpenAI 兼容扩展通道。</p>
        <ul class="login-feature-list">
          <li>实时查看长轮询与错误码 -14 冷却状态</li>
          <li>可视化配置动态路由并立即热生效</li>
          <li>完整追踪预冻结结算、充值与异常冲正流水</li>
        </ul>
      </div>

      <div class="login-panel-foot">WeClaw Gateway Console v0.1</div>
    </aside>

    <main class="login-form-panel">
      <div class="login-card">
        <div class="brand-row mobile-brand">
          <span class="brand-mark" aria-hidden="true">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 2L2 7l10 5 10-5-10-5z" />
              <path d="M2 17l10 5 10-5" />
              <path d="M2 12l10 5 10-5" />
            </svg>
          </span>
          WeClaw Gateway
        </div>

        <h2>管理员登录</h2>
        <p class="login-sub">请输入部署环境变量中的 ADMIN_SECRET_TOKEN。</p>

        <div v-if="errorMsg" class="login-error" role="alert">{{ errorMsg }}</div>

        <form @submit.prevent="handleSubmit">
          <div class="field">
            <label for="admin-token-input">管理员密钥</label>
            <div class="pw-wrap">
              <input
                id="admin-token-input"
                v-model="token"
                :type="showPassword ? 'text' : 'password'"
                placeholder="输入 ADMIN_SECRET_TOKEN"
                autocomplete="current-password"
                autofocus
              />
              <button
                type="button"
                class="pw-toggle"
                :aria-label="showPassword ? '隐藏密钥' : '显示密钥'"
                @click="showPassword = !showPassword"
              >
                <svg v-if="!showPassword" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
                <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" />
                  <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" />
                  <line x1="1" y1="1" x2="23" y2="23" />
                </svg>
              </button>
            </div>
          </div>

          <label class="check-row">
            <input v-model="remember" type="checkbox" />
            记住登录状态（7 天）
          </label>

          <button type="submit" class="btn btn-primary btn-block" :disabled="loading">
            {{ loading ? "正在验证..." : "进入管理控制台" }}
          </button>
        </form>

        <div class="login-footer">
          <a href="/">返回扫码绑定页</a>
          <a href="/account.html">自助查账</a>
        </div>
      </div>
    </main>
  </div>
</template>

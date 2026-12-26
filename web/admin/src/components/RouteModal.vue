<script setup lang="ts">
import { reactive, ref, watch } from "vue";
import { upsertRoute } from "../api/client";
import { useToast } from "../composables/useToast";
import type { DynamicRouteItem, RouteType } from "../types/admin";

const props = defineProps<{
  open: boolean;
  routeItem: DynamicRouteItem | null;
}>();

const emit = defineEmits<{
  close: [];
  saved: [];
}>();

const toast = useToast();
const saving = ref(false);
const command = ref("");
const routeType = ref<RouteType>("webhook");
const enabled = ref(true);

const wh = reactive({
  endpoint: "",
  secret: "",
  timeout_seconds: 60,
  max_freeze_credits: 1,
  fixed_cost: 1,
  description: "",
});

const oai = reactive({
  base_url: "https://api.openai.com/v1",
  api_key: "",
  model: "gpt-4o-mini",
  max_tokens: 2000,
  credits_per_1k_tokens: 10,
  max_freeze_credits: 30,
  system_prompt: "你是一个专业、简洁的微信 AI 助手。",
  description: "",
});

watch(
  () => [props.open, props.routeItem],
  ([isOpen]) => {
    if (!isOpen) return;
    const item = props.routeItem;
    command.value = item ? item.command : "";
    enabled.value = item ? item.enabled : true;
    const cfg = item?.config_json ?? {};
    if (item && item.route_type === "openai") {
      routeType.value = "openai";
      oai.base_url = cfg.base_url || "https://api.openai.com/v1";
      oai.api_key = cfg.api_key || "";
      oai.model = cfg.model || "gpt-4o-mini";
      oai.max_tokens = cfg.max_tokens ?? 2000;
      oai.credits_per_1k_tokens = cfg.credits_per_1k_tokens ?? 10;
      oai.max_freeze_credits = cfg.max_freeze_credits ?? 30;
      oai.system_prompt = cfg.system_prompt || "";
      oai.description = cfg.description || "";
    } else {
      routeType.value = "webhook";
      wh.endpoint = cfg.endpoint || "";
      wh.secret = cfg.secret || "";
      wh.timeout_seconds = cfg.timeout_seconds ?? 60;
      wh.max_freeze_credits = cfg.max_freeze_credits ?? 1;
      wh.fixed_cost = cfg.fixed_cost ?? 1;
      wh.description = cfg.description || "";
    }
  }
);

async function submit() {
  const cmd = command.value.trim();
  if (!cmd) {
    toast.error("请输入指令名称");
    return;
  }
  const config_json =
    routeType.value === "webhook"
      ? {
          endpoint: wh.endpoint.trim(),
          secret: wh.secret.trim(),
          timeout_seconds: Number(wh.timeout_seconds) || 60,
          max_freeze_credits: Number(wh.max_freeze_credits) || 0,
          fixed_cost: Number(wh.fixed_cost) || 0,
          description: wh.description.trim(),
        }
      : {
          base_url: oai.base_url.trim(),
          api_key: oai.api_key.trim(),
          model: oai.model.trim(),
          max_tokens: Number(oai.max_tokens) || 2000,
          credits_per_1k_tokens: Number(oai.credits_per_1k_tokens) || 10,
          max_freeze_credits: Number(oai.max_freeze_credits) || 30,
          system_prompt: oai.system_prompt.trim(),
          description: oai.description.trim(),
        };

  saving.value = true;
  try {
    await upsertRoute({
      command: cmd,
      route_type: routeType.value,
      config_json,
      enabled: enabled.value,
    });
    toast.success(`路由 ${cmd} 已保存并生效`);
    emit("saved");
    emit("close");
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "保存路由失败");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div v-if="open" class="overlay" role="dialog" aria-modal="true" @click.self="emit('close')">
    <div class="modal wide">
      <div class="modal-head">
        <h3>{{ routeItem ? `编辑路由 ${routeItem.command}` : "新增动态路由" }}</h3>
        <button class="btn btn-ghost btn-sm" type="button" @click="emit('close')">关闭</button>
      </div>
      <form @submit.prevent="submit">
        <div class="modal-body">
          <div class="form-grid" style="margin-bottom:16px;">
            <div>
              <label for="rf-cmd">指令名称</label>
              <input id="rf-cmd" v-model="command" type="text" placeholder="如 /codex 或 *" :disabled="Boolean(routeItem)" required />
            </div>
            <div>
              <label>路由类型</label>
              <div class="segmented" style="width:100%;">
                <button type="button" :class="{ active: routeType === 'webhook' }" @click="routeType = 'webhook'">Webhook</button>
                <button type="button" :class="{ active: routeType === 'openai' }" @click="routeType = 'openai'">OpenAI 兼容</button>
              </div>
            </div>
          </div>

          <div v-if="routeType === 'webhook'" class="form-grid">
            <div class="full">
              <label for="rf-ep">Webhook Endpoint URL</label>
              <input id="rf-ep" v-model="wh.endpoint" type="text" placeholder="http://host.docker.internal:9001/webhook/codex" required />
            </div>
            <div class="full">
              <label for="rf-sec">HMAC 签名密钥（可选）</label>
              <input id="rf-sec" v-model="wh.secret" type="text" placeholder="留空表示不启用签名校验" />
            </div>
            <div>
              <label for="rf-to">超时秒数</label>
              <input id="rf-to" v-model.number="wh.timeout_seconds" type="number" min="1" max="1800" />
            </div>
            <div>
              <label for="rf-fr">预冻结点数</label>
              <input id="rf-fr" v-model.number="wh.max_freeze_credits" type="number" min="0" />
            </div>
            <div>
              <label for="rf-co">默认固定扣费</label>
              <input id="rf-co" v-model.number="wh.fixed_cost" type="number" min="0" />
            </div>
            <div>
              <label for="rf-de">说明</label>
              <input id="rf-de" v-model="wh.description" type="text" placeholder="显示在 /help 列表中" />
            </div>
          </div>

          <div v-else class="form-grid">
            <div class="full">
              <label for="rf-ob">Base URL</label>
              <input id="rf-ob" v-model="oai.base_url" type="text" required />
            </div>
            <div class="full">
              <label for="rf-ok">API Key</label>
              <input id="rf-ok" v-model="oai.api_key" type="text" placeholder="sk-..." />
            </div>
            <div>
              <label for="rf-om">模型名称</label>
              <input id="rf-om" v-model="oai.model" type="text" required />
            </div>
            <div>
              <label for="rf-mt">最大输出 Token</label>
              <input id="rf-mt" v-model.number="oai.max_tokens" type="number" min="64" />
            </div>
            <div>
              <label for="rf-rt">每千 Token 点数</label>
              <input id="rf-rt" v-model.number="oai.credits_per_1k_tokens" type="number" min="1" />
            </div>
            <div>
              <label for="rf-of">预冻结上限</label>
              <input id="rf-of" v-model.number="oai.max_freeze_credits" type="number" min="1" />
            </div>
            <div class="full">
              <label for="rf-sp">系统提示词</label>
              <textarea id="rf-sp" v-model="oai.system_prompt" />
            </div>
            <div class="full">
              <label for="rf-od">说明</label>
              <input id="rf-od" v-model="oai.description" type="text" />
            </div>
          </div>

          <label class="check-row" style="margin:16px 0 0;">
            <input v-model="enabled" type="checkbox" />
            立即启用该路由
          </label>
        </div>
        <div class="modal-foot">
          <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
          <button class="btn btn-primary" type="submit" :disabled="saving">
            {{ saving ? "保存中..." : "保存并生效" }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

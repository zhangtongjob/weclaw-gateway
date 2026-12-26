<script setup lang="ts">
import { ref, watch } from "vue";
import { fetchMessageDetail } from "../api/client";
import { useToast } from "../composables/useToast";
import type { MessageLogDetail } from "../types/admin";
import { copyToClipboard, formatTime } from "../utils/format";

const props = defineProps<{
  open: boolean;
  logId: number | null;
}>();

const emit = defineEmits<{
  close: [];
}>();

const toast = useToast();
const loading = ref(false);
const detail = ref<MessageLogDetail | null>(null);

const STATUS_LABEL: Record<string, string> = {
  delivered: "已投递",
  system: "系统指令",
  blocked: "已拦截",
  timeout: "超时",
  error: "错误",
  delivery_failed: "投递失败",
};

function fmtJson(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

async function copyBlock(text: string, label: string) {
  const ok = await copyToClipboard(text);
  if (ok) toast.success(`已复制${label}`);
  else toast.error("复制失败，请手动选中复制");
}

async function load() {
  if (!props.logId) return;
  loading.value = true;
  detail.value = null;
  try {
    detail.value = await fetchMessageDetail(props.logId);
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载消息详情失败");
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.open, props.logId],
  ([isOpen]) => {
    if (isOpen) load();
  }
);
</script>

<template>
  <div v-if="open" class="drawer-overlay" role="dialog" aria-modal="true" @click.self="emit('close')">
    <div class="drawer wide">
      <div class="modal-head">
        <h3>消息记录详情 #{{ logId }}</h3>
        <button class="btn btn-ghost btn-sm" type="button" @click="emit('close')">关闭</button>
      </div>
      <div class="drawer-body">
        <div v-if="loading && !detail" class="empty-cell">正在加载...</div>
        <template v-else-if="detail">
          <div class="kv-list" style="margin-bottom:20px;">
            <div class="kv-row">
              <span>message_id</span>
              <span class="mono">{{ detail.message_id }}</span>
            </div>
            <div class="kv-row">
              <span>租户</span>
              <span class="mono">#{{ detail.user_id }} ({{ detail.ilink_user_id || "-" }})</span>
            </div>
            <div class="kv-row">
              <span>状态 / HTTP</span>
              <span>
                <span class="status-cell" :class="`status-${detail.status}`">
                  {{ STATUS_LABEL[detail.status] || detail.status }}
                </span>
                <span v-if="detail.api_status_code !== null" class="tabular" style="margin-left:8px;color:var(--muted);">
                  HTTP {{ detail.api_status_code }}
                </span>
              </span>
            </div>
            <div class="kv-row">
              <span>指令 / 处理模块</span>
              <span class="mono">{{ detail.command || "*" }} / {{ detail.handler_name || "-" }}</span>
            </div>
            <div class="kv-row">
              <span>耗时 / 实扣点数</span>
              <span class="tabular">{{ detail.elapsed_ms }} ms / {{ detail.charged_credits }} 点</span>
            </div>
            <div class="kv-row">
              <span>记录时间</span>
              <span class="tabular">{{ formatTime(detail.created_at) }}</span>
            </div>
          </div>

          <div v-if="detail.error_message" class="login-error" style="margin-bottom:18px;">
            错误：{{ detail.error_message }}
          </div>

          <div class="detail-block">
            <div class="detail-block-head">
              <h4>入站消息内容</h4>
              <button
                v-if="detail.inbound_text"
                class="btn btn-secondary btn-sm"
                type="button"
                @click="copyBlock(detail.inbound_text, '入站消息')"
              >
                复制
              </button>
            </div>
            <pre class="detail-code text-wrap">{{ detail.inbound_text || "（无纯文本内容）" }}</pre>
          </div>

          <div class="detail-block">
            <div class="detail-block-head">
              <h4>网关最终回复内容</h4>
              <button
                v-if="detail.reply_text"
                class="btn btn-secondary btn-sm"
                type="button"
                @click="copyBlock(detail.reply_text, '回复内容')"
              >
                复制
              </button>
            </div>
            <pre class="detail-code text-wrap">{{ detail.reply_text || "（无回复文本）" }}</pre>
          </div>

          <div v-if="detail.api_endpoint" class="detail-block">
            <div class="detail-block-head">
              <h4>底层 API 地址</h4>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                @click="copyBlock(detail.api_endpoint, 'API 地址')"
              >
                复制
              </button>
            </div>
            <pre class="detail-code mono">{{ detail.api_endpoint }}</pre>
          </div>

          <div v-if="detail.api_request !== null && detail.api_request !== undefined" class="detail-block">
            <div class="detail-block-head">
              <h4>底层 API 请求内容</h4>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                @click="copyBlock(fmtJson(detail.api_request), 'API 请求')"
              >
                复制
              </button>
            </div>
            <pre class="detail-code mono">{{ fmtJson(detail.api_request) }}</pre>
          </div>

          <div v-if="detail.api_response !== null && detail.api_response !== undefined" class="detail-block">
            <div class="detail-block-head">
              <h4>底层 API 返回内容</h4>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                @click="copyBlock(fmtJson(detail.api_response), 'API 返回')"
              >
                复制
              </button>
            </div>
            <pre class="detail-code mono">{{ fmtJson(detail.api_response) }}</pre>
          </div>

          <div v-if="detail.inbound_meta" class="detail-block">
            <div class="detail-block-head">
              <h4>入站元数据</h4>
            </div>
            <pre class="detail-code mono">{{ fmtJson(detail.inbound_meta) }}</pre>
          </div>

          <div v-if="detail.delivery_response && detail.delivery_response.length" class="detail-block">
            <div class="detail-block-head">
              <h4>微信下发接口返回</h4>
              <button
                class="btn btn-secondary btn-sm"
                type="button"
                @click="copyBlock(fmtJson(detail.delivery_response), '微信返回')"
              >
                复制
              </button>
            </div>
            <pre class="detail-code mono">{{ fmtJson(detail.delivery_response) }}</pre>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

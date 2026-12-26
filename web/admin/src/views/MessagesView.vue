<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { fetchMessages } from "../api/client";
import MessageDetailDrawer from "../components/MessageDetailDrawer.vue";
import { useToast } from "../composables/useToast";
import type { MessageLogSummary } from "../types/admin";
import { formatTime } from "../utils/format";

const toast = useToast();
const loading = ref(false);
const rows = ref<MessageLogSummary[]>([]);
const total = ref(0);
const pageSize = 30;
const offset = ref(0);

const search = ref("");
const statusFilter = ref("");
const userIdFilter = ref("");

const drawerOpen = ref(false);
const selectedId = ref<number | null>(null);

const STATUS_LABEL: Record<string, string> = {
  delivered: "已投递",
  system: "系统指令",
  blocked: "已拦截",
  timeout: "超时",
  error: "错误",
  delivery_failed: "投递失败",
};

const currentPage = computed(() => Math.floor(offset.value / pageSize) + 1);
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));

async function load(resetPage = false) {
  if (resetPage) offset.value = 0;
  loading.value = true;
  try {
    const res = await fetchMessages({
      q: search.value.trim() || undefined,
      status: statusFilter.value || undefined,
      user_id: userIdFilter.value.trim() || undefined,
      limit: pageSize,
      offset: offset.value,
    });
    rows.value = res.items;
    total.value = res.total;
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载消息记录失败");
  } finally {
    loading.value = false;
  }
}

function openDetail(id: number) {
  selectedId.value = id;
  drawerOpen.value = true;
}

function prevPage() {
  if (offset.value <= 0) return;
  offset.value = Math.max(0, offset.value - pageSize);
  load(false);
}

function nextPage() {
  if (offset.value + pageSize >= total.value) return;
  offset.value += pageSize;
  load(false);
}

onMounted(() => load(true));
</script>

<template>
  <section>
    <div class="page-header">
      <div>
        <h1>消息记录</h1>
        <p>查看每次微信入站消息、网关回复以及底层 API 请求与返回原始内容。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="load(false)">
        {{ loading ? "刷新中..." : "刷新记录" }}
      </button>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div class="toolbar">
          <input
            v-model="search"
            class="search-input"
            type="search"
            placeholder="搜索消息内容、指令或 message_id"
            @keyup.enter="load(true)"
          />
          <select v-model="statusFilter" @change="load(true)">
            <option value="">全部状态</option>
            <option value="delivered">已投递 (delivered)</option>
            <option value="system">系统指令 (system)</option>
            <option value="blocked">已拦截 (blocked)</option>
            <option value="timeout">超时 (timeout)</option>
            <option value="error">错误 (error)</option>
            <option value="delivery_failed">投递失败 (delivery_failed)</option>
          </select>
          <input
            v-model="userIdFilter"
            class="search-input"
            style="width:140px;"
            type="number"
            min="1"
            placeholder="租户 ID"
            @keyup.enter="load(true)"
          />
          <button type="button" class="btn btn-secondary btn-sm" @click="load(true)">查询</button>
        </div>
        <span style="color:var(--muted);font-size:13px;">共 {{ total }} 条</span>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>时间</th>
              <th>租户</th>
              <th>指令 / 模块</th>
              <th>入站消息</th>
              <th>回复内容</th>
              <th>API</th>
              <th>耗时 / 扣费</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!rows.length">
              <td colspan="9" class="empty-cell">暂无消息记录</td>
            </tr>
            <tr v-for="m in rows" :key="m.id">
              <td class="tabular">{{ formatTime(m.created_at) }}</td>
              <td class="tabular">#{{ m.user_id }}</td>
              <td class="mono truncate" style="max-width:150px;" :title="`${m.command || '*'} / ${m.handler_name || '-'}`">
                {{ m.command || "*" }} · {{ m.handler_name || "-" }}
              </td>
              <td class="truncate" style="max-width:220px;" :title="m.inbound_preview">
                {{ m.inbound_preview || "-" }}
              </td>
              <td class="truncate" style="max-width:220px;" :title="m.reply_preview">
                {{ m.reply_preview || "-" }}
              </td>
              <td class="tabular">
                <span v-if="m.api_status_code !== null">{{ m.api_status_code }}</span>
                <span v-else-if="m.has_api_payload">已记录</span>
                <span v-else style="color:var(--muted);">-</span>
              </td>
              <td class="tabular">{{ m.elapsed_ms }}ms / {{ m.charged_credits }}点</td>
              <td>
                <span class="status-cell" :class="`status-${m.status}`">
                  {{ STATUS_LABEL[m.status] || m.status }}
                </span>
              </td>
              <td>
                <button class="btn btn-secondary btn-sm" type="button" @click="openDetail(m.id)">详情</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="total > pageSize" class="pagination">
        <span class="tabular" style="color:var(--muted);font-size:13px;">第 {{ currentPage }} / {{ totalPages }} 页</span>
        <div class="row-actions">
          <button class="btn btn-secondary btn-sm" type="button" :disabled="offset <= 0" @click="prevPage">上一页</button>
          <button class="btn btn-secondary btn-sm" type="button" :disabled="offset + pageSize >= total" @click="nextPage">下一页</button>
        </div>
      </div>
    </div>

    <MessageDetailDrawer :open="drawerOpen" :log-id="selectedId" @close="drawerOpen = false" />
  </section>
</template>

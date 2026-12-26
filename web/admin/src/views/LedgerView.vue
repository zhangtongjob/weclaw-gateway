<script setup lang="ts">
import { onMounted, ref } from "vue";
import { fetchGlobalLedger } from "../api/client";
import { useToast } from "../composables/useToast";
import type { LedgerItem } from "../types/admin";
import { formatTime } from "../utils/format";

const toast = useToast();
const loading = ref(false);
const rows = ref<LedgerItem[]>([]);
const changeType = ref("");
const userIdFilter = ref("");

async function load() {
  loading.value = true;
  try {
    rows.value = await fetchGlobalLedger({
      change_type: changeType.value || undefined,
      user_id: userIdFilter.value.trim() || undefined,
      limit: 100,
    });
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载流水失败");
  } finally {
    loading.value = false;
  }
}

function metaSummary(meta: Record<string, unknown> | null): string {
  return meta ? JSON.stringify(meta) : "-";
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-header">
      <div>
        <h1>账单流水</h1>
        <p>不可篡改的资金变动审计记录，支持按类型与租户 ID 检索。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="load">
        {{ loading ? "刷新中..." : "刷新流水" }}
      </button>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div class="toolbar">
          <select v-model="changeType" @change="load">
            <option value="">全部类型</option>
            <option value="api_usage">api_usage（扣费）</option>
            <option value="cdk_redeem">cdk_redeem（卡密）</option>
            <option value="admin_adjust">admin_adjust（调额）</option>
            <option value="refund">refund（冲正）</option>
            <option value="signup_gift">signup_gift（赠送）</option>
          </select>
          <input v-model="userIdFilter" class="search-input" type="number" min="1" placeholder="按租户 ID 筛选" @keyup.enter="load" />
          <button type="button" class="btn btn-secondary btn-sm" @click="load">查询</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>时间</th>
              <th>租户</th>
              <th>类型</th>
              <th>变动</th>
              <th>结余</th>
              <th>模块</th>
              <th>明细</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!rows.length">
              <td colspan="7" class="empty-cell">暂无匹配的流水记录</td>
            </tr>
            <tr v-for="item in rows" :key="item.id">
              <td class="tabular">{{ formatTime(item.created_at) }}</td>
              <td class="tabular">#{{ item.user_id }}</td>
              <td>{{ item.change_type }}</td>
              <td :class="item.amount >= 0 ? 'amount-pos' : 'amount-neg'">
                {{ item.amount >= 0 ? `+${item.amount}` : item.amount }}
              </td>
              <td class="tabular">{{ item.balance_after }}</td>
              <td>{{ item.handler_name || "-" }}</td>
              <td class="mono truncate" :title="metaSummary(item.meta)">{{ metaSummary(item.meta) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

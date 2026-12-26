<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { fetchTenants, stopTenant, wakeTenant } from "../api/client";
import BalanceModal from "../components/BalanceModal.vue";
import TenantDrawer from "../components/TenantDrawer.vue";
import { useToast } from "../composables/useToast";
import type { TenantRow } from "../types/admin";
import { formatTime } from "../utils/format";

const toast = useToast();
const loading = ref(false);
const tenants = ref<TenantRow[]>([]);
const search = ref("");
const statusFilter = ref("");

const adjustOpen = ref(false);
const adjustUserId = ref<number | null>(null);
const drawerOpen = ref(false);
const drawerUserId = ref<number | null>(null);

const filteredTenants = computed(() => {
  const q = search.value.trim().toLowerCase();
  return tenants.value.filter((t) => {
    if (statusFilter.value && t.poll_status !== statusFilter.value) return false;
    if (q) {
      const hay = `#${t.user_id} ${t.user_id} ${t.ilink_user_id || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
});

async function load() {
  loading.value = true;
  try {
    tenants.value = await fetchTenants();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载租户失败");
  } finally {
    loading.value = false;
  }
}

function openAdjust(uid: number) {
  adjustUserId.value = uid;
  adjustOpen.value = true;
}

function openDrawer(uid: number) {
  drawerUserId.value = uid;
  drawerOpen.value = true;
}

async function togglePoller(row: TenantRow) {
  try {
    if (row.poller_active) {
      await stopTenant(row.user_id);
      toast.success(`已停止租户 #${row.user_id} 轮询`);
    } else {
      await wakeTenant(row.user_id);
      toast.success(`已唤醒租户 #${row.user_id} 轮询`);
    }
    await load();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "操作失败");
  }
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-header">
      <div>
        <h1>租户管理</h1>
        <p>管理已扫码绑定的微信号、调整点数余额、限流阈值与启停轮询协程。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="load">
        {{ loading ? "刷新中..." : "刷新列表" }}
      </button>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div class="toolbar">
          <input v-model="search" class="search-input" type="search" placeholder="搜索 ID 或 ilink_user_id" />
          <select v-model="statusFilter">
            <option value="">全部轮询状态</option>
            <option value="running">running</option>
            <option value="billing_limited">billing_limited</option>
            <option value="cooldown_err14">cooldown_err14</option>
            <option value="hibernated">hibernated</option>
            <option value="token_revoked">token_revoked</option>
          </select>
        </div>
        <span style="color:var(--muted);font-size:13px;">显示 {{ filteredTenants.length }} / {{ tenants.length }} 位租户</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>微信标识</th>
              <th>账户状态</th>
              <th>轮询状态</th>
              <th>余额 / 冻结</th>
              <th>RPM</th>
              <th>最近活跃</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!filteredTenants.length">
              <td colspan="8" class="empty-cell">没有匹配的租户</td>
            </tr>
            <tr v-for="r in filteredTenants" :key="r.user_id">
              <td class="tabular">#{{ r.user_id }}</td>
              <td class="mono truncate" :title="r.ilink_user_id || ''">{{ r.ilink_user_id || "-" }}</td>
              <td><span class="status-cell" :class="`status-${r.status}`">{{ r.status }}</span></td>
              <td><span class="status-cell" :class="`status-${r.poll_status}`">{{ r.poll_status }}</span></td>
              <td class="tabular">{{ r.balance }} / {{ r.frozen_balance }}</td>
              <td class="tabular">{{ r.rate_limit_rpm }}</td>
              <td class="tabular">{{ formatTime(r.last_inbound_at) }}</td>
              <td>
                <div class="row-actions">
                  <button class="btn btn-secondary btn-sm" type="button" @click="openAdjust(r.user_id)">调额</button>
                  <button class="btn btn-secondary btn-sm" type="button" @click="openDrawer(r.user_id)">详情</button>
                  <button class="btn btn-ghost btn-sm" type="button" @click="togglePoller(r)">
                    {{ r.poller_active ? "停止" : "唤醒" }}
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <BalanceModal :open="adjustOpen" :user-id="adjustUserId" @close="adjustOpen = false" @saved="load" />
    <TenantDrawer :open="drawerOpen" :user-id="drawerUserId" @close="drawerOpen = false" @saved="load" />
  </section>
</template>

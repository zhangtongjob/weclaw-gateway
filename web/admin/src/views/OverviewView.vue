<script setup lang="ts">
import { onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { fetchGlobalLedger, fetchOverview } from "../api/client";
import { useToast } from "../composables/useToast";
import type { LedgerItem, OverviewData } from "../types/admin";
import { formatTime } from "../utils/format";

const toast = useToast();
const loading = ref(false);
const overview = ref<OverviewData | null>(null);
const recentLedger = ref<LedgerItem[]>([]);

async function load() {
  loading.value = true;
  try {
    const [ov, ledger] = await Promise.all([
      fetchOverview(),
      fetchGlobalLedger({ limit: 8 }),
    ]);
    overview.value = ov;
    recentLedger.value = ledger;
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载总览失败");
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-header">
      <div>
        <h1>运行总览</h1>
        <p>实时查看微信长轮询状态、点数资金盘面与已加载扩展指令。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="load">
        {{ loading ? "刷新中..." : "刷新数据" }}
      </button>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">在线轮询 / 总租户</div>
        <div class="kpi-value">{{ overview ? `${overview.active_pollers} / ${overview.total_tenants}` : "-" }}</div>
        <div class="kpi-sub">
          正常 {{ overview?.status_counts.running ?? 0 }}，欠费受限 {{ overview?.status_counts.billing_limited ?? 0 }}
        </div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">总可用点数</div>
        <div class="kpi-value">{{ overview?.total_balance ?? "-" }}</div>
        <div class="kpi-sub">预冻结 {{ overview?.total_frozen ?? 0 }} 点</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">可用卡密库存</div>
        <div class="kpi-value">{{ overview?.unused_cdks ?? "-" }}</div>
        <div class="kpi-sub">已核销 {{ overview?.used_cdks ?? 0 }} 张</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">已注册路由指令</div>
        <div class="kpi-value">{{ overview?.registered_commands.length ?? "-" }}</div>
        <div class="kpi-sub">数据库动态路由 {{ overview?.dynamic_route_count ?? 0 }} 条</div>
      </div>
    </div>

    <div class="two-col">
      <div class="panel">
        <div class="panel-head">
          <h2>最近账单动态</h2>
          <RouterLink to="/ledger" class="btn btn-ghost btn-sm" style="text-decoration:none;">查看全部</RouterLink>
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
              </tr>
            </thead>
            <tbody>
              <tr v-if="!recentLedger.length">
                <td colspan="5" class="empty-cell">暂无流水记录</td>
              </tr>
              <tr v-for="item in recentLedger" :key="item.id">
                <td class="tabular">{{ formatTime(item.created_at) }}</td>
                <td class="tabular">#{{ item.user_id }}</td>
                <td>{{ item.change_type }}</td>
                <td :class="item.amount >= 0 ? 'amount-pos' : 'amount-neg'">
                  {{ item.amount >= 0 ? `+${item.amount}` : item.amount }}
                </td>
                <td class="tabular">{{ item.balance_after }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel">
        <div class="panel-head">
          <h2>网关状态与安全策略</h2>
        </div>
        <div class="panel-body">
          <div class="kv-list">
            <div class="kv-row">
              <span>运行中</span>
              <span class="tabular">{{ overview?.status_counts.running ?? 0 }}</span>
            </div>
            <div class="kv-row">
              <span>欠费受限</span>
              <span class="tabular">{{ overview?.status_counts.billing_limited ?? 0 }}</span>
            </div>
            <div class="kv-row">
              <span>-14 冷却中</span>
              <span class="tabular">{{ overview?.status_counts.cooldown_err14 ?? 0 }}</span>
            </div>
            <div class="kv-row">
              <span>已休眠 / 凭证吊销</span>
              <span class="tabular">
                {{ overview?.status_counts.hibernated ?? 0 }} / {{ overview?.status_counts.token_revoked ?? 0 }}
              </span>
            </div>
            <div class="kv-row">
              <span>SSRF 内网白名单</span>
              <span class="mono">
                {{ overview?.allowed_internal_hosts.length ? overview.allowed_internal_hosts.join(", ") : "无" }}
              </span>
            </div>
            <div class="kv-row">
              <span>累计消息记录</span>
              <RouterLink to="/messages" class="tabular" style="color:var(--accent-hover);text-decoration:none;font-weight:600;">
                {{ overview?.message_count ?? 0 }} 条
              </RouterLink>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

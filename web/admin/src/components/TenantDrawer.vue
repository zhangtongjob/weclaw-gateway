<script setup lang="ts">
import { ref, watch } from "vue";
import { fetchTenantLedger, updateTenant } from "../api/client";
import { useToast } from "../composables/useToast";
import type { TenantLedgerSummary } from "../types/admin";
import { formatTime } from "../utils/format";

const props = defineProps<{
  open: boolean;
  userId: number | null;
}>();

const emit = defineEmits<{
  close: [];
  saved: [];
}>();

const toast = useToast();
const loading = ref(false);
const saving = ref(false);
const summary = ref<TenantLedgerSummary | null>(null);
const editStatus = ref<"active" | "banned">("active");
const editRpm = ref(20);

async function load() {
  if (!props.userId) return;
  loading.value = true;
  try {
    const data = await fetchTenantLedger(props.userId);
    summary.value = data;
    editStatus.value = data.status;
    editRpm.value = data.rate_limit_rpm;
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载租户详情失败");
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.open, props.userId],
  ([isOpen]) => {
    if (isOpen) load();
  }
);

async function save() {
  if (!props.userId) return;
  saving.value = true;
  try {
    await updateTenant(props.userId, {
      status: editStatus.value,
      rate_limit_rpm: editRpm.value,
    });
    toast.success(`已保存租户 #${props.userId} 设置`);
    emit("saved");
    await load();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "保存失败");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div v-if="open" class="drawer-overlay" role="dialog" aria-modal="true" @click.self="emit('close')">
    <div class="drawer">
      <div class="modal-head">
        <h3>租户 #{{ userId }} 详情</h3>
        <button class="btn btn-ghost btn-sm" type="button" @click="emit('close')">关闭</button>
      </div>
      <div class="drawer-body">
        <div v-if="loading && !summary" class="empty-cell">正在加载...</div>
        <template v-else-if="summary">
          <div class="kv-list" style="margin-bottom:20px;">
            <div class="kv-row">
              <span>微信标识</span>
              <span class="mono">{{ summary.binding ? summary.binding.ilink_user_id : "未绑定" }}</span>
            </div>
            <div class="kv-row">
              <span>可用 / 冻结点数</span>
              <span class="tabular">{{ summary.balance }} / {{ summary.frozen_balance }}</span>
            </div>
            <div class="kv-row">
              <span>计费模式</span>
              <span>
                {{ summary.plan_type === "subscription" ? "包期订阅" : "按量计费" }}
                <template v-if="summary.expire_at">（至 {{ formatTime(summary.expire_at).slice(0, 10) }}）</template>
              </span>
            </div>
            <div class="kv-row">
              <span>轮询状态</span>
              <span>{{ summary.binding ? summary.binding.poll_status : "unbound" }}</span>
            </div>
          </div>

          <form class="form-grid" style="margin-bottom:24px;padding-bottom:20px;border-bottom:1px solid var(--border);" @submit.prevent="save">
            <div>
              <label for="dr-status">账户状态</label>
              <select id="dr-status" v-model="editStatus">
                <option value="active">正常</option>
                <option value="banned">禁用</option>
              </select>
            </div>
            <div>
              <label for="dr-rpm">每分钟限流（RPM）</label>
              <input id="dr-rpm" v-model.number="editRpm" type="number" min="1" max="600" required />
            </div>
            <div class="full" style="display:flex;justify-content:flex-end;">
              <button type="submit" class="btn btn-primary btn-sm" :disabled="saving">
                {{ saving ? "保存中..." : "保存设置" }}
              </button>
            </div>
          </form>

          <h4 style="margin:0 0 12px;font-size:15px;">最近 50 条流水</h4>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>类型</th>
                  <th>变动</th>
                  <th>结余</th>
                  <th>模块</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="!summary.ledger.length">
                  <td colspan="5" class="empty-cell">暂无流水记录</td>
                </tr>
                <tr v-for="item in summary.ledger" :key="item.id">
                  <td class="tabular">{{ formatTime(item.created_at) }}</td>
                  <td>{{ item.change_type }}</td>
                  <td :class="item.amount >= 0 ? 'amount-pos' : 'amount-neg'">
                    {{ item.amount >= 0 ? `+${item.amount}` : item.amount }}
                  </td>
                  <td class="tabular">{{ item.balance_after }}</td>
                  <td>{{ item.handler_name || "-" }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

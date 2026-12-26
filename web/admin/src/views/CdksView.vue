<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { exportCdksCsv, fetchCdks, generateCdks, revokeCdk } from "../api/client";
import { useToast } from "../composables/useToast";
import type { CdkItem } from "../types/admin";
import { copyToClipboard, formatTime } from "../utils/format";

const toast = useToast();
const loading = ref(false);
const generating = ref(false);
const cdks = ref<CdkItem[]>([]);
const generatedCodes = ref<string[]>([]);

const statusFilter = ref("");
const batchFilter = ref("");

const form = reactive({
  count: 10,
  reward_type: "credits" as "credits" | "days",
  reward_value: 100,
  batch_id: "",
  expires_days: "" as string | number,
});

async function load() {
  loading.value = true;
  try {
    cdks.value = await fetchCdks({
      status: statusFilter.value || undefined,
      batch_id: batchFilter.value.trim() || undefined,
    });
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载卡密失败");
  } finally {
    loading.value = false;
  }
}

async function handleGenerate() {
  generating.value = true;
  try {
    const expNum = String(form.expires_days).trim() ? Number(form.expires_days) : null;
    const res = await generateCdks({
      count: Number(form.count),
      reward_type: form.reward_type,
      reward_value: Number(form.reward_value),
      batch_id: form.batch_id.trim(),
      expires_days: expNum,
    });
    generatedCodes.value = res.codes;
    toast.success(`成功生成 ${res.count} 张卡密`);
    await load();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "生成卡密失败");
  } finally {
    generating.value = false;
  }
}

async function copyOne(text: string) {
  const ok = await copyToClipboard(text);
  if (ok) toast.success("已复制到剪贴板");
  else toast.error("复制失败，请手动选中复制");
}

async function handleRevoke(code: string) {
  try {
    await revokeCdk(code);
    toast.success(`已作废 ${code}`);
    await load();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "作废失败");
  }
}

async function handleExport() {
  try {
    await exportCdksCsv();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "导出失败");
  }
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-header">
      <div>
        <h1>卡密管理</h1>
        <p>批量生成点数或订阅天数兑换码，支持一键复制、状态筛选与导出 CSV。</p>
      </div>
      <button type="button" class="btn btn-secondary btn-sm" @click="handleExport">导出 CSV</button>
    </div>

    <div class="panel">
      <div class="panel-head">
        <h2>批量生成卡密</h2>
      </div>
      <div class="panel-body">
        <form class="gen-bar" @submit.prevent="handleGenerate">
          <div>
            <label for="cdk-count">数量</label>
            <input id="cdk-count" v-model.number="form.count" type="number" min="1" max="500" required />
          </div>
          <div>
            <label for="cdk-type">奖励类型</label>
            <select id="cdk-type" v-model="form.reward_type">
              <option value="credits">点数</option>
              <option value="days">订阅天数</option>
            </select>
          </div>
          <div>
            <label for="cdk-val">面值</label>
            <input id="cdk-val" v-model.number="form.reward_value" type="number" min="1" required />
          </div>
          <div>
            <label for="cdk-batch">批次号（可选）</label>
            <input id="cdk-batch" v-model="form.batch_id" type="text" placeholder="自动生成" />
          </div>
          <div>
            <label for="cdk-exp">有效天数</label>
            <input id="cdk-exp" v-model="form.expires_days" type="number" min="1" placeholder="永久" />
          </div>
          <button type="submit" class="btn btn-primary" :disabled="generating">
            {{ generating ? "生成中..." : "生成卡密" }}
          </button>
        </form>

        <div v-if="generatedCodes.length" class="generated-box">
          <div class="generated-head">
            <span>已生成 {{ generatedCodes.length }} 张卡密</span>
            <button type="button" class="btn btn-secondary btn-sm" @click="copyOne(generatedCodes.join('\n'))">
              一键复制全部
            </button>
          </div>
          <pre>{{ generatedCodes.join("\n") }}</pre>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div class="toolbar">
          <select v-model="statusFilter" @change="load">
            <option value="">全部状态</option>
            <option value="unused">未使用</option>
            <option value="used">已使用</option>
            <option value="revoked">已作废</option>
          </select>
          <input v-model="batchFilter" class="search-input" type="search" placeholder="按批次号筛选" @keyup.enter="load" />
          <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="load">筛选</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>兑换码</th>
              <th>奖励</th>
              <th>状态</th>
              <th>批次号</th>
              <th>核销用户</th>
              <th>核销时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!cdks.length">
              <td colspan="7" class="empty-cell">暂无符合条件的卡密</td>
            </tr>
            <tr v-for="c in cdks" :key="c.code">
              <td class="mono">{{ c.code }}</td>
              <td class="tabular">{{ c.reward_value }} {{ c.reward_type === "days" ? "天" : "点" }}</td>
              <td><span class="status-cell" :class="`status-${c.status}`">{{ c.status }}</span></td>
              <td class="mono">{{ c.batch_id || "-" }}</td>
              <td class="tabular">{{ c.used_by ? `#${c.used_by}` : "-" }}</td>
              <td class="tabular">{{ formatTime(c.used_at) }}</td>
              <td>
                <div class="row-actions">
                  <button class="btn btn-secondary btn-sm" type="button" @click="copyOne(c.code)">复制</button>
                  <button
                    v-if="c.status === 'unused'"
                    class="btn btn-danger-ghost btn-sm"
                    type="button"
                    @click="handleRevoke(c.code)"
                  >
                    作废
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { deleteRoute, fetchOverview, fetchRoutes, upsertRoute } from "../api/client";
import RouteModal from "../components/RouteModal.vue";
import { useToast } from "../composables/useToast";
import type { DynamicRouteItem, RegisteredCommand } from "../types/admin";

const toast = useToast();
const routes = ref<DynamicRouteItem[]>([]);
const commands = ref<RegisteredCommand[]>([]);
const modalOpen = ref(false);
const editingRoute = ref<DynamicRouteItem | null>(null);

async function load() {
  try {
    const [rList, ov] = await Promise.all([fetchRoutes(), fetchOverview()]);
    routes.value = rList;
    commands.value = ov.registered_commands;
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "加载路由失败");
  }
}

function openCreate() {
  editingRoute.value = null;
  modalOpen.value = true;
}

function openEdit(item: DynamicRouteItem) {
  editingRoute.value = item;
  modalOpen.value = true;
}

async function toggleEnabled(item: DynamicRouteItem) {
  try {
    await upsertRoute({
      command: item.command,
      route_type: item.route_type,
      config_json: item.config_json,
      enabled: !item.enabled,
    });
    toast.success(`已${item.enabled ? "停用" : "启用"} ${item.command}`);
    await load();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "更新状态失败");
  }
}

async function handleDelete(item: DynamicRouteItem) {
  if (!window.confirm(`确认删除动态路由 ${item.command} 吗？`)) return;
  try {
    await deleteRoute(item.command);
    toast.success(`已删除路由 ${item.command}`);
    await load();
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "删除失败");
  }
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-header">
      <div>
        <h1>路由与扩展</h1>
        <p>通过可视化表单配置 Webhook 或 OpenAI 兼容路由，保存后立即热生效。</p>
      </div>
      <button type="button" class="btn btn-primary btn-sm" @click="openCreate">新增动态路由</button>
    </div>

    <div class="panel">
      <div class="panel-head">
        <h2>数据库动态路由</h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>指令</th>
              <th>类型</th>
              <th>目标地址 / 模型</th>
              <th>预冻结</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!routes.length">
              <td colspan="6" class="empty-cell">暂无数据库动态路由</td>
            </tr>
            <tr v-for="r in routes" :key="r.id">
              <td class="mono">{{ r.command }}</td>
              <td>{{ r.route_type }}</td>
              <td class="mono truncate" :title="r.route_type === 'webhook' ? r.config_json.endpoint : r.config_json.model">
                {{ r.route_type === "webhook" ? r.config_json.endpoint : r.config_json.model }}
              </td>
              <td class="tabular">{{ r.config_json.max_freeze_credits ?? "-" }} 点</td>
              <td>
                <span class="status-cell" :class="r.enabled ? 'status-active' : 'status-used'">
                  {{ r.enabled ? "启用" : "停用" }}
                </span>
              </td>
              <td>
                <div class="row-actions">
                  <button class="btn btn-secondary btn-sm" type="button" @click="openEdit(r)">编辑</button>
                  <button class="btn btn-ghost btn-sm" type="button" @click="toggleEnabled(r)">
                    {{ r.enabled ? "停用" : "启用" }}
                  </button>
                  <button class="btn btn-danger-ghost btn-sm" type="button" @click="handleDelete(r)">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <h2>当前已生效指令总表</h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>指令</th>
              <th>说明</th>
              <th>预冻结上限</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!commands.length">
              <td colspan="3" class="empty-cell">暂无已注册指令</td>
            </tr>
            <tr v-for="c in commands" :key="c.command">
              <td class="mono">{{ c.command }}</td>
              <td>{{ c.description }}</td>
              <td class="tabular">{{ c.max_freeze }} 点</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <RouteModal :open="modalOpen" :route-item="editingRoute" @close="modalOpen = false" @saved="load" />
  </section>
</template>

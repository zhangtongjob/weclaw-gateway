<script setup lang="ts">
import { ref, watch } from "vue";
import { adjustTenantBalance } from "../api/client";
import { useToast } from "../composables/useToast";

const props = defineProps<{
  open: boolean;
  userId: number | null;
}>();

const emit = defineEmits<{
  close: [];
  saved: [];
}>();

const toast = useToast();
const delta = ref(100);
const note = ref("admin_manual");
const saving = ref(false);
const presets = [50, 100, 500, -50];

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      delta.value = 100;
      note.value = "admin_manual";
    }
  }
);

async function submit() {
  if (!props.userId) return;
  if (!Number.isFinite(delta.value) || delta.value === 0) {
    toast.error("请输入非零点数");
    return;
  }
  saving.value = true;
  try {
    const res = await adjustTenantBalance(props.userId, delta.value, note.value.trim() || "admin_manual");
    toast.success(`租户 #${props.userId} 余额已更新为 ${res.new_balance} 点`);
    emit("saved");
    emit("close");
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "调额失败");
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div v-if="open" class="overlay" role="dialog" aria-modal="true" @click.self="emit('close')">
    <div class="modal">
      <div class="modal-head">
        <h3>调整租户 #{{ userId }} 点数</h3>
        <button class="btn btn-ghost btn-sm" type="button" @click="emit('close')">关闭</button>
      </div>
      <form @submit.prevent="submit">
        <div class="modal-body">
          <div class="field">
            <label for="bal-delta">变动点数（正数充值，负数扣减）</label>
            <input id="bal-delta" v-model.number="delta" type="number" required />
            <div class="preset-row">
              <button
                v-for="p in presets"
                :key="p"
                class="btn btn-secondary btn-sm"
                type="button"
                @click="delta = p"
              >
                {{ p > 0 ? `+${p}` : p }}
              </button>
            </div>
          </div>
          <div class="field" style="margin-bottom:0;">
            <label for="bal-note">备注说明</label>
            <input id="bal-note" v-model="note" type="text" />
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn btn-secondary" type="button" @click="emit('close')">取消</button>
          <button class="btn btn-primary" type="submit" :disabled="saving">
            {{ saving ? "提交中..." : "确认调额" }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

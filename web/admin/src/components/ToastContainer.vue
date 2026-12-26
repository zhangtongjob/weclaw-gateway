<script setup lang="ts">
import { useToast } from "../composables/useToast";

const { toasts } = useToast();
</script>

<template>
  <div class="toast-container" aria-live="polite">
    <div v-for="item in toasts" :key="item.id" class="toast" :class="item.kind">
      {{ item.message }}
    </div>
  </div>
</template>

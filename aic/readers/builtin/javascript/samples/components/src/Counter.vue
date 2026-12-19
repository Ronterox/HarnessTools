<template>
  <button @click="increment">{{ label(count) }}</button>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { clamp } from "./util";

const count = ref(0);

function label(n: number): string {
  return `Clicked ${n} times`;
}

function increment() {
  count.value = clamp(count.value + 1, 0, 10);
}
</script>

<style scoped>
button { color: teal; }
</style>

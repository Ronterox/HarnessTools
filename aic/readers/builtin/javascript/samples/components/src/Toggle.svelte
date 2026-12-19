<script>
  import { clamp } from "./util";
  let on = false;

  function toggle() {
    on = !on;
    clamp(1, 0, 2);
  }
</script>

<button on:click={toggle}>{on ? "on" : "off"}</button>

<style>
  button { color: red; }
</style>

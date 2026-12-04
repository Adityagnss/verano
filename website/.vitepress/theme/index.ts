import DefaultTheme from "vitepress/theme"
import type { Theme } from "vitepress"
import Layout from "./Layout.vue"
import Diagram from "./Diagram.vue"
// The app's fonts, self-hosted from npm like in the app: no font service is contacted.
import "@fontsource-variable/instrument-sans/standard.css"
import "@fontsource-variable/jetbrains-mono"
import "./custom.css"
import "./polish.css"

export default {
  extends: DefaultTheme,
  Layout,
  enhanceApp({ app }) {
    app.component("Diagram", Diagram)
    // Pause every animation while the tab is hidden.
    if (typeof document !== "undefined") {
      const sync = () => document.documentElement.classList.toggle("v-hidden", document.hidden)
      document.addEventListener("visibilitychange", sync)
      sync()
    }
  },
} satisfies Theme

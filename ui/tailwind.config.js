/** Tea-garden theme. Colours are CSS variables so light and dark modes share one palette. */
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        canvas: v("canvas"), surface: v("surface"), surface2: v("surface2"), line: v("line"),
        ink: v("ink"), muted: v("muted"), faint: v("faint"),
        tea: v("tea"), leaf: v("leaf"), bud: v("bud"),
        amber: v("amber"), coral: v("coral"), violet: v("violet"), sky: v("sky"),
        onTea: v("on-tea"),
      },
      fontFamily: {
        sans: ["Inter", "Segoe UI", "system-ui", "-apple-system", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "Cascadia Code", "Consolas", "monospace"],
      },
    },
  },
  plugins: [],
};

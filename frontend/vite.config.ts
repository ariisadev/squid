import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    tailwindcss(),
    mode === "demo" && {
      name: "squid-browser-demo",
      transformIndexHtml: {
        order: "pre",
        handler: (html: string) =>
          html.replace("/src/main.tsx", "/src/demo.tsx"),
      },
    },
  ],
}));

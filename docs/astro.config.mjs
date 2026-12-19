// The site at beepub.app: static pages, no cookies. Cloudflare adds its
// visitor statistics, which the privacy policy describes.
import starlight from "@astrojs/starlight";
import { defineConfig } from "astro/config";

export default defineConfig({
  site: "https://beepub.app",
  integrations: [
    starlight({
      title: "BeePub",
      logo: { src: "./src/assets/logo.png", alt: "" },
      favicon: "/favicon.png",
      defaultLocale: "root",
      locales: {
        root: { label: "English", lang: "en" },
        "zh-tw": { label: "繁體中文", lang: "zh-TW" },
      },
      social: [
        {
          icon: "github",
          label: "GitHub",
          href: "https://github.com/oalieno/beepub",
        },
      ],
      editLink: {
        baseUrl: "https://github.com/oalieno/beepub/edit/main/docs/",
      },
      components: {
        Header: "./src/components/Header.astro",
        Hero: "./src/components/Landing.astro",
        LanguageSelect: "./src/components/LanguageSelect.astro",
        ThemeSelect: "./src/components/ThemeSelect.astro",
      },
      customCss: [
        // Chinese, the same on every computer. It comes in slices, and a page
        // fetches the ones with its characters.
        "@fontsource-variable/noto-sans-tc",
        "./src/styles/theme.css",
      ],
      expressiveCode: {
        themes: ["vitesse-dark", "vitesse-light"],
        defaultProps: { frame: "none", wrap: true },
        styleOverrides: {
          borderRadius: "0.5rem",
          borderColor: "var(--sl-color-gray-5)",
          codeBackground: "var(--code-bg)",
          codeFontSize: "0.875rem",
          codePaddingBlock: "0.875rem",
          codePaddingInline: "1rem",
          frames: { frameBoxShadowCssValue: "none" },
        },
      },
      sidebar: [
        {
          label: "Getting started",
          translations: { "zh-TW": "開始使用" },
          items: [
            {
              label: "Install",
              translations: { "zh-TW": "安裝" },
              slug: "install",
            },
          ],
        },
        {
          label: "Help",
          translations: { "zh-TW": "說明" },
          items: [
            {
              label: "Support",
              translations: { "zh-TW": "支援" },
              slug: "support",
            },
            {
              label: "Privacy policy",
              translations: { "zh-TW": "隱私權政策" },
              slug: "privacy",
            },
          ],
        },
      ],
    }),
  ],
});

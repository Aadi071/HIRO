import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        hiro: { orange: "#ea580c", cream: "#faf8f5", ink: "#1c1917" },
      },
    },
  },
  plugins: [],
};

export default config;

import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}', './lib/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#171A20',
        night: '#0B0C0F',
        mist: '#F4F4F4',
        brand: { DEFAULT: '#3E6AE1', dark: '#2F55BF' },
        coral: { DEFAULT: '#FF8A73', deep: '#B3301A' },
        muted: '#5C5E62',
        line: '#D0D1D2',
      },
      fontFamily: {
        sans: ['"Inter Variable"', 'Inter', 'system-ui', 'sans-serif'],
      },
      borderRadius: { DEFAULT: '4px', md: '4px', lg: '4px' },
      minHeight: { touch: '44px' },
      minWidth: { touch: '44px' },
    },
  },
  plugins: [],
};

export default config;

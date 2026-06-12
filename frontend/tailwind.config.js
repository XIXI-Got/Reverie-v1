/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  theme: {
    extend: {
      fontFamily: {
        cinzel: ['Cinzel', 'serif'],
        body:   ['Cinzel', 'Source Han Serif SC', 'Noto Serif SC', 'serif'],
        sans:   ['Cinzel', 'Source Han Serif SC', 'Noto Serif SC', 'serif'],
        serif:  ['Cinzel', 'Source Han Serif SC', 'Noto Serif SC', 'serif'],
        mono:   ['ui-monospace', 'Courier New', 'monospace'],
      },
      colors: {
        ink: {
          DEFAULT: '#8A5D1E',
          light:   '#A8783C',
          dim:     '#B8966E',
          muted:   '#C8AE8A',
        },
        accent: {
          DEFAULT: '#DB7857',
          light:   '#E89070',
        },
        parchment: {
          50:  '#FFFCF8',
          100: '#FFF8F0',
          200: '#F5EDE0',
          300: '#EDE0CA',
          400: '#E6D1B1',
          500: '#DEC39A',
          600: '#D4B082',
        },
      },
      borderRadius: {
        DEFAULT: '12px',
      },
      backdropBlur: {
        xs: '4px',
      },
    },
  },
  plugins: [],
}

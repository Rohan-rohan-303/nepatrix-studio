/** @type {import('tailwindcss').Config} */
export default {
  content: ['./src/**/*.{html,js,svelte,ts}'],
  theme: {
    extend: {
      colors: {
        nep: {
          bg: '#080D18',
          panel: '#0E1626',
          panel2: '#131E33',
          line: '#21314D',
          muted: '#8DA0BD',
          text: '#F4F7FB',
          cyan: '#00E5FF',
          red: '#FF404D',
          purple: '#875CFF',
          orange: '#FFB547'
        }
      },
      fontFamily: {
        sans: ['Mukta', 'Noto Sans Devanagari', 'Inter', 'system-ui', 'sans-serif']
      }
    }
  },
  plugins: []
};

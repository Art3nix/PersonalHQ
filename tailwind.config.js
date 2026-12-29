/** @type {import('tailwindcss').Config} */
const palette = require('tailwindcss/colors');
const defaults = require('tailwindcss/defaultTheme');

// ── Kairos colours ────────────────────────────────────────────────────────
// brand: the deep green of the logo. stone: neutrals with a trace of that green.
// amber: brass, the one accent. Everything else is a label colour that people
// pick for identities, journals and themes, toned down so labels never shout.
const brand = {
  50: '#f0f4f1', 100: '#e0e8e3', 200: '#c5d2ca', 300: '#9db1a6', 400: '#6d8a7b',
  500: '#3d6353', 600: '#173a2f', 700: '#1f4c3e', 800: '#123027', 900: '#0d211b', 950: '#081511',
};
const stone = {
  50: '#f5f7f5', 100: '#e9edea', 200: '#d9dedb', 300: '#b9c2bd', 400: "#626f69",
  500: '#59645f', 600: '#46514c', 700: '#33403a', 800: '#222d28', 900: '#15201c', 950: '#0b1310',
};
const brass = {
  50: '#faf7f1', 100: '#f3ecde', 200: '#e6d9be', 300: '#d9c6a2', 400: '#cdb58c',
  500: '#a98f63', 600: '#7f673c', 700: '#665230', 800: '#504027', 900: '#3b3020',
};

function toneDown(hex, keep) {
  const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  const grey = 0.3 * r + 0.59 * g + 0.11 * b;
  return '#' + [r, g, b].map(c => Math.round(grey + (c - grey) * keep).toString(16).padStart(2, '0')).join('');
}
const labels = ['red', 'orange', 'yellow', 'lime', 'emerald', 'teal', 'cyan', 'sky', 'blue', 'indigo', 'violet', 'fuchsia', 'rose'];
const toned = Object.fromEntries(labels.map(name => [
  name,
  Object.fromEntries(Object.entries(palette[name]).map(([shade, hex]) => [shade, toneDown(hex, 0.5)])),
]));

// Label colours reach the templates as names from the database, so Tailwind
// cannot see the finished class names and has to be told about them.
const safelist = [];
['brand', 'stone', 'amber', ...labels].forEach(color => {
  ['50', '100', '200', '300', '400', '500', '600', '700', '800', '900'].forEach(shade => {
    ['bg', 'text', 'border', 'ring'].forEach(prefix => {
      safelist.push(`${prefix}-${color}-${shade}`, `hover:${prefix}-${color}-${shade}`);
    });
  });
  ['500', '600'].forEach(shade => {
    safelist.push(`bg-${color}-${shade}/10`, `bg-${color}-${shade}/20`);
  });
});

module.exports = {
  // A tap on a phone must not leave a hover style behind
  future: { hoverOnlyWhenSupported: true },
  content: [
    './personalhq/templates/**/*.html',
    './personalhq/static/**/*.js',
  ],
  safelist,
  theme: {
    // The same curves as the variables in input.css
    transitionTimingFunction: {
      DEFAULT: 'ease', linear: 'linear',
      out: 'var(--ease-out)', 'in-out': 'var(--ease-in-out)', drawer: 'var(--ease-drawer)',
    },
    fontFamily: {
      sans: ['"Hanken Grotesk"', 'ui-sans-serif', 'system-ui', '-apple-system', '"Segoe UI"', 'Roboto', 'sans-serif'],
    },
    fontSize: { ...defaults.fontSize, xs: ['0.8125rem', '1.125rem'] },
    // Hierarchy comes from size and space, so the heavy weights stay moderate
    fontWeight: { light: 300, normal: 400, medium: 400, semibold: 500, bold: 500, extrabold: 500, black: 500 },
    borderRadius: { none: '0', sm: '2px', DEFAULT: '2px', md: '2px', lg: '3px', xl: '3px', '2xl': '4px', '3xl': '4px', full: '9999px' },
    extend: {
      colors: { ...toned, brand, stone, amber: brass },
      boxShadow: { '2xl': '0 24px 60px -20px rgb(13 33 27 / 0.28)' },
    },
  },
  plugins: [],
};

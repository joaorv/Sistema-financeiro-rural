/**
 * Configuração do Tailwind CSS (v3) usada para gerar app/static/css/app.css.
 * Gere novamente após alterar classes nos templates/JS:  npm run build
 */
module.exports = {
  content: ['./app/templates/**/*.html', './app/static/js/**/*.js', '!./app/static/js/vendor/**'],
  // Classes montadas dinamicamente no JS (ex.: consulta.js -> border-${cor}-200)
  safelist: ['border-amber-200', 'border-t-amber-600', 'border-indigo-200', 'border-t-indigo-600'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'Helvetica Neue', 'Arial', 'sans-serif'],
      },
      boxShadow: {
        '2xs': '0 1px rgb(0 0 0 / 0.05)',
        xs: '0 1px 2px 0 rgb(0 0 0 / 0.05)',
      },
      backdropBlur: { xs: '2px' },
      minWidth: { 8: '2rem' },
      keyframes: {
        'scale-in': { '0%': { opacity: '0', transform: 'scale(.96)' }, '100%': { opacity: '1', transform: 'scale(1)' } },
      },
      animation: { 'scale-in': 'scale-in .15s ease-out' },
    },
  },
};

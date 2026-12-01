/**
 * 3ª Etapa - Tela de Consulta com RAG (simples, semântica ou as duas lado a lado).
 */
(() => {
  const STORAGE_KEY_GEMINI = 'gemini_api_key'; // mesma chave volátil usada na tela de extração

  const MODOS = {
    simples: {
      titulo: 'RAG Simples',
      subtitulo: 'Busca por palavras-chave (TF-IDF)',
      icone: 'text-search',
      cor: 'amber',
      cabecalho: 'bg-amber-50 border-amber-200 text-amber-900',
      badge: 'bg-amber-600',
      barra: 'bg-amber-500',
    },
    semantico: {
      titulo: 'RAG Semântico',
      subtitulo: 'Busca por significado (embeddings + similaridade de cosseno)',
      icone: 'brain',
      cor: 'indigo',
      cabecalho: 'bg-indigo-50 border-indigo-200 text-indigo-900',
      badge: 'bg-indigo-600',
      barra: 'bg-indigo-500',
    },
  };

  const ORIGENS = {
    movimento: 'Conta', pessoa: 'Pessoa', classificacao: 'Classificação', resumo: 'Resumo',
  };

  const $ = id => document.getElementById(id);
  const form = $('form-pergunta');
  const inputPergunta = $('input-pergunta');
  const btnPerguntar = $('btn-perguntar');
  const grade = $('grade-resultados');
  const { escapar } = Comum;

  // ------------------------------------------------------------------
  // Chave do Gemini (sessionStorage)
  // ------------------------------------------------------------------
  const obterChave = () => (sessionStorage.getItem(STORAGE_KEY_GEMINI) || '').trim();

  function atualizarStatusChave() {
    const ativa = !!obterChave();
    $('label-chave').textContent = ativa ? 'Chave Gemini Ativa' : 'Configurar Chave Gemini';
    $('btn-chave').className = 'flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium transition border ' +
      (ativa ? 'bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100'
             : 'bg-amber-50 text-amber-800 border-amber-200 hover:bg-amber-100');
    $('dot-chave').className = 'w-2 h-2 rounded-full ' + (ativa ? 'bg-emerald-500' : 'bg-amber-500 animate-pulse');
    $('btn-remover-chave').classList.toggle('hidden', !ativa);
    if (!ativa) $('card-chave').classList.remove('hidden');
  }

  $('btn-chave').addEventListener('click', () => {
    $('card-chave').classList.toggle('hidden');
    $('input-chave').focus();
  });

  $('form-chave').addEventListener('submit', e => {
    e.preventDefault();
    const chave = $('input-chave').value.trim();
    if (chave.length < 20) return Comum.alerta('Informe uma chave de API do Gemini válida.', 'erro');
    sessionStorage.setItem(STORAGE_KEY_GEMINI, chave);
    $('input-chave').value = '';
    $('card-chave').classList.add('hidden');
    Comum.limparAlerta();
    atualizarStatusChave();
  });

  $('btn-remover-chave').addEventListener('click', () => {
    sessionStorage.removeItem(STORAGE_KEY_GEMINI);
    atualizarStatusChave();
  });

  function exigirChave() {
    if (obterChave()) return true;
    $('card-chave').classList.remove('hidden');
    $('input-chave').focus();
    Comum.alerta('Informe sua chave de API do Gemini para fazer consultas.', 'erro');
    return false;
  }

  const cabecalhosGemini = () => ({ 'X-Gemini-API-Key': obterChave() });

  // ------------------------------------------------------------------
  // Índice semântico
  // ------------------------------------------------------------------
  async function carregarStatusIndice() {
    try {
      const s = await Comum.api('/api/rag/status');
      const pend = s.pendentes ? ` · <b class="text-amber-700">${s.pendentes} pendente(s)</b> (indexados automaticamente na próxima consulta semântica)` : ' · atualizado';
      $('status-indice').innerHTML =
        `Índice semântico: <b>${s.indexados}</b> de <b>${s.documentos}</b> documentos com embedding${pend} · modelo ${escapar(s.modelo)}`;
    } catch (e) {
      $('status-indice').textContent = `Não foi possível verificar o índice: ${e.message}`;
    }
  }

  $('btn-indexar').addEventListener('click', async () => {
    if (!exigirChave()) return;
    const btn = $('btn-indexar');
    btn.disabled = true;
    $('status-indice').textContent = 'Gerando embeddings dos documentos do banco...';
    try {
      const r = await Comum.api('/api/rag/indexar', { method: 'POST', headers: cabecalhosGemini() });
      Comum.alerta(`Índice atualizado: ${r.novos} novo(s), ${r.atualizados} atualizado(s), ${r.removidos} removido(s) — ${r.documentos} documentos no total.`);
    } catch (e) {
      Comum.alerta(e.message, 'erro');
    } finally {
      btn.disabled = false;
      carregarStatusIndice();
    }
  });

  // ------------------------------------------------------------------
  // Markdown simples e seguro (a resposta do LLM é escapada antes)
  // ------------------------------------------------------------------
  function inline(texto) {
    return escapar(texto)
      .replace(/\*\*(.+?)\*\*/g, '<strong class="font-semibold text-slate-900">$1</strong>')
      .replace(/(^|[^*])\*(?!\s)(.+?)\*(?!\*)/g, '$1<em>$2</em>')
      .replace(/`([^`]+)`/g, '<code class="px-1 py-0.5 bg-slate-100 rounded text-[0.85em]">$1</code>');
  }

  function markdown(texto) {
    const html = [];
    let lista = null;
    const fecharLista = () => { if (lista) { html.push(`</${lista}>`); lista = null; } };
    for (const linhaBruta of String(texto || '').split('\n')) {
      const linha = linhaBruta.trimEnd();
      let m;
      if (!linha.trim()) { fecharLista(); continue; }
      if ((m = linha.match(/^\s*#{1,6}\s+(.*)$/))) {
        fecharLista();
        html.push(`<h4 class="font-semibold text-slate-900 mt-3 mb-1">${inline(m[1])}</h4>`);
      } else if ((m = linha.match(/^(\s*)[-*•]\s+(.*)$/))) {
        if (lista !== 'ul') { fecharLista(); html.push('<ul class="list-disc pl-5 space-y-1 my-2">'); lista = 'ul'; }
        html.push(`<li${m[1].length >= 2 ? ' class="ml-4"' : ''}>${inline(m[2])}</li>`);
      } else if ((m = linha.match(/^\s*\d+[.)]\s+(.*)$/))) {
        if (lista !== 'ol') { fecharLista(); html.push('<ol class="list-decimal pl-5 space-y-1 my-2">'); lista = 'ol'; }
        html.push(`<li>${inline(m[1])}</li>`);
      } else {
        fecharLista();
        html.push(`<p class="my-2">${inline(linha)}</p>`);
      }
    }
    fecharLista();
    return html.join('');
  }

  // ------------------------------------------------------------------
  // Cards de resultado
  // ------------------------------------------------------------------
  function cardCarregando(modo) {
    const c = MODOS[modo];
    return `
      <article id="card-${modo}" class="bg-white rounded-2xl border border-slate-200/90 shadow-sm overflow-hidden flex flex-col">
        ${cabecalhoCard(modo)}
        <div class="p-6 flex flex-col items-center justify-center gap-3 text-xs text-slate-500 min-h-[180px]">
          <div class="w-7 h-7 border-[3px] border-${c.cor}-200 border-t-${c.cor}-600 rounded-full animate-spin"></div>
          <span>${modo === 'simples' ? 'Buscando por palavras-chave no banco...' : 'Gerando embedding da pergunta e buscando por similaridade...'}</span>
          <span class="text-slate-400">depois o Gemini elabora a resposta</span>
        </div>
      </article>`;
  }

  function cabecalhoCard(modo, extra = '') {
    const c = MODOS[modo];
    return `
      <div class="flex items-center justify-between gap-2 px-5 py-3 border-b ${c.cabecalho}">
        <div class="flex items-center gap-2">
          <span class="w-7 h-7 rounded-lg ${c.badge} text-white flex items-center justify-center"><i data-lucide="${c.icone}" class="w-4 h-4"></i></span>
          <div>
            <div class="text-sm font-bold">${c.titulo}</div>
            <div class="text-[11px] opacity-75">${c.subtitulo}</div>
          </div>
        </div>
        ${extra}
      </div>`;
  }

  function formatarScore(modo, score, maximo) {
    if (modo === 'semantico') return `${(score * 100).toFixed(1)}% similar`;
    return `${score.toFixed(2)} pts`;
  }

  function larguraBarra(modo, score, maximo) {
    if (modo === 'semantico') return Math.max(4, Math.min(100, score * 100));
    return maximo > 0 ? Math.max(4, (score / maximo) * 100) : 0;
  }

  function cardResultado(r) {
    const c = MODOS[r.modo];
    const maximo = Math.max(0, ...r.fontes.map(f => f.score));
    const tempo = `<span class="text-[11px] font-medium opacity-80 whitespace-nowrap">${((r.tempo_busca_ms + r.tempo_llm_ms) / 1000).toFixed(1)} s</span>`;

    let detalheBusca = '';
    if (r.modo === 'simples') {
      detalheBusca = `<div class="flex flex-wrap items-center gap-1"><span class="text-slate-500">Palavras-chave:</span>${
        (r.termos || []).length
          ? r.termos.map(t => `<span class="px-1.5 py-0.5 bg-amber-100 text-amber-800 rounded font-mono">${escapar(t)}</span>`).join('')
          : '<span class="italic">nenhuma</span>'
      }</div>`;
    } else if (r.indexacao) {
      const ix = r.indexacao;
      const mudou = ix.novos + ix.atualizados + ix.removidos;
      detalheBusca = `<div class="text-slate-500">Índice: ${ix.documentos} documentos (${escapar(ix.modelo)})${
        mudou ? ` · sincronizado agora: ${ix.novos} novo(s), ${ix.atualizados} atualizado(s), ${ix.removidos} removido(s)` : ' · já atualizado'
      }</div>`;
    }

    const fontes = r.fontes.length
      ? r.fontes.map((f, i) => `
          <details class="group border border-slate-200 rounded-lg">
            <summary class="flex items-center gap-2 px-3 py-2 cursor-pointer list-none text-[11px]">
              <span class="font-bold text-slate-400 w-4">${i + 1}</span>
              <span class="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-semibold">${escapar(ORIGENS[f.origem] || f.origem)}</span>
              <span class="flex-1 truncate text-slate-700 font-medium" title="${escapar(f.titulo)}">${escapar(f.titulo)}</span>
              <span class="w-16 h-1.5 bg-slate-100 rounded-full overflow-hidden hidden sm:block">
                <span class="block h-full ${c.barra}" style="width:${larguraBarra(r.modo, f.score, maximo)}%"></span>
              </span>
              <span class="font-mono text-slate-500 whitespace-nowrap">${formatarScore(r.modo, f.score, maximo)}</span>
              <i data-lucide="chevron-down" class="w-3.5 h-3.5 text-slate-400 group-open:rotate-180 transition"></i>
            </summary>
            <pre class="px-3 pb-3 text-[11px] text-slate-600 whitespace-pre-wrap font-sans leading-relaxed">${escapar(f.texto)}</pre>
          </details>`).join('')
      : '<p class="text-[11px] italic text-slate-500">Nenhum documento relevante foi recuperado.</p>';

    return `
      <article id="card-${r.modo}" class="bg-white rounded-2xl border border-slate-200/90 shadow-sm overflow-hidden flex flex-col">
        ${cabecalhoCard(r.modo, tempo)}
        <div class="px-5 pt-4 pb-2 text-sm text-slate-700 leading-relaxed">${markdown(r.resposta)}</div>
        <div class="px-5 pb-4 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-400">
          <span class="flex items-center gap-1"><i data-lucide="cpu" class="w-3 h-3"></i>${escapar(r.modelo)}</span>
          <span>busca ${r.tempo_busca_ms} ms</span>
          <span>geração ${(r.tempo_llm_ms / 1000).toFixed(1)} s</span>
        </div>
        <div class="mt-auto px-5 py-4 bg-slate-50 border-t border-slate-100 space-y-2.5 text-[11px]">
          ${detalheBusca}
          <div class="font-semibold text-slate-600 flex items-center gap-1.5">
            <i data-lucide="files" class="w-3.5 h-3.5"></i> Documentos recuperados do banco (${r.fontes.length}) — contexto enviado ao LLM
          </div>
          <div class="space-y-1.5">${fontes}</div>
        </div>
      </article>`;
  }

  function cardErro(modo, mensagem) {
    return `
      <article id="card-${modo}" class="bg-white rounded-2xl border border-red-200 shadow-sm overflow-hidden">
        ${cabecalhoCard(modo)}
        <div class="p-5 flex items-start gap-2 text-xs text-red-700">
          <i data-lucide="alert-circle" class="w-4 h-4 flex-shrink-0"></i><span>${escapar(mensagem)}</span>
        </div>
      </article>`;
  }

  function substituirCard(modo, html) {
    const atual = $(`card-${modo}`);
    if (atual) atual.outerHTML = html;
    if (window.lucide) lucide.createIcons();
  }

  // ------------------------------------------------------------------
  // Envio da pergunta
  // ------------------------------------------------------------------
  async function consultar(modo, pergunta) {
    try {
      const r = await Comum.api('/api/rag/perguntar', {
        method: 'POST',
        headers: cabecalhosGemini(),
        body: { pergunta, modo },
      });
      substituirCard(modo, cardResultado(r));
    } catch (e) {
      substituirCard(modo, cardErro(modo, e.message));
    }
  }

  form.addEventListener('submit', async e => {
    e.preventDefault();
    Comum.limparAlerta();
    const pergunta = inputPergunta.value.trim();
    if (pergunta.length < 3) return Comum.alerta('Digite uma pergunta com pelo menos 3 caracteres.', 'erro');
    if (!exigirChave()) return;

    const modoSelecionado = form.querySelector('input[name="modo"]:checked').value;
    const modos = modoSelecionado === 'comparar' ? ['simples', 'semantico'] : [modoSelecionado];

    $('pergunta-exibida').textContent = pergunta;
    grade.className = 'grid gap-5 items-start ' + (modos.length > 1 ? 'lg:grid-cols-2' : 'max-w-3xl mx-auto');
    grade.innerHTML = modos.map(cardCarregando).join('');
    $('resultados').classList.remove('hidden');
    if (window.lucide) lucide.createIcons();

    btnPerguntar.disabled = true;
    try {
      await Promise.all(modos.map(m => consultar(m, pergunta)));
    } finally {
      btnPerguntar.disabled = false;
      if (modos.includes('semantico')) carregarStatusIndice();
    }
  });

  inputPergunta.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) form.requestSubmit();
  });
  inputPergunta.addEventListener('input', () => { $('contador').textContent = inputPergunta.value.length; });

  document.querySelectorAll('.exemplo').forEach(btn => btn.addEventListener('click', () => {
    inputPergunta.value = btn.textContent.trim();
    $('contador').textContent = inputPergunta.value.length;
    inputPergunta.focus();
  }));

  atualizarStatusChave();
  carregarStatusIndice();
})();

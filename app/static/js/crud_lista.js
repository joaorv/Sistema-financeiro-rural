/**
 * Listagem genérica dos cadastros, conforme a recomendação de layout:
 *  - tabela começa vazia;
 *  - dados carregados pela Busca ou pelo botão TODOS (respeitando os filtros de tipo e situação);
 *  - ordenação ao clicar no cabeçalho de cada coluna (vale para TODOS os registros, não só a página);
 *  - busca por mais de um elemento (texto em vários campos + tipo + situação);
 *  - ações Editar / Excluir (lógico -> INATIVO) e Reativar para os inativos;
 *  - paginação (10 / 25 / 50 / 100 por página, escolha lembrada no navegador).
 *
 * Cada página define window.CRUD = { endpoint, rotaForm, nome, colunas: [{ campo, titulo, valor?, html? }] }
 */
document.addEventListener('DOMContentLoaded', () => {
  const cfg = window.CRUD;
  const inputBusca = document.getElementById('filtro-busca');
  const selectTipo = document.getElementById('filtro-tipo');
  const selectStatus = document.getElementById('filtro-status');
  const cabecalho = document.getElementById('tabela-cabecalho');
  const corpo = document.getElementById('tabela-corpo');
  const contador = document.getElementById('contador-registros');
  const paginacao = document.getElementById('paginacao');
  const selectPorPagina = document.getElementById('por-pagina');
  const paginacaoInfo = document.getElementById('paginacao-info');
  const paginacaoBotoes = document.getElementById('paginacao-botoes');

  const OPCOES_POR_PAGINA = [10, 25, 50, 100];
  const CHAVE_POR_PAGINA = 'crud_por_pagina';

  let registros = [];
  let registrosOrdenados = [];   // cache da ordenação atual (evita reordenar a cada troca de página)
  let ordenacao = { campo: null, asc: true };
  let ultimoFiltro = null;
  let pagina = 1;
  let porPagina = lerPorPagina();

  const valorDe = (col, r) => (col.valor ? col.valor(r) : r[col.campo]);
  const vazio = (msg, icone = 'inbox') => `
    <tr><td colspan="${cfg.colunas.length + 1}" class="px-4 py-12 text-center text-sm text-slate-500">
      <div class="flex flex-col items-center gap-2">
        <span class="w-10 h-10 rounded-full bg-slate-100 text-slate-400 flex items-center justify-center"><i data-lucide="${icone}" class="w-5 h-5"></i></span>
        ${msg}
      </div>
    </td></tr>`;

  function lerPorPagina() {
    const salvo = parseInt(localStorage.getItem(CHAVE_POR_PAGINA), 10);
    return OPCOES_POR_PAGINA.includes(salvo) ? salvo : 10;
  }

  const totalPaginas = () => Math.max(1, Math.ceil(registros.length / porPagina));

  // ---------- Formatação visual de colunas especiais (mesmo texto, apresentado como etiqueta) ----------
  const CORES_TIPO = {
    'A PAGAR': 'bg-rose-50 text-rose-700 ring-rose-200',
    'A RECEBER': 'bg-sky-50 text-sky-700 ring-sky-200',
    FORNECEDOR: 'bg-amber-50 text-amber-800 ring-amber-200',
    CLIENTE: 'bg-sky-50 text-sky-700 ring-sky-200',
    FATURADO: 'bg-violet-50 text-violet-700 ring-violet-200',
    DESPESA: 'bg-rose-50 text-rose-700 ring-rose-200',
    RECEITA: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  };

  function celula(col, r) {
    const v = valorDe(col, r);
    if (col.html) return v;
    if (col.campo === 'status' && v) {
      const ativo = v === 'ATIVO';
      return `<span class="etiqueta ${ativo ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : 'bg-slate-100 text-slate-500 ring-slate-200'}">
                <span class="w-1.5 h-1.5 rounded-full ${ativo ? 'bg-emerald-500' : 'bg-slate-400'}"></span>${Comum.escapar(v)}</span>`;
    }
    if (col.campo === 'tipo' && CORES_TIPO[v]) {
      return `<span class="etiqueta ${CORES_TIPO[v]}">${Comum.escapar(v)}</span>`;
    }
    if (col.campo === 'id') return `<span class="font-mono text-slate-400">${Comum.escapar(v ?? '-')}</span>`;
    if (col.campo === 'valor_total') return `<span class="font-semibold text-slate-900 whitespace-nowrap">${Comum.escapar(v ?? '-')}</span>`;
    return Comum.escapar(v ?? '-');
  }

  // ---------- Cabeçalho com indexação (ordenação) por coluna ----------
  function renderizarCabecalho() {
    cabecalho.innerHTML = cfg.colunas.map(col => {
      const ativo = ordenacao.campo === col.campo;
      const seta = ativo ? (ordenacao.asc ? '▲' : '▼') : '↕';
      return `<th data-campo="${col.campo}" scope="col" title="Ordenar por ${Comum.escapar(col.titulo)}"
                  class="cursor-pointer select-none whitespace-nowrap hover:text-emerald-700 ${ativo ? 'text-emerald-700' : ''}">
                ${Comum.escapar(col.titulo)} <span class="text-[9px] ${ativo ? '' : 'opacity-30'}">${seta}</span>
              </th>`;
    }).join('') + '<th scope="col" class="text-right">Ações</th>';

    cabecalho.querySelectorAll('th[data-campo]').forEach(th => {
      th.addEventListener('click', () => {
        const campo = th.dataset.campo;
        ordenacao = { campo, asc: ordenacao.campo === campo ? !ordenacao.asc : true };
        pagina = 1;
        registrosOrdenados = ordenar(registros);
        renderizarCabecalho();
        renderizarLinhas();
      });
    });
  }

  function ordenar(lista) {
    if (!ordenacao.campo) return lista;
    const col = cfg.colunas.find(c => c.campo === ordenacao.campo);
    const chave = col.ordenar || ((r) => valorDe(col, r));
    // Calcula a chave de cada registro uma única vez (mais rápido que recalcular a cada comparação)
    const colador = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' });
    return lista
      .map(r => ({ r, k: chave(r) ?? '' }))
      .sort((a, b) => {
        const va = a.k, vb = b.k;
        const res = (typeof va === 'number' && typeof vb === 'number')
          ? va - vb
          : colador.compare(String(va), String(vb));
        return ordenacao.asc ? res : -res;
      })
      .map(x => x.r);
  }

  // ---------- Linhas (somente as da página atual) ----------
  function renderizarLinhas() {
    contador.textContent = ultimoFiltro ? `${registros.length} registro(s)` : '';
    if (!ultimoFiltro) {
      corpo.innerHTML = vazio('Nenhum registro carregado. Utilize a busca ou clique em "Todos".', 'search');
      renderizarPaginacao();
      if (window.lucide) lucide.createIcons({ root: corpo });
      return;
    }
    if (registros.length === 0) {
      corpo.innerHTML = vazio('Nenhum registro encontrado.');
      renderizarPaginacao();
      if (window.lucide) lucide.createIcons({ root: corpo });
      return;
    }
    pagina = Math.min(Math.max(1, pagina), totalPaginas());
    const inicio = (pagina - 1) * porPagina;
    const visiveis = registrosOrdenados.slice(inicio, inicio + porPagina);

    corpo.innerHTML = visiveis.map(r => {
      const celulas = cfg.colunas.map(col => `<td>${celula(col, r)}</td>`).join('');
      const inativo = r.status === 'INATIVO';
      const acoes = inativo
        ? `<button data-acao="reativar" data-id="${r.id}" class="btn-acao bg-emerald-50 text-emerald-700 hover:bg-emerald-100 ring-emerald-200"><i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i>Reativar</button>`
        : `<a href="${cfg.rotaForm}/${r.id}/editar" title="Editar" aria-label="Editar registro ${r.id}" class="btn-acao bg-white text-slate-700 hover:bg-slate-50 hover:text-emerald-700 ring-slate-200"><i data-lucide="pencil" class="w-3.5 h-3.5"></i><span class="hidden 2xl:inline">Editar</span></a>
           <button data-acao="excluir" data-id="${r.id}" title="Excluir" aria-label="Excluir registro ${r.id}" class="btn-acao bg-white text-red-600 hover:bg-red-50 ring-red-200"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i><span class="hidden 2xl:inline">Excluir</span></button>`;
      return `<tr class="${inativo ? 'opacity-60' : ''}">
                ${celulas}
                <td class="text-right whitespace-nowrap"><div class="inline-flex gap-1.5">${acoes}</div></td>
              </tr>`;
    }).join('');
    renderizarPaginacao();
    if (window.lucide) lucide.createIcons({ root: corpo });
  }

  // ---------- Paginação ----------
  function numerosPaginas(atual, total) {
    // Ex.: 1 … 4 5 [6] 7 8 … 22
    const paginas = new Set([1, total, atual - 1, atual, atual + 1]);
    if (atual <= 3) [2, 3, 4].forEach(p => paginas.add(p));
    if (atual >= total - 2) [total - 1, total - 2, total - 3].forEach(p => paginas.add(p));
    const lista = [...paginas].filter(p => p >= 1 && p <= total).sort((a, b) => a - b);
    const resultado = [];
    lista.forEach((p, i) => {
      if (i > 0 && p - lista[i - 1] > 1) resultado.push('…');
      resultado.push(p);
    });
    return resultado;
  }

  function botaoPagina(rotulo, alvo, { ativo = false, desabilitado = false, titulo = '' } = {}) {
    const classes = ativo
      ? 'bg-emerald-600 text-white ring-emerald-600 font-semibold'
      : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50 hover:text-emerald-700';
    return `<button type="button" data-pagina="${alvo}" ${desabilitado ? 'disabled' : ''} ${ativo ? 'aria-current="page"' : ''}
              title="${titulo}" aria-label="${titulo || `Página ${alvo}`}"
              class="min-w-8 h-8 px-2 inline-flex items-center justify-center rounded-lg ring-1 ring-inset transition disabled:opacity-40 disabled:pointer-events-none ${classes}">${rotulo}</button>`;
  }

  function renderizarPaginacao() {
    const temDados = ultimoFiltro && registros.length > 0;
    paginacao.classList.toggle('hidden', !temDados);
    paginacao.classList.toggle('flex', !!temDados);
    if (!temDados) return;

    const total = totalPaginas();
    const inicio = (pagina - 1) * porPagina + 1;
    const fim = Math.min(pagina * porPagina, registros.length);
    paginacaoInfo.textContent = `Exibindo ${inicio}–${fim} de ${registros.length} · Página ${pagina} de ${total}`;

    const icone = (nome) => `<i data-lucide="${nome}" class="w-4 h-4"></i>`;
    paginacaoBotoes.innerHTML = [
      botaoPagina(icone('chevrons-left'), 1, { desabilitado: pagina === 1, titulo: 'Primeira página' }),
      botaoPagina(icone('chevron-left'), pagina - 1, { desabilitado: pagina === 1, titulo: 'Página anterior' }),
      ...numerosPaginas(pagina, total).map(p => (p === '…'
        ? '<span class="px-1 text-slate-400">…</span>'
        : botaoPagina(p, p, { ativo: p === pagina }))),
      botaoPagina(icone('chevron-right'), pagina + 1, { desabilitado: pagina === total, titulo: 'Próxima página' }),
      botaoPagina(icone('chevrons-right'), total, { desabilitado: pagina === total, titulo: 'Última página' }),
    ].join('');
    if (window.lucide) lucide.createIcons({ root: paginacaoBotoes });
  }

  paginacaoBotoes.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-pagina]');
    if (!btn || btn.disabled) return;
    pagina = parseInt(btn.dataset.pagina, 10);
    renderizarLinhas();
    corpo.closest('section').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  selectPorPagina.value = String(porPagina);
  selectPorPagina.addEventListener('change', () => {
    porPagina = parseInt(selectPorPagina.value, 10) || 10;
    localStorage.setItem(CHAVE_POR_PAGINA, String(porPagina));
    pagina = 1;
    renderizarLinhas();
  });

  // ---------- Carregamento ----------
  async function carregar(filtro, { manterPagina = false } = {}) {
    Comum.limparAlerta();
    const params = new URLSearchParams();
    Object.entries(filtro).forEach(([k, v]) => { if (v) params.append(k, v); });
    if (!manterPagina) {
      corpo.innerHTML = vazio('Carregando...', 'loader-2');
      if (window.lucide) lucide.createIcons({ root: corpo });
    }
    try {
      registros = await Comum.api(`${cfg.endpoint}?${params}`);
      ultimoFiltro = filtro;
    } catch (err) {
      registros = [];
      ultimoFiltro = null;
      Comum.alerta(err.message, 'erro');
    }
    registrosOrdenados = ordenar(registros);
    if (!manterPagina) pagina = 1;
    renderizarLinhas();
  }

  function filtroAtual() {
    return {
      busca: inputBusca.value.trim(),
      tipo: selectTipo ? selectTipo.value : '',
      status: selectStatus.value,
    };
  }

  document.getElementById('btn-buscar').addEventListener('click', () => carregar(filtroAtual()));
  inputBusca.addEventListener('keydown', (e) => { if (e.key === 'Enter') carregar(filtroAtual()); });

  // TODOS: limpa o texto de busca e carrega todos os registros com os filtros atuais
  document.getElementById('btn-todos').addEventListener('click', () => {
    inputBusca.value = '';
    carregar(filtroAtual());
  });

  // Excluir (lógico) / Reativar — permanece na mesma página após recarregar
  corpo.addEventListener('click', async (e) => {
    const btn = e.target.closest('button[data-acao]');
    if (!btn) return;
    const id = btn.dataset.id;
    try {
      let mensagem;
      if (btn.dataset.acao === 'excluir') {
        if (!confirm(`Deseja excluir (inativar) este registro de ${cfg.nome}? Ele poderá ser reativado depois.`)) return;
        await Comum.api(`${cfg.endpoint}/${id}`, { method: 'DELETE' });
        mensagem = `Registro ${id} inativado com sucesso.`;
      } else {
        await Comum.api(`${cfg.endpoint}/${id}/reativar`, { method: 'POST' });
        mensagem = `Registro ${id} reativado com sucesso.`;
      }
      await carregar(ultimoFiltro || filtroAtual(), { manterPagina: true });
      Comum.alerta(mensagem, 'sucesso');
    } catch (err) {
      Comum.alerta(err.message, 'erro');
    }
  });

  renderizarCabecalho();
  renderizarLinhas();
});

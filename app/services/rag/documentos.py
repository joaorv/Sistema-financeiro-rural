"""
Transforma os registros do banco em "documentos" de texto em linguagem natural.

Os mesmos documentos alimentam os dois modos de busca (simples e semântica), então a
diferença entre eles fica apenas na forma de RECUPERAR os documentos relevantes.
Somente registros ATIVOS entram (INATIVO = excluído logicamente).
"""
import hashlib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.models import STATUS_ATIVO, Classificacao, MovimentoContas, Pessoa

MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]

TIPO_MOVIMENTO = {"APAGAR": "A PAGAR", "ARECEBER": "A RECEBER"}

# Identificadores fixos dos documentos de resumo (origem = "resumo")
RESUMO_GERAL, RESUMO_CLASSIFICACAO, RESUMO_PESSOA, RESUMO_FATURADO, RESUMO_MES, RESUMO_PARCELAS = range(1, 7)


@dataclass
class Documento:
    origem: str  # movimento | pessoa | classificacao | resumo
    origem_id: int
    titulo: str
    texto: str
    _normalizado: Optional[str] = field(default=None, repr=False)

    @property
    def chave(self) -> str:
        return f"{self.origem}:{self.origem_id}"

    @property
    def hash(self) -> str:
        return hashlib.sha256(self.texto.encode("utf-8")).hexdigest()

    @property
    def normalizado(self) -> str:
        if self._normalizado is None:
            self._normalizado = normalizar(self.texto)
        return self._normalizado


# ---------------------------------------------------------------------
# Formatação
# ---------------------------------------------------------------------
def normalizar(texto: str) -> str:
    """Minúsculas e sem acentos (busca 'manutencao' encontra 'MANUTENÇÃO')."""
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return sem_acento.lower()


def moeda(valor) -> str:
    v = Decimal(valor or 0)
    texto = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def data_br(d: Optional[date]) -> str:
    return d.strftime("%d/%m/%Y") if d else "não informada"


def data_extenso(d: Optional[date]) -> str:
    """15/03/2026 (março de 2026) - o mês por extenso ajuda a busca por palavras."""
    return f"{data_br(d)} ({MESES[d.month - 1]} de {d.year})" if d else "data não informada"


def documento_formatado(doc: Optional[str]) -> str:
    d = re.sub(r"\D", "", doc or "")
    if len(d) == 11:
        return f"CPF {d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"CNPJ {d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return f"documento {doc}" if doc else "sem documento"


def _pessoa_curta(p: Optional[Pessoa]) -> str:
    if not p:
        return "não informado"
    fantasia = f" (nome fantasia {p.fantasia})" if p.fantasia else ""
    return f"{p.razao_social}{fantasia}, {documento_formatado(p.documento)}"


def _parcelas_ativas(m: MovimentoContas):
    return [p for p in m.parcelas if p.status == STATUS_ATIVO]


# ---------------------------------------------------------------------
# Documentos por registro
# ---------------------------------------------------------------------
def _doc_movimento(m: MovimentoContas) -> Documento:
    tipo = TIPO_MOVIMENTO.get(m.tipo, m.tipo)
    papel = "Fornecedor" if m.tipo == "APAGAR" else "Cliente"
    classes = ", ".join(f"{c.descricao} ({c.tipo.lower()})" for c in m.classificacoes) or "sem classificação"
    parcelas = _parcelas_ativas(m)
    pago = sum((p.valor_pago or 0) for p in parcelas)
    saldo = sum((p.valor_saldo or 0) for p in parcelas)
    linhas_parcelas = [
        f"  - Parcela {p.identificacao}: vencimento {data_extenso(p.data_vencimento)}, "
        f"valor {moeda(p.valor_parcela)}, pago {moeda(p.valor_pago)}, saldo {moeda(p.valor_saldo)}"
        for p in parcelas
    ]
    texto = "\n".join([
        f"Conta {tipo} (movimento ID {m.id}) - Nota fiscal nº {m.numero_nota_fiscal or 'não informado'}.",
        f"Data de emissão: {data_extenso(m.data_emissao)}.",
        f"{papel}: {_pessoa_curta(m.pessoa)}.",
        f"Faturado: {_pessoa_curta(m.faturado)}.",
        f"Classificação: {classes}.",
        f"Descrição dos produtos/serviços: {m.descricao or 'não informada'}.",
        f"Valor total: {moeda(m.valor_total)}. Total pago: {moeda(pago)}. Saldo em aberto: {moeda(saldo)}.",
        f"Parcelas ({len(parcelas)}):",
        *linhas_parcelas,
    ])
    titulo = f"Conta {tipo} · NF {m.numero_nota_fiscal or '-'} · {m.pessoa.razao_social if m.pessoa else '-'}"
    return Documento("movimento", m.id, titulo, texto)


def _totais(movs: List[MovimentoContas]) -> str:
    total = sum((m.valor_total or 0) for m in movs)
    saldo = sum((p.valor_saldo or 0) for m in movs for p in _parcelas_ativas(m))
    return f"{len(movs)} conta(s), valor total {moeda(total)}, saldo em aberto {moeda(saldo)}"


def _doc_pessoa(p: Pessoa, movs_como_pessoa: List[MovimentoContas], movs_como_faturado: List[MovimentoContas]) -> Documento:
    linhas = [
        f"{p.tipo.capitalize()}: {p.razao_social} (pessoa ID {p.id}).",
        f"Nome fantasia: {p.fantasia or 'não informado'}. {documento_formatado(p.documento)}.",
    ]
    if movs_como_pessoa:
        linhas.append(f"Contas lançadas como fornecedor/cliente: {_totais(movs_como_pessoa)}.")
        notas = ", ".join(f"NF {m.numero_nota_fiscal or '-'} ({moeda(m.valor_total)})" for m in movs_como_pessoa[:20])
        linhas.append(f"Notas: {notas}.")
    if movs_como_faturado:
        linhas.append(f"Contas em que é o faturado: {_totais(movs_como_faturado)}.")
    if not movs_como_pessoa and not movs_como_faturado:
        linhas.append("Ainda não possui contas lançadas.")
    return Documento("pessoa", p.id, f"{p.tipo.capitalize()} · {p.razao_social}", "\n".join(linhas))


def _doc_classificacao(c: Classificacao, movs: List[MovimentoContas]) -> Documento:
    linhas = [f"Classificação de {c.tipo.lower()}: {c.descricao} (classificação ID {c.id})."]
    if movs:
        linhas.append(f"Contas com esta classificação: {_totais(movs)}.")
        fornecedores = sorted({m.pessoa.razao_social for m in movs if m.pessoa})
        linhas.append(f"Fornecedores/clientes envolvidos: {', '.join(fornecedores)}.")
    else:
        linhas.append("Nenhuma conta lançada com esta classificação.")
    return Documento("classificacao", c.id, f"Classificação · {c.descricao}", "\n".join(linhas))


# ---------------------------------------------------------------------
# Documentos de resumo (agregações para perguntas de totais/rankings)
# ---------------------------------------------------------------------
def _ranking(grupos: Dict[str, List[MovimentoContas]]) -> List[str]:
    ordenado = sorted(grupos.items(), key=lambda kv: sum((m.valor_total or 0) for m in kv[1]), reverse=True)
    return [f"  {i}. {nome}: {_totais(movs)}" for i, (nome, movs) in enumerate(ordenado, start=1)]


def _docs_resumo(movs: List[MovimentoContas], pessoas: List[Pessoa]) -> List[Documento]:
    apagar = [m for m in movs if m.tipo == "APAGAR"]
    areceber = [m for m in movs if m.tipo == "ARECEBER"]
    datas = [m.data_emissao for m in movs if m.data_emissao]
    contagem = defaultdict(int)
    for p in pessoas:
        contagem[p.tipo] += 1

    geral = [
        "Resumo geral do banco de dados financeiro rural.",
        f"Contas a pagar: {_totais(apagar)}.",
        f"Contas a receber: {_totais(areceber)}.",
        f"Cadastros ativos: {contagem['FORNECEDOR']} fornecedor(es), {contagem['CLIENTE']} cliente(s), "
        f"{contagem['FATURADO']} faturado(s).",
    ]
    if datas:
        geral.append(f"Período das notas: de {data_br(min(datas))} a {data_br(max(datas))}.")

    por_classe, por_pessoa, por_faturado, por_mes = (defaultdict(list) for _ in range(4))
    for m in movs:
        for c in m.classificacoes:
            por_classe[f"{c.descricao} ({c.tipo.lower()})"].append(m)
        if m.pessoa:
            por_pessoa[f"{m.pessoa.razao_social} [{TIPO_MOVIMENTO.get(m.tipo, m.tipo).lower()}]"].append(m)
        if m.faturado:
            por_faturado[m.faturado.razao_social].append(m)
        if m.data_emissao:
            por_mes[(m.data_emissao.year, m.data_emissao.month)].append(m)

    meses = [
        f"  - {MESES[mes - 1]} de {ano}: a pagar {_totais([m for m in g if m.tipo == 'APAGAR'])}; "
        f"a receber {_totais([m for m in g if m.tipo == 'ARECEBER'])}"
        for (ano, mes), g in sorted(por_mes.items())
    ]

    abertas = sorted(
        ((m, p) for m in movs for p in _parcelas_ativas(m) if (p.valor_saldo or 0) > 0),
        key=lambda mp: mp[1].data_vencimento or date.max,
    )
    parcelas = [
        f"  - {data_br(p.data_vencimento)}: {TIPO_MOVIMENTO.get(m.tipo, m.tipo).lower()}, NF {m.numero_nota_fiscal or '-'}, "
        f"{m.pessoa.razao_social if m.pessoa else '-'}, parcela {p.identificacao}, saldo {moeda(p.valor_saldo)}"
        for m, p in abertas[:60]
    ]

    vazio = ["  (nenhum registro)"]
    return [
        Documento("resumo", RESUMO_GERAL, "Resumo geral", "\n".join(geral)),
        Documento("resumo", RESUMO_CLASSIFICACAO, "Totais por classificação (despesa/receita)",
                  "Totais e ranking de gastos/receitas por classificação (categoria), do maior para o menor valor:\n"
                  + "\n".join(_ranking(por_classe) or vazio)),
        Documento("resumo", RESUMO_PESSOA, "Totais por fornecedor/cliente",
                  "Totais e ranking por fornecedor/cliente, do maior para o menor valor:\n"
                  + "\n".join(_ranking(por_pessoa) or vazio)),
        Documento("resumo", RESUMO_FATURADO, "Totais por faturado",
                  "Totais e ranking por faturado (destinatário das notas), do maior para o menor valor:\n"
                  + "\n".join(_ranking(por_faturado) or vazio)),
        Documento("resumo", RESUMO_MES, "Totais por mês de emissão",
                  "Totais de contas por mês de emissão da nota fiscal:\n" + "\n".join(meses or vazio)),
        Documento("resumo", RESUMO_PARCELAS, "Parcelas em aberto por vencimento",
                  "Parcelas com saldo em aberto (não pagas), ordenadas pela data de vencimento:\n"
                  + "\n".join(parcelas or vazio)),
    ]


# ---------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------
def gerar_documentos(db: Session) -> List[Documento]:
    movs = list(db.scalars(
        select(MovimentoContas)
        .where(MovimentoContas.status == STATUS_ATIVO)
        .options(
            joinedload(MovimentoContas.pessoa),
            joinedload(MovimentoContas.faturado),
            selectinload(MovimentoContas.classificacoes),
            selectinload(MovimentoContas.parcelas),
        )
        .order_by(MovimentoContas.id)
    ).unique())
    pessoas = list(db.scalars(select(Pessoa).where(Pessoa.status == STATUS_ATIVO).order_by(Pessoa.id)))
    classes = list(db.scalars(
        select(Classificacao).where(Classificacao.status == STATUS_ATIVO).order_by(Classificacao.id)
    ))

    por_pessoa, por_faturado, por_classe = defaultdict(list), defaultdict(list), defaultdict(list)
    for m in movs:
        por_pessoa[m.pessoa_id].append(m)
        if m.faturado_id:
            por_faturado[m.faturado_id].append(m)
        for c in m.classificacoes:
            por_classe[c.id].append(m)

    docs: List[Documento] = [_doc_movimento(m) for m in movs]
    docs += [_doc_pessoa(p, por_pessoa[p.id], por_faturado[p.id]) for p in pessoas]
    docs += [_doc_classificacao(c, por_classe[c.id]) for c in classes]
    docs += _docs_resumo(movs, pessoas)
    return docs

"""
Geração (o "G" do RAG): o Gemini elabora a resposta usando SOMENTE os documentos recuperados.
Também concentra o cliente Gemini e a tradução de erros usados pelo RAG semântico.
"""
import logging
import time
from datetime import date
from typing import List, Tuple

from google import genai
from google.genai import errors, types

from app.services.erros import RegraNegocioError
from app.services.gemini_service import MODELOS, _redigir_chave
from app.services.rag.documentos import Documento

logger = logging.getLogger(__name__)

TIMEOUT_MS = 60_000

SYSTEM_PROMPT = """
Você é o assistente financeiro de um Sistema de Gestão Financeira Rural (agronegócio).
Responda à pergunta do usuário em português do Brasil usando EXCLUSIVAMENTE as informações
do CONTEXTO, que são registros recuperados do banco de dados (contas a pagar/receber, parcelas,
fornecedores, clientes, faturados, classificações de despesa/receita e resumos com totais).

Regras:
- Não invente dados. Se o contexto não tiver a informação, diga claramente que ela não foi
  encontrada nos registros recuperados e sugira como reformular a pergunta.
- Cite os dados que sustentam a resposta: nº da nota fiscal, fornecedor/cliente, datas e valores.
- Valores sempre no formato R$ 1.234,56; datas no formato DD/MM/AAAA.
- Se precisar somar ou comparar valores, faça a conta com cuidado e mostre o resultado.
- Para vencimentos, compare com a DATA DE HOJE informada (vencida = vencimento anterior a hoje e saldo > 0).
- Seja objetivo e organizado: comece com a resposta direta em uma ou duas frases e, se útil,
  detalhe em uma lista com marcadores. Use **negrito** para destacar números importantes.
  Não use tabelas.
"""


class RagErro(RegraNegocioError):
    """Erro do RAG convertido em resposta HTTP pelo handler de RegraNegocioError (main.py)."""


def criar_cliente(api_key: str) -> genai.Client:
    if not api_key:
        raise RagErro("Chave de API do Gemini não informada. Configure sua chave para consultar.", 400)
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


def traduzir_erro(e: Exception, api_key: str) -> RagErro:
    msg = _redigir_chave(str(e), api_key)
    codigo = getattr(e, "code", None)
    if codigo in (401, 403) or "API key" in msg or "API_KEY_INVALID" in msg:
        # 400 (e não 401): no frontend, 401 significa sessão expirada e redireciona ao login
        return RagErro("Chave de API do Gemini inválida ou sem permissão. Verifique sua chave.", 400)
    if codigo == 429 or "RESOURCE_EXHAUSTED" in msg:
        return RagErro("Limite de uso da chave do Gemini atingido. Aguarde alguns instantes e tente novamente.", 429)
    if codigo == 503 or "UNAVAILABLE" in msg:
        return RagErro("Os servidores do Gemini estão com alta demanda. Tente novamente em instantes.", 503)
    return RagErro(f"Falha ao consultar o Gemini: {msg[:200]}", 502)


def _montar_prompt(pergunta: str, documentos: List[Tuple[Documento, float]]) -> str:
    if documentos:
        blocos = [f"[Documento {i} - {doc.titulo}]\n{doc.texto}" for i, (doc, _score) in enumerate(documentos, start=1)]
        contexto = "\n\n".join(blocos)
    else:
        contexto = "(nenhum registro relevante foi encontrado no banco de dados)"
    return (
        f"DATA DE HOJE: {date.today().strftime('%d/%m/%Y')}\n\n"
        f"CONTEXTO (registros recuperados do banco):\n{contexto}\n\n"
        f"PERGUNTA DO USUÁRIO: {pergunta}"
    )


def gerar_resposta(api_key: str, pergunta: str, documentos: List[Tuple[Documento, float]]) -> Tuple[str, str]:
    """Retorna (resposta, modelo usado). Em 503/429/timeout tenta o próximo modelo da lista."""
    client = criar_cliente(api_key)
    prompt = _montar_prompt(pergunta, documentos)
    tentativas_erro: List[Tuple[str, RagErro]] = []

    for modelo in MODELOS:
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.2,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        if modelo.startswith("gemini-3"):
            config.thinking_config = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
        try:
            resposta = client.models.generate_content(model=modelo, contents=prompt, config=config)
            if resposta and resposta.text:
                return resposta.text.strip(), modelo
            erro = RagErro(f"{modelo}: resposta vazia", 502)
            tentativas_erro.append((modelo, erro))
            logger.warning("RAG: modelo %s falhou: resposta vazia", modelo)
        except errors.ClientError as e:
            erro = traduzir_erro(e, api_key)
            if erro.status_code == 400:  # chave inválida: não adianta tentar outro modelo
                raise erro
            tentativas_erro.append((modelo, erro))
            logger.warning("RAG: modelo %s falhou: %s", modelo, _redigir_chave(str(e), api_key)[:200])
        except Exception as e:  # 503, timeout, modelo indisponível...
            erro = traduzir_erro(e, api_key)
            tentativas_erro.append((modelo, erro))
            if erro.status_code == 503:
                time.sleep(1)
            logger.warning("RAG: modelo %s falhou: %s", modelo, _redigir_chave(str(e), api_key)[:200])

    if not tentativas_erro:
        raise RagErro("Falha ao consultar o Gemini: nenhum modelo configurado.", 502)

    for codigo_prioritario in (429, 503):
        for _modelo, err in tentativas_erro:
            if err.status_code == codigo_prioritario:
                raise err

    resumo = " ; ".join(f"{m}: {err.mensagem}" for m, err in tentativas_erro)
    if len(resumo) > 400:
        resumo = resumo[:397] + "..."
    raise RagErro(resumo, 502)

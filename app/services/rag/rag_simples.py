"""
RAG SIMPLES - recuperação léxica (por palavras-chave).

1. Extrai as palavras-chave da pergunta (sem acentos, sem stopwords, com "radical" simples).
2. Pontua cada documento do banco pelas palavras que ele contém, com peso TF-IDF
   (palavras raras, como o nome de um fornecedor, valem mais que palavras comuns).
3. Os documentos mais bem pontuados formam o contexto enviado ao LLM.

Não entende sinônimos: "adubo" não encontra "fertilizante" (é o que o RAG semântico resolve).
"""
import math
import re
from typing import List, Tuple

from app.services.rag.documentos import Documento, normalizar

STOPWORDS = set(normalizar("""
    a o as os um uma uns umas de do da dos das no na nos nas em por para pra com sem sob sobre
    e ou mas que se ao aos à às pelo pela pelos pelas este esta estes estas esse essa esses essas
    isso isto aquele aquela meu minha meus minhas seu sua seus suas nosso nossa
    eu voce voces ele ela eles elas nos me te lhe
    qual quais quanto quanta quantos quantas quando onde como quem porque porquê
    foi foram ser sao é era tem tenho temos tinha ha há existe existem esta estao
    mais menos muito pouco todo toda todos todas cada algum alguma alguns algumas
    me mostre mostrar liste listar informe diga dizer sabe saber gostaria quero queria
    favor pode poderia preciso ja ainda entre ate até desde já
    tivemos teve tiveram houve tenho temos fiz fizemos fez
    banco dados sistema registro registros
""").split())

# Perguntas de agregação: os documentos de resumo ganham um bônus
PALAVRAS_AGREGACAO = {
    "total", "totais", "soma", "somar", "quanto", "quantos", "quantas", "maior", "maiores", "menor",
    "menores", "ranking", "media", "resumo", "geral", "mais", "principal", "principais", "mes", "meses",
}

BONUS_RESUMO = 1.5


def _radical(palavra: str) -> str:
    """Radical bem simples: plural -> singular (fornecedores -> fornecedor, notas -> nota)."""
    if palavra == "meses":
        return "mes"
    for sufixo, troca in (("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"), ("res", "r"), ("zes", "z"), ("ns", "m")):
        if palavra.endswith(sufixo) and len(palavra) > len(sufixo) + 2:
            return palavra[: -len(sufixo)] + troca
    if palavra.endswith("s") and len(palavra) > 4:
        return palavra[:-1]
    return palavra


def extrair_termos(pergunta: str) -> List[str]:
    texto = normalizar(pergunta)
    termos: List[str] = []
    # Números (nº de nota, CNPJ, CPF) entram como sequência de dígitos inteira
    for numero in re.findall(r"\d[\d./-]*\d|\d", texto):
        digitos = re.sub(r"\D", "", numero)
        if digitos and digitos not in termos:
            termos.append(digitos)
    for palavra in re.findall(r"[a-z]+", texto):
        if len(palavra) < 3 or palavra in STOPWORDS:
            continue
        r = _radical(palavra)
        if r not in termos:
            termos.append(r)
    return termos


def _ocorrencias(termo: str, doc: Documento) -> int:
    texto = doc.normalizado
    if termo.isdigit():
        # compara também ignorando a pontuação de CNPJ/CPF/datas
        return texto.count(termo) or re.sub(r"[./-]", "", texto).count(termo)
    return texto.count(termo)


def buscar(pergunta: str, documentos: List[Documento], k: int = 6) -> Tuple[List[str], List[Tuple[Documento, float]]]:
    """Retorna (termos usados, [(documento, score)]) com os k mais relevantes."""
    termos = extrair_termos(pergunta)
    if not termos or not documentos:
        return termos, []

    n = len(documentos)
    df = {t: sum(1 for d in documentos if _ocorrencias(t, d) > 0) for t in termos}
    agregacao = bool(PALAVRAS_AGREGACAO & set(re.findall(r"[a-z]+", normalizar(pergunta))))

    pontuados = []
    for doc in documentos:
        score = 0.0
        for t in termos:
            tf = _ocorrencias(t, doc)
            if tf:
                idf = math.log((n + 1) / (df[t] + 0.5))
                score += (1 + math.log(tf)) * idf
        if score > 0 and agregacao and doc.origem == "resumo":
            score *= BONUS_RESUMO
        if score > 0:
            pontuados.append((doc, round(score, 3)))

    pontuados.sort(key=lambda x: x[1], reverse=True)
    return termos, pontuados[:k]

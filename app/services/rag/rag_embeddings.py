"""
RAG EMBEDDINGS - recuperação semântica.

Indexação: cada documento do banco vira um vetor (embedding) gerado pelo Gemini e guardado
na tabela `rag_embeddings`. A indexação é incremental: só documentos novos ou alterados
(hash diferente) são enviados ao Gemini; documentos que deixaram de existir são removidos.

Busca: a pergunta também vira um vetor e os documentos mais próximos por similaridade de
cosseno formam o contexto. Encontra registros pelo SIGNIFICADO: "gastos com adubo" chega em
"FERTILIZANTE NPK" / "INSUMOS AGRÍCOLAS" mesmo sem nenhuma palavra em comum.
"""
import hashlib
import json
import math
import os
from typing import Dict, List, Tuple

from google.genai import types
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import RagEmbedding
from app.services.rag.documentos import Documento, gerar_documentos
from app.services.rag.llm import criar_cliente, traduzir_erro

MODELO_EMBEDDING = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
DIMENSOES = 768
LOTE = 50  # documentos por requisição de embedding


def _hash(doc: Documento) -> str:
    # O modelo entra no hash: trocar de modelo reindexa tudo (vetores de modelos diferentes não se comparam)
    return hashlib.sha256(f"{MODELO_EMBEDDING}|{DIMENSOES}|{doc.texto}".encode("utf-8")).hexdigest()


def _normalizar_vetor(v: List[float]) -> List[float]:
    norma = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norma for x in v]


def _embed(client, textos: List[str], tarefa: str, api_key: str) -> List[List[float]]:
    try:
        resposta = client.models.embed_content(
            model=MODELO_EMBEDDING,
            contents=textos,
            config=types.EmbedContentConfig(task_type=tarefa, output_dimensionality=DIMENSOES),
        )
    except Exception as e:
        raise traduzir_erro(e, api_key)
    return [_normalizar_vetor(list(e.values)) for e in resposta.embeddings]


def _indice_atual(db: Session) -> Dict[str, RagEmbedding]:
    return {f"{r.origem}:{r.origem_id}": r for r in db.scalars(select(RagEmbedding))}


def situacao(db: Session) -> dict:
    """Quantos documentos o banco gera, quantos estão indexados e quantos precisam (re)indexar."""
    docs = gerar_documentos(db)
    indice = _indice_atual(db)
    pendentes = sum(1 for d in docs if d.chave not in indice or indice[d.chave].hash != _hash(d))
    return {
        "documentos": len(docs),
        "indexados": len(docs) - pendentes,
        "pendentes": pendentes,
        "obsoletos": len(set(indice) - {d.chave for d in docs}),
        "modelo": MODELO_EMBEDDING,
    }


def indexar(db: Session, api_key: str, forcar: bool = False) -> dict:
    """Sincroniza a tabela rag_embeddings com os documentos atuais do banco (commit incluso)."""
    docs = gerar_documentos(db)
    indice = _indice_atual(db)
    chaves_atuais = {d.chave for d in docs}

    pendentes = [d for d in docs if forcar or d.chave not in indice or indice[d.chave].hash != _hash(d)]
    removidos = [r for chave, r in indice.items() if chave not in chaves_atuais]

    if pendentes:
        client = criar_cliente(api_key)
        for i in range(0, len(pendentes), LOTE):
            lote = pendentes[i:i + LOTE]
            vetores = _embed(client, [d.texto for d in lote], "RETRIEVAL_DOCUMENT", api_key)
            for doc, vetor in zip(lote, vetores):
                registro = indice.get(doc.chave) or RagEmbedding(origem=doc.origem, origem_id=doc.origem_id)
                registro.titulo = doc.titulo[:300]
                registro.texto = doc.texto
                registro.hash = _hash(doc)
                registro.vetor = json.dumps([round(x, 6) for x in vetor])
                db.add(registro)
    for r in removidos:
        db.delete(r)
    db.commit()

    novos = sum(1 for d in pendentes if d.chave not in indice)
    return {
        "documentos": len(docs),
        "novos": novos,
        "atualizados": len(pendentes) - novos,
        "removidos": len(removidos),
        "modelo": MODELO_EMBEDDING,
    }


def buscar(db: Session, api_key: str, pergunta: str, k: int = 6) -> Tuple[dict, List[Tuple[Documento, float]]]:
    """
    Garante o índice atualizado (incremental) e retorna (estatísticas da indexação, [(documento, similaridade)]).
    """
    estatisticas = indexar(db, api_key)

    client = criar_cliente(api_key)
    consulta = _embed(client, [pergunta], "RETRIEVAL_QUERY", api_key)[0]

    resultados = []
    for r in db.scalars(select(RagEmbedding)):
        vetor = json.loads(r.vetor)
        if len(vetor) != len(consulta):
            continue
        similaridade = sum(a * b for a, b in zip(consulta, vetor))  # vetores normalizados: produto = cosseno
        resultados.append((Documento(r.origem, r.origem_id, r.titulo, r.texto), round(similaridade, 4)))

    resultados.sort(key=lambda x: x[1], reverse=True)
    return estatisticas, resultados[:k]

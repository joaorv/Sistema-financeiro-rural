"""3ª Etapa - Consulta ao banco com RAG (simples e semântico) + resposta elaborada pelo Gemini."""
import time
from typing import Optional

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.config import settings
from app.db.database import get_db
from app.dependencies import exigir_usuario
from app.schemas.consulta import FonteRecuperada, PerguntaRequest, RespostaRag
from app.services.rag import rag_embeddings, rag_simples
from app.services.rag.documentos import gerar_documentos
from app.services.rag.llm import gerar_resposta

router = APIRouter(prefix="/api/rag", tags=["Consulta RAG"], dependencies=[Depends(exigir_usuario)])


def _chave(x_gemini_api_key: Optional[str]) -> str:
    return (x_gemini_api_key or "").strip() or settings.GEMINI_API_KEY


def _ms(inicio: float) -> int:
    return int((time.perf_counter() - inicio) * 1000)


@router.post("/perguntar", response_model=RespostaRag, summary="Responde uma pergunta sobre o banco usando RAG")
def perguntar(
    dados: PerguntaRequest,
    db: Session = Depends(get_db),
    x_gemini_api_key: Optional[str] = Header(None, alias="X-Gemini-API-Key"),
):
    chave = _chave(x_gemini_api_key)
    termos, indexacao = None, None

    inicio = time.perf_counter()
    if dados.modo == "simples":
        termos, recuperados = rag_simples.buscar(dados.pergunta, gerar_documentos(db), k=dados.k)
    else:
        indexacao, recuperados = rag_embeddings.buscar(db, chave, dados.pergunta, k=dados.k)
    tempo_busca = _ms(inicio)

    inicio = time.perf_counter()
    resposta, modelo = gerar_resposta(chave, dados.pergunta, recuperados)
    tempo_llm = _ms(inicio)

    return RespostaRag(
        modo=dados.modo,
        pergunta=dados.pergunta,
        resposta=resposta,
        modelo=modelo,
        fontes=[
            FonteRecuperada(origem=d.origem, origem_id=d.origem_id, titulo=d.titulo, score=s, texto=d.texto)
            for d, s in recuperados
        ],
        termos=termos,
        indexacao=indexacao,
        tempo_busca_ms=tempo_busca,
        tempo_llm_ms=tempo_llm,
    )


@router.get("/status", summary="Situação do índice de embeddings")
def status_indice(db: Session = Depends(get_db)):
    return rag_embeddings.situacao(db)


@router.post("/indexar", summary="Gera/atualiza os embeddings dos documentos do banco")
def indexar(
    forcar: bool = False,
    db: Session = Depends(get_db),
    x_gemini_api_key: Optional[str] = Header(None, alias="X-Gemini-API-Key"),
):
    return rag_embeddings.indexar(db, _chave(x_gemini_api_key), forcar=forcar)

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class PerguntaRequest(BaseModel):
    pergunta: str = Field(..., min_length=3, max_length=500)
    modo: Literal["simples", "semantico"] = "simples"
    k: int = Field(6, ge=1, le=15, description="Quantidade de documentos recuperados")

    @field_validator("pergunta")
    @classmethod
    def _limpar(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Digite uma pergunta com pelo menos 3 caracteres.")
        return v


class FonteRecuperada(BaseModel):
    origem: str
    origem_id: int
    titulo: str
    score: float
    texto: str


class RespostaRag(BaseModel):
    modo: Literal["simples", "semantico"]
    pergunta: str
    resposta: str
    modelo: str
    fontes: List[FonteRecuperada]
    termos: Optional[List[str]] = None  # palavras-chave usadas (RAG simples)
    indexacao: Optional[dict] = None  # estatísticas da sincronização do índice (RAG semântico)
    tempo_busca_ms: int
    tempo_llm_ms: int

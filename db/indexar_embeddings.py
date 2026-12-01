"""
Pré-indexador offline/externo para a tabela `rag_embeddings`.

Gera os embeddings dos documentos do banco (Neon PostgreSQL ou SQLite local) em lotes
menores com pausa entre requisições, commit por lote (não perde progresso se interrompido)
e retry automático em erros de cota/limite (HTTP 429 / 503).

Opcionalmente exporta os registros de `rag_embeddings` para um arquivo `.sql` idempotente.

Uso:
  python db/indexar_embeddings.py
  python db/indexar_embeddings.py --lote 15 --pausa 12 --export-sql db/seed_rag_embeddings.sql
"""
import argparse
import getpass
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import select  # noqa: E402

from app.db.database import SessionLocal, init_db  # noqa: E402
from app.db.models import RagEmbedding  # noqa: E402
from app.services.rag.documentos import gerar_documentos  # noqa: E402
from app.services.rag.llm import RagErro, criar_cliente  # noqa: E402
from app.services.rag.rag_embeddings import (  # noqa: E402
    DIMENSOES,
    MODELO_EMBEDDING,
    _embed,
    _hash,
    _indice_atual,
)


def _sql_str(valor: str) -> str:
    return "'" + valor.replace("'", "''") + "'"


def _obter_api_key(arg_key: str | None) -> str:
    chave = (arg_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not chave:
        chave = getpass.getpass("Informe sua Gemini API Key (entrada oculta): ").strip()
    if not chave:
        raise SystemExit("Erro: Gemini API Key não informada.")
    return chave


def _embed_com_retry(client, textos, api_key: str, espera_429: float, max_tentativas: int):
    for tentativa in range(1, max_tentativas + 1):
        try:
            return _embed(client, textos, "RETRIEVAL_DOCUMENT", api_key)
        except RagErro as err:
            if err.status_code == 400:
                raise SystemExit(f"Erro na chave da API: {err.mensagem}")
            if err.status_code in (429, 503) and tentativa < max_tentativas:
                print(
                    f"  [Tentativa {tentativa}/{max_tentativas}] Limite/indisponibilidade "
                    f"(HTTP {err.status_code}). Aguardando {espera_429:.0f}s antes de tentar novamente..."
                )
                time.sleep(espera_429)
                continue
            raise SystemExit(f"Erro ao gerar embeddings (HTTP {err.status_code}): {err.mensagem}")


def exportar_sql(db, destino: Path) -> int:
    """Exporta todos os registros atuais de `rag_embeddings` para um SQL idempotente (PostgreSQL)."""
    registros = list(
        db.scalars(
            select(RagEmbedding).order_by(RagEmbedding.origem, RagEmbedding.origem_id)
        )
    )
    destino.parent.mkdir(parents=True, exist_ok=True)
    linhas = [
        "-- =====================================================================",
        "-- Gestão-Contas-Rural - Seed de embeddings pré-gerados (rag_embeddings)",
        f"-- Modelo: {MODELO_EMBEDDING} | Dimensões: {DIMENSOES} | Registros: {len(registros)}",
        "-- Idempotente: atualiza título/texto/hash/vetor em caso de conflito.",
        "-- =====================================================================",
        "",
        "BEGIN;",
        "",
    ]
    for r in registros:
        linhas.append(
            "INSERT INTO rag_embeddings (origem, origem_id, titulo, texto, hash, vetor) VALUES ("
            f"{_sql_str(r.origem)}, {r.origem_id}, {_sql_str(r.titulo)}, "
            f"{_sql_str(r.texto)}, {_sql_str(r.hash)}, {_sql_str(r.vetor)}) "
            "ON CONFLICT (origem, origem_id) DO UPDATE SET "
            "titulo = EXCLUDED.titulo, texto = EXCLUDED.texto, "
            "hash = EXCLUDED.hash, vetor = EXCLUDED.vetor;"
        )
    linhas.extend(["", "COMMIT;", ""])
    destino.write_text("\n".join(linhas), encoding="utf-8")
    return len(registros)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pré-indexa os documentos do banco na tabela rag_embeddings respeitando limites da API Gemini."
    )
    parser.add_argument("--api-key", help="Chave da API do Gemini (ou use GEMINI_API_KEY / prompt oculto).")
    parser.add_argument("--lote", type=int, default=15, help="Documentos por requisição (padrão: 15).")
    parser.add_argument("--pausa", type=float, default=12.0, help="Pausa em segundos entre lotes (padrão: 12.0).")
    parser.add_argument("--espera-429", type=float, default=65.0, help="Espera em segundos ao receber HTTP 429/503 (padrão: 65.0).")
    parser.add_argument("--max-tentativas", type=int, default=5, help="Máximo de tentativas por lote em 429/503 (padrão: 5).")
    parser.add_argument("--forcar", action="store_true", help="Reindexa todos os documentos mesmo com hash igual.")
    parser.add_argument("--export-sql", help="Caminho opcional para exportar os embeddings em um arquivo .sql.")
    parser.add_argument("--apenas-exportar", action="store_true", help="Não chama a API; apenas exporta o conteúdo atual para --export-sql.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.lote < 1:
        raise SystemExit("Erro: --lote deve ser >= 1.")
    if args.apenas_exportar and not args.export_sql:
        raise SystemExit("Erro: --apenas-exportar exige --export-sql.")

    init_db()

    with SessionLocal() as db:
        docs = gerar_documentos(db)
        indice = _indice_atual(db)
        chaves_atuais = {d.chave for d in docs}

        removidos = [r for chave, r in indice.items() if chave not in chaves_atuais]
        if removidos and not args.apenas_exportar:
            for r in removidos:
                db.delete(r)
            db.commit()
            for r in removidos:
                indice.pop(f"{r.origem}:{r.origem_id}", None)
            print(f"Removidos {len(removidos)} registro(s) obsoleto(s) de rag_embeddings.")

        pendentes = [
            d for d in docs
            if args.forcar or d.chave not in indice or indice[d.chave].hash != _hash(d)
        ]

        print(
            f"Documentos ativos: {len(docs)} | Já indexados: {len(docs) - len(pendentes)} | "
            f"Pendentes: {len(pendentes)} | Modelo: {MODELO_EMBEDDING} ({DIMENSOES}d)"
        )

        if pendentes and not args.apenas_exportar:
            api_key = _obter_api_key(args.api_key)
            client = criar_cliente(api_key)
            total_lotes = math.ceil(len(pendentes) / args.lote)
            salvos = 0

            try:
                for num_lote, i in enumerate(range(0, len(pendentes), args.lote), start=1):
                    lote = pendentes[i:i + args.lote]
                    vetores = _embed_com_retry(
                        client,
                        [d.texto for d in lote],
                        api_key,
                        args.espera_429,
                        args.max_tentativas,
                    )
                    for doc, vetor in zip(lote, vetores):
                        registro = indice.get(doc.chave) or RagEmbedding(
                            origem=doc.origem, origem_id=doc.origem_id
                        )
                        registro.titulo = doc.titulo[:300]
                        registro.texto = doc.texto
                        registro.hash = _hash(doc)
                        registro.vetor = json.dumps([round(x, 6) for x in vetor])
                        db.add(registro)
                        indice[doc.chave] = registro

                    db.commit()
                    salvos += len(lote)
                    print(f"[Lote {num_lote}/{total_lotes}] {salvos}/{len(pendentes)} documentos salvos no banco.")

                    if num_lote < total_lotes and args.pausa > 0:
                        time.sleep(args.pausa)
            except KeyboardInterrupt:
                print(
                    f"\nInterrompido pelo usuário. Progresso salvo até o último lote ({salvos} documento(s)). "
                    "Execute novamente para continuar de onde parou."
                )
                return

        if args.export_sql:
            destino = Path(args.export_sql)
            total_exp = exportar_sql(db, destino)
            print(f"Exportados {total_exp} registro(s) para {destino}.")


if __name__ == "__main__":
    main()

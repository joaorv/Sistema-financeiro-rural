from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, File, UploadFile, HTTPException, Request, Response, status, Header
import json
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.config import settings
from app.auth import (
    criar_token_sessao,
    verificar_credenciais,
    verificar_rate_limit,
    registrar_falha_login,
    limpar_falhas_login,
)
from app.db.database import init_db
from app.dependencies import obter_usuario_sessao
from app.routers import cadastros, consulta, lancamento, paginas
from app.schemas.invoice import ExtracaoNotaFiscalResponse
from app.services.erros import RegraNegocioError
from app.services.gemini_service import extrair_dados_nota_fiscal_stream

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Cria as tabelas que ainda não existirem no banco configurado em DATABASE_URL
    init_db()
    yield


app = FastAPI(
    title="Sistema de Gestão Financeira Rural - Processador de Notas",
    description="Web Service acadêmico seguro para extração e classificação de notas fiscais via IA Gemini",
    version="3.0.0",
    lifespan=lifespan,
)


@app.exception_handler(RegraNegocioError)
async def regra_negocio_handler(_request: Request, exc: RegraNegocioError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.mensagem})



# -------------------------------------------------------------
# Middleware de Segurança: Headers HTTP
# -------------------------------------------------------------
@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response: Response = await call_next(request)
    # Prevenção contra Clickjacking
    response.headers["X-Frame-Options"] = "DENY"
    # Prevenção contra MIME Sniffing
    response.headers["X-Content-Type-Options"] = "nosniff"
    # Política de Referrer segura
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Proteção XSS básica para browsers legados
    response.headers["X-XSS-Protection"] = "1; mode=block"
    # Cache dos arquivos estáticos: com ?v=<versão> na URL o navegador reaproveita por 1 ano
    # (a versão muda sozinha quando o arquivo é alterado); sem versão, 1 hora.
    if request.url.path.startswith("/static/") and response.status_code == 200:
        if "v" in request.query_params:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"
    return response


class GZipExcetoStreaming:
    """
    Compacta (gzip) as respostas HTML/JSON/CSS/JS para trafegar menos dados.
    A rota de extração usa streaming SSE em tempo real e fica de fora para não atrasar os eventos.
    """

    ROTAS_STREAMING = ("/api/processar-nota",)

    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1000)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") not in self.ROTAS_STREAMING:
            await self.gzip(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(GZipExcetoStreaming)


# Configuração de arquivos estáticos e templates Jinja2
static_dir = BASE_DIR / "static"
templates_dir = BASE_DIR / "templates"

static_dir.mkdir(parents=True, exist_ok=True)
templates_dir.mkdir(parents=True, exist_ok=True)

app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
templates = Jinja2Templates(directory=str(templates_dir))
templates.env.globals["asset_version"] = settings.ASSET_VERSION

# Cadastros (CRUD), análise/lançamento da nota, consulta RAG e páginas HTML
app.include_router(cadastros.router)
app.include_router(lancamento.router)
app.include_router(consulta.router)
app.include_router(paginas.router)


class LoginRequest(BaseModel):
    usuario: str
    senha: str


# -------------------------------------------------------------
# Rotas de Autenticação e Páginas
# -------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
async def pagina_login(request: Request):
    """Renderiza a página de login. Se já autenticado, redireciona ao painel."""
    usuario = obter_usuario_sessao(request)
    if usuario:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request=request, name="login.html")


@app.post("/api/login")
async def efetuar_login(request: Request, credenciais: LoginRequest):
    """
    Endpoint seguro de login:
    - Proteção contra ataques de força bruta por IP (Rate Limiting).
    - Validação de credenciais em tempo constante (evita timing attacks).
    - Emissão de cookie HttpOnly e SameSite assinado criptograficamente.
    """
    ip_cliente = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "unknown")

    # Verifica limite de tentativas por IP
    if not verificar_rate_limit(ip_cliente):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas incorretas. Por motivos de segurança, aguarde 1 minuto."
        )

    # Valida credenciais
    if not verificar_credenciais(credenciais.usuario, credenciais.senha):
        registrar_falha_login(ip_cliente)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuário ou senha incorretos."
        )

    # Login bem-sucedido
    limpar_falhas_login(ip_cliente)
    token = criar_token_sessao(credenciais.usuario)

    # Detecta se a requisição é HTTPS (direta ou atrás do proxy reverso do Render)
    eh_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"

    # Cookie com flags de segurança rigorosas (HttpOnly, SameSite=Lax, Path=/)
    resposta = JSONResponse(content={"success": True, "usuario": credenciais.usuario})
    resposta.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.SESSION_EXPIRATION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=eh_https,
        path="/"
    )
    return resposta


@app.post("/api/logout")
async def efetuar_logout():
    """Invalida a sessão do usuário removendo o cookie de autenticação."""
    resposta = JSONResponse(content={"success": True, "mensagem": "Sessão encerrada com sucesso."})
    resposta.delete_cookie(key=settings.SESSION_COOKIE_NAME, path="/")
    return resposta


@app.get("/", response_class=HTMLResponse)
async def pagina_inicial(request: Request):
    """Painel principal de upload e extração. Requer autenticação ativa."""
    usuario = obter_usuario_sessao(request)
    if not usuario:
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "usuario": usuario,
            "menu": "extracao",
            "commit_hash": settings.GITHUB_COMMIT_HASH,
            "commit_url": settings.commit_url,
        }
    )


@app.get("/api/status")
async def verificar_status(request: Request):
    """Informa se o serviço está online e se a sessão do usuário é válida."""
    usuario = obter_usuario_sessao(request)
    return {
        "status": "online",
        "autenticado": bool(usuario),
        "usuario": usuario or "anonimo"
    }


# -------------------------------------------------------------
# Processamento de Notas Fiscais com Chave Volátil
# -------------------------------------------------------------
@app.post(
    "/api/processar-nota",
    response_model=ExtracaoNotaFiscalResponse,
    summary="Processa PDF de Nota Fiscal com Gemini usando chave em memória",
    description="Recebe o PDF e a chave volátil via cabeçalho X-Gemini-API-Key, sem gravar a chave no servidor."
)
async def processar_nota(
    request: Request,
    arquivo: UploadFile = File(...),
    x_gemini_api_key: Optional[str] = Header(None, alias="X-Gemini-API-Key")
):
    # 1. Autenticação obrigatória
    usuario = obter_usuario_sessao(request)
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Acesso não autorizado. Por favor, faça login para utilizar este serviço."
        )

    # 2. Verificação da chave da API do Gemini (deve ser informada pelo usuário)
    chave_gemini = (x_gemini_api_key or "").strip() or settings.GEMINI_API_KEY
    if not chave_gemini:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chave de API do Gemini não fornecida. Por favor, informe sua chave no painel antes de extrair os dados."
        )

    # 3. Validação do formato e nome do arquivo
    nome_arquivo = arquivo.filename or "arquivo.pdf"
    if not nome_arquivo.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Formato inválido. Por favor, envie um arquivo com extensão .PDF."
        )

    # 4. Leitura em memória e validação de tamanho (máximo 10 MB)
    conteudo_pdf = await arquivo.read()
    if len(conteudo_pdf) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="O arquivo PDF enviado está vazio.")
    
    if len(conteudo_pdf) > settings.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Arquivo muito grande. O limite máximo permitido é de {settings.MAX_UPLOAD_SIZE_BYTES // (1024*1024)} MB."
        )

    # 5. Validação de Magic Bytes (%PDF-) para impedir scripts ou binários camuflados
    if not conteudo_pdf.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Arquivo inválido. O conteúdo não corresponde a um documento PDF genuíno."
        )

    # 6. Extração com a IA com streaming de eventos SSE em tempo real
    async def gerador_eventos():
        try:
            async for evento in extrair_dados_nota_fiscal_stream(
                pdf_bytes=conteudo_pdf,
                api_key=chave_gemini
            ):
                yield f"data: {json.dumps(evento, ensure_ascii=False)}\n\n"
        except Exception as e_stream:
            yield f"data: {json.dumps({'tipo': 'erro', 'mensagem': f'Erro no processamento: {str(e_stream)}'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        gerador_eventos(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)

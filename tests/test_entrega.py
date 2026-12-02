"""Confere o repositório como o avaliador o recebe: arquivos intocáveis, dependências, segredos, README e checklist."""

import ast
import hashlib
import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]

# SHA-256 do starter (idêntico ao upstream/main), também em docs/plano.md.
HASHES = {
    "dados/politica-de-uso.md": "3eea3712ec8a8ba42c90ed5bf3092e64020775e71e96f2a44f55e3a89d68eb08",
    "dados/reservas.json": "1758ee5a94a3221289d27b2ce8dc5f3fff0ba70251febc8b7aefe2bf2f921236",
    "dados/salas.json": "9d10747ccafbc96c9dec2e7d31869b5d3dcd27d330ca61df9d90320b03b14c58",
    "validador/README.md": "ccd6dd0727a179c71b1f4def751fec20a47d1fe92693ccb78bf2f06a7227bde1",
    "validador/validar.py": "aa5380d0c29ad577b61bc57c1ba6cbeb939e898205b30efb08db6eb585ee03c9",
    "exemplos/wire/01-tools-list.json": "b194d5be8ede0f10d0c2a92aa8a2cd073042afd9736ea270cb3f4f45e4e1f79a",
    "exemplos/wire/02-tools-call-livre.json": "fcd5733d44f174ddb467d323b315adbbdbb22c24b032f358591c2b72399853d9",
    "exemplos/wire/03-tools-call-conflito-input-required.json": "0e130459af5864d2a4bdb6f6a717f9a81c3893a5c76d896c25e08be4d727cb90",
    "exemplos/wire/04-tools-call-retry.json": "9ef8b5131ae8c0de4aeda2bb8a53d69d60f84bd2c40e95ccab126cfe0ba09efc",
    "exemplos/wire/05-resources-read-politica.json": "885663eb5937dac585460a15777d93b929484be9452b274f44a2f4ddb20cb15d",
    "exemplos/wire/06-erro-32021-sem-elicitation.json": "893902eedcfc7878bfa5850bf732dc688973e4202b005410b220b36b8c17303f",
    "exemplos/wire/07-a2a-agent-card.json": "4ebecdb1d78777fff477ebb712eb5309b7f58f4ca9ded750c3e575a8336ebde2",
    "exemplos/wire/08-a2a-send-message.json": "461be9c8f727620e19be864e94747f6733b99fdb7b4577ca012d72ded8215b2e",
    "exemplos/wire/09-a2a-get-task-input-required.json": "17af483d5d3e3abe64896f036acf31f9292fd4725a08c2cb4e16da730f205fed",
    "exemplos/wire/10-a2a-send-message-continuacao.json": "9aa25d8c4a00a03c66416bdc9faca622cee4a86d61c3845bde77bd01c6720bb0",
    "exemplos/wire/11-tools-call-retry-recusa.json": "63d60f668758edc32cf768ace0c4bf3256a6b7a8945c4f63c4cb706fbd97f0b9",
}
PASTAS_INTOCAVEIS = ("dados", "validador", "exemplos")
SDKS_DE_LLM = {
    "openai", "anthropic", "google-generativeai", "google-genai", "langchain", "langchain-core", "langchain-openai",
    "langchain-anthropic", "langgraph", "litellm", "ollama", "cohere", "mistralai", "llama-index", "transformers",
    "groq", "together", "replicate", "vertexai", "google-cloud-aiplatform", "huggingface-hub",
}
HEX64 = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
# Identificadores que o README liga a um arquivo (a ponte e o selo do requestState).
IDENTIFICADORES = {
    "agente/agente_salas/servidor_a2a.py": ["interpretar", "requer_escolha", "_continuar", "ExecutorDeReservas", "pausas", "VersaoPadrao", "falhar", "new_task_from_user_message"],
    "agente/agente_salas/cliente_mcp.py": ["ClienteMcp", "chamar_tool", "pedido_de_entrada"],
    "servidor-mcp/servidor_mcp/app.py": ["RequestStateSecurity", "criar_servidor", "reservar_sala", "retomar", "InputRequiredResult"],
}
SECOES = ("Como rodar", "Onde a ponte acontece", "Decisões técnicas", "Saída do validador")


def ler(caminho):
    return (RAIZ / caminho).read_text(encoding="utf-8")


def git(*args):
    return subprocess.run(["git", *args], cwd=RAIZ, capture_output=True, text=True)


IGNORADOS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules", ".env"}


def versionados():
    """Arquivos do Git; numa cópia sem .git, os arquivos que o .gitignore não cobriria."""
    resposta = git("ls-files")
    if resposta.returncode == 0:
        return resposta.stdout.splitlines()
    return sorted(
        str(p.relative_to(RAIZ)) for p in RAIZ.rglob("*")
        if p.is_file() and not set(p.relative_to(RAIZ).parts) & IGNORADOS and p.suffix not in (".log", ".pyc")
    )


def pyproject():
    return tomllib.loads(ler("pyproject.toml"))


def uv_lock():
    return tomllib.loads(ler("uv.lock"))["package"]


def nome_normalizado(nome):
    return re.sub(r"[-_.]+", "-", nome).lower()


def dependencias():
    dados = pyproject()
    return [*dados["project"]["dependencies"], *dados["dependency-groups"]["dev"]]


# --- arquivos intocáveis e estrutura ---------------------------------------------------------------------------

@pytest.mark.parametrize("caminho", sorted(HASHES))
def test_arquivo_intocavel_igual_ao_do_starter(caminho):
    assert hashlib.sha256((RAIZ / caminho).read_bytes()).hexdigest() == HASHES[caminho]


def test_sem_arquivo_extra_ou_removido_nas_pastas_intocaveis():
    achados = {
        p.relative_to(RAIZ).as_posix()
        for pasta in PASTAS_INTOCAVEIS
        for p in (RAIZ / pasta).rglob("*")
        if p.is_file() and p.name != ".DS_Store" and "__pycache__" not in p.parts
    }
    assert achados == set(HASHES)


def test_estrutura_obrigatoria():
    for caminho in ("README.md", "dados", "validador", "exemplos/wire", "servidor-mcp", "agente"):
        assert (RAIZ / caminho).exists(), caminho
    assert any((RAIZ / "servidor-mcp").rglob("*.py")) and any((RAIZ / "agente").rglob("*.py"))


# --- dependências ----------------------------------------------------------------------------------------------

def test_dependencias_travadas_por_igualdade():
    for dep in dependencias():
        assert re.fullmatch(r"[A-Za-z0-9_.-]+(\[[A-Za-z0-9_,.-]+\])?==[0-9][\w.]*", dep), f"sem versão travada: {dep}"


def test_uv_lock_consistente_com_o_pyproject():
    travadas = {}
    for dep in dependencias():
        nome, versao = re.sub(r"\[.*\]", "", dep).split("==")
        travadas[nome_normalizado(nome)] = versao
    assert travadas["mcp"] == "2.3.0" and travadas["a2a-sdk"] == "1.4.0"
    pacotes = {nome_normalizado(p["name"]): p for p in uv_lock()}
    for nome, versao in travadas.items():
        assert pacotes[nome]["version"] == versao, nome
    projeto = pacotes["central-de-salas"]["metadata"]
    declaradas = [*projeto["requires-dist"], *projeto["requires-dev"]["dev"]]
    assert {nome_normalizado(d["name"]): d["specifier"] for d in declaradas} == {n: f"=={v}" for n, v in travadas.items()}


def test_sem_sdk_de_llm():
    nomes = {nome_normalizado(re.split(r"[\[=<>~! ]", dep)[0]) for dep in dependencias()}
    nomes |= {nome_normalizado(p["name"]) for p in uv_lock()}
    assert not nomes & {nome_normalizado(n) for n in SDKS_DE_LLM}
    for arquivo in [*(RAIZ / "servidor-mcp").rglob("*.py"), *(RAIZ / "agente").rglob("*.py")]:
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            modulos = [a.name for a in no.names] if isinstance(no, ast.Import) else [no.module or ""] if isinstance(no, ast.ImportFrom) else []
            for modulo in modulos:
                assert nome_normalizado(modulo.split(".")[0]) not in {nome_normalizado(n) for n in SDKS_DE_LLM}, (arquivo.name, modulo)


# --- segredos --------------------------------------------------------------------------------------------------

def test_env_nao_versionado_e_env_example_so_com_nomes():
    arquivos = versionados()
    assert ".env" not in arquivos and ".env.example" in arquivos
    atribuicoes = [l for l in ler(".env.example").splitlines() if l.strip() and not l.lstrip().startswith("#")]
    assert any(l.startswith("REQUEST_STATE_SECRET=") for l in atribuicoes)
    for linha in atribuicoes:
        assert "=" in linha and linha.split("=", 1)[1].strip() == "", f"valor em {linha.split('=')[0]}"


def test_nenhuma_sequencia_de_64_hex_fora_dos_hashes_conhecidos():
    conhecidos = set(HASHES.values())
    for caminho in versionados():
        if caminho == "uv.lock":  # hashes públicos dos pacotes
            continue
        texto = (RAIZ / caminho).read_text(encoding="utf-8", errors="ignore")
        for achado in HEX64.findall(texto):
            assert achado in conhecidos, f"sequência de 64 hex em {caminho}"


def test_segredo_local_nao_aparece_em_arquivo_versionado():
    valores = []
    if os.environ.get("REQUEST_STATE_SECRET"):
        valores.append(os.environ["REQUEST_STATE_SECRET"])
    env = RAIZ / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            if linha.startswith("REQUEST_STATE_SECRET="):
                valores.append(linha.split("=", 1)[1].strip().strip("'\""))
    textos = [(RAIZ / c).read_text(encoding="utf-8", errors="ignore") for c in versionados()]
    for valor in filter(lambda v: len(v) >= 8, valores):
        achou = any(valor in texto for texto in textos)  # a asserção abaixo não mostra o valor
        assert not achou, "o valor de REQUEST_STATE_SECRET aparece em arquivo versionado"


def test_segredo_so_vem_do_ambiente_no_servidor():
    fontes = {p: p.read_text(encoding="utf-8") for p in (RAIZ / "servidor-mcp").rglob("*.py")}
    assert any(re.search(r"os\.(getenv\(|environ)", t) and "REQUEST_STATE_SECRET" in t for t in fontes.values())
    for caminho, texto in fontes.items():
        assert "dotenv" not in texto
        assert not re.search(r"REQUEST_STATE_SECRET\s*=\s*[\"']", texto), caminho.name
        for no in ast.walk(ast.parse(texto)):
            if isinstance(no, ast.Constant) and isinstance(no.value, str):
                assert not re.fullmatch(r"[0-9a-fA-F]{32,}", no.value), f"segredo hardcoded em {caminho.name}"


# --- README ----------------------------------------------------------------------------------------------------

def test_readme_tem_as_quatro_secoes():
    titulos = re.findall(r"^## (.+)$", ler("README.md"), re.M)
    for secao in SECOES:
        assert secao in titulos, secao


def test_readme_cita_comandos_que_existem():
    readme = ler("README.md")
    scripts = set(pyproject()["project"]["scripts"])
    for comando in ("uv sync", "uv run servidor-mcp", "uv run agente", "uv run pytest",
                    "python3 validador/validar.py --agente http://localhost:7300 --mcp http://localhost:7301"):
        assert comando in readme, comando
    for nome in re.findall(r"uv run ([\w-]+)", readme):
        assert nome in scripts | {"pytest"}, f"uv run {nome} não existe"
    assert 'export REQUEST_STATE_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")' in readme


@pytest.mark.parametrize("documento", ["README.md", "docs/checklist.md"])
def test_caminhos_citados_existem(documento):
    texto = ler(documento)
    caminhos = re.findall(r"(?<![\w/.-])((?:servidor-mcp|agente|docs|tests|exemplos|dados|validador)/[\w./-]*[\w/])", texto)
    assert caminhos
    for caminho in caminhos:
        assert (RAIZ / caminho).exists(), f"{documento} cita {caminho}, que não existe"


def test_identificadores_citados_existem_no_arquivo_indicado():
    readme = ler("README.md")
    for caminho, nomes in IDENTIFICADORES.items():
        codigo = ler(caminho)
        for nome in nomes:
            assert re.search(rf"\b{nome}\b", readme), f"README não cita {nome}"
            assert re.search(rf"\b{nome}\b", codigo), f"{nome} não existe em {caminho}"


def test_readme_traz_a_saida_do_validador_com_36_pass():
    readme = ler("README.md")
    bloco = readme.split("## Saída do validador", 1)[1]
    passes = re.findall(r"^PASS (\d\d) ", bloco, re.M)
    assert passes == [f"{i:02d}" for i in range(1, 37)]
    assert not re.search(r"^FAIL", bloco, re.M)
    assert "resumo: 36 passaram, 0 falharam, de 36 verificacoes" in bloco
    assert re.search(r"^trace-id desta execucao: [0-9a-f]{32}$", bloco, re.M)


# --- checklist -------------------------------------------------------------------------------------------------

def criterios_do_enunciado():
    texto = ler("docs/enunciado.md").split("## Critérios de Aceite", 1)[1].split("## Fluxo do avaliador", 1)[0]
    return [l[len("- [ ] "):] for l in texto.splitlines() if l.startswith("- [ ] ")]


def test_checklist_cobre_todos_os_criterios_e_nao_tem_item_pendente():
    checklist = ler("docs/checklist.md")
    criterios = criterios_do_enunciado()
    assert len(criterios) >= 30
    for criterio in criterios:
        assert criterio in checklist, f"critério sem item no checklist: {criterio[:50]}"
    # A nota "após o merge" só vale onde o item depende do GitHub: na validação final e na seção do dono.
    permitidas = {"### Validação e entrega", "## Depois do merge (dono do repositório)"}
    secao, pendentes = "", []
    for linha in checklist.splitlines():
        if linha.startswith("#"):
            secao = linha
        if re.match(r"\s*- \[ \]", linha) and not (secao in permitidas and "após o merge" in linha):
            pendentes.append(linha)
    assert not pendentes, pendentes
    assert "## Fluxo do avaliador" in checklist


def test_readme_traz_os_numeros_que_o_codigo_usa():
    from agente_salas.servidor_a2a import ler_porta
    from servidor_mcp.app import TTL_DO_ESTADO
    from servidor_mcp.config import ler_porta as porta_mcp

    readme = ler("README.md")
    for numero in (TTL_DO_ESTADO, porta_mcp(None), ler_porta(None)):
        assert str(numero) in readme, numero

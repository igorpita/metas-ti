# Metas TI — Gestão de Indicadores

Aplicação web para acompanhamento de indicadores, metas e desempenho de equipes. Implementada em Flask com persistência SQLite e interface responsiva.

## Desenvolvimento local

### 1. Criar ambiente virtual e instalar dependências:

```bash
python -m venv .venv
source .venv/bin/activate  # No Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Iniciar a aplicação:

```bash
python app.py
```

A aplicação ficará disponível em `http://localhost:5000/`.

## API Endpoints

### Bulk (compatível com frontend original)
- `GET /api/db` - Exportar todos os dados em JSON
- `POST /api/db` - Importar/atualizar todos os dados
- `GET /api/export` - Download de backup em JSON
- `POST /api/import` - Upload de backup

### CRUD por modelo
- **Teams**: `GET/POST /api/teams`, `GET/PUT/DELETE /api/teams/<id>`
- **People**: `GET/POST /api/people`, `GET/PUT/DELETE /api/people/<id>`
- **Indicators**: `GET/POST /api/indicators`, `GET/PUT/DELETE /api/indicators/<id>`
- **Periods**: `GET/POST /api/periods`, `GET/PUT/DELETE /api/periods/<id>`
- **Values**: `GET/POST /api/values`, `GET/DELETE /api/values/<id>`

## Deployment

### Docker (recomendado para produção)

**Build local:**
```bash
docker build -t metas-ti:v1.0 .
```

**Testar com Docker Compose:**
```bash
docker-compose up
```

**Deploy em Docker Swarm:**

Veja o arquivo [DEPLOY_PORTAINER.md](./DEPLOY_PORTAINER.md) para instruções completas de:
- Build e push da imagem
- Deployment via Portainer (Web UI)
- Deployment via CLI Docker
- Escalabilidade e monitoramento

**Script automatizado:**
```bash
chmod +x build-and-push.sh
./build-and-push.sh seu-usuario v1.0
```

## Estrutura do banco de dados

- **Teams**: Equipes (n1, field, n2sis, n2infra, sub)
- **People**: Membros da equipe com papéis individuais
- **Indicators**: Indicadores de desempenho por equipe e/ou membro
- **Periods**: Anos e meses disponíveis para lançamento
- **Values**: Dados de metas e resultados (realizados)

## Configuração

Variáveis de ambiente:
```bash
FLASK_ENV=production        # production ou development
FLASK_DEBUG=0              # Desativar debug em produção
DATA_DIR=/app/data         # Diretório para banco de dados (Docker)
```

Copie `.env.example` para `.env` e customize conforme necessário.

## Notas

- Dados persistidos em SQLite
- Frontend web responsivo com gráficos (Chart.js)
- Suporta múltiplas equipes e usuários
- Exportação/importação de dados
- Pronto para containerização Docker


# Deploy em Docker Swarm com Portainer

## Pré-requisitos

- Docker Swarm iniciado (ou ingressado em um cluster)
- Portainer rodando no seu ambiente (instalado em seu Swarm)
- Git instalado
- Repositório clonado/sincronizado

## Opção 1: Deploy via CLI Docker (Recomendado para validação)

### 1. Build da imagem Docker

```bash
# No diretório raiz do projeto
docker build -t seu-registry/metas-ti:v1.0 .

# Ou se usar Docker Hub:
docker build -t seu-usuario/metas-ti:v1.0 .
```

### 2. Push para registry

```bash
# Se usar Docker Hub
docker login
docker push seu-usuario/metas-ti:v1.0

# Se usar registry privado
docker push seu-registry.com/metas-ti:v1.0
```

### 3. Deploy no Swarm

```bash
# Verifique se está em modo Swarm
docker info | grep Swarm

# Faça deploy da stack
docker stack deploy -c docker-compose.yml metas
```

### 4. Verificar deployment

```bash
# Ver status da stack
docker stack ls
docker stack services metas
docker stack ps metas

# Ver logs de um serviço
docker service logs metas_metas-ti

# Escalar o serviço (aumentar replicas)
docker service scale metas_metas-ti=3
```

---

## Opção 2: Deploy via Portainer (Web UI)

### Passo 1: Acessar Portainer

1. Acesse a interface Portainer (ex: `https://seu-servidor:9443`)
2. Faça login com suas credenciais
3. Selecione seu **Cluster / Environment** no lado esquerdo

### Passo 2: Ir para Stacks

1. No menu lateral, clique em **Stacks**
2. Clique no botão **+ Add Stack**

### Passo 3: Criar nova Stack

1. **Nome da Stack**: `metas` (sem espaços)
2. **Build method**: Escolha uma das opções:
   - **Upload**: Faça upload do `docker-compose.yml` deste diretório
   - **Paste**: Cole o conteúdo do `docker-compose.yml` na caixa de texto

### Passo 4: Configurar imagem

Se ainda não construiu a imagem:

#### Opção A: Build na hora (se o Dockerfile está no repositório)

1. Na seção "Build image", ative a opção
2. Coloque o nome: `metas-ti:latest`
3. Aponte para o repositório Git ou faça upload do Dockerfile
4. Configure os nós onde quer que build seja feito

#### Opção B: Usar imagem pré-construída

1. No `docker-compose.yml`, certifique-se que a imagem aponta para seu registry:
   ```yaml
   image: seu-usuario/metas-ti:v1.0
   ```
2. A imagem será puxada do registry durante o deploy

### Passo 5: Revisar e Deploy

1. Revise as configurações:
   - Volumes persistentes: ✓ (metas_db)
   - Network: ✓ (metas-network overlay)
   - Replicas: 2 (padrão)
   - Porta: 5000 exposta

2. Clique em **Deploy the stack**

### Passo 6: Monitorar Deployment

1. Após deploy, você verá a stack listada
2. Clique no nome `metas` para ver detalhes:
   - **Services**: Ver containers em execução
   - **Logs**: Real-time logs dos serviços
   - **Inspect**: Ver configurações da stack

---

## Passo 3: Validar o Aplicativo

### Via CLI:

```bash
# Obter IP/porta do serviço
docker service ls
docker service inspect metas_metas-ti

# Testar endpoint
curl http://seu-nó-ip:5000/
```

### Via Portainer:

1. Na seção **Services**, localize `metas_metas-ti`
2. Clique para ver detalhes
3. Encontre o **Port** e **Published endpoints**
4. Abra no navegador: `http://seu-ip:5000`

---

## Configurações Avançadas

### Aumentar replicas

**Via CLI:**
```bash
docker service scale metas_metas-ti=4
```

**Via Portainer:**
1. Vá em **Services** → `metas_metas-ti`
2. Clique em **Update the service**
3. Altere **Replicas** para o número desejado
4. Clique **Update**

### Atualizações de imagem

**Via CLI:**
```bash
# Re-tag e push nova versão
docker build -t seu-usuario/metas-ti:v1.1 .
docker push seu-usuario/metas-ti:v1.1

# Update service
docker service update --image seu-usuario/metas-ti:v1.1 metas_metas-ti
```

**Via Portainer:**
1. Vá em **Services** → `metas_metas-ti`
2. Clique em **Update the service**
3. Na seção de imagem, altere a tag
4. Clique **Update**

### Logs e Troubleshooting

**Ver logs (CLI):**
```bash
docker service logs -f metas_metas-ti
docker service logs -f metas_metas-ti --tail 100
```

**Verificar saúde dos containers:**
```bash
docker ps -a | grep metas
docker inspect <container-id>
```

---

## Estrutura de Diretórios Esperada

```
metas/
├── app.py                 # Aplicação Flask principal
├── requirements.txt       # Dependências Python
├── Dockerfile            # Configuração de build Docker
├── docker-compose.yml    # Stack para Swarm
├── .dockerignore         # Exclusões para build
├── templates/
│   └── index.html        # Template principal
├── static/
│   └── metas_ti.html     # UI estática
└── data/                 # Volume para banco de dados (criado em runtime)
    └── metas.db          # Banco SQLite persistente
```

---

## Troubleshooting

### Container não inicia
```bash
docker service logs metas_metas-ti
# Procure por erros de sintaxe Python ou import
```

### Dados não persistem
- Verifique se volume `metas_db` está montado: `docker volume ls`
- Confirme que `/app/data` tem permissões de escrita no container

### Porta 5000 já em uso
- Altere a porta no `docker-compose.yml`: `"8000:5000"`
- Ou libere a porta no nó

### Replicas em "pending"
- Verifique disponibilidade de recursos nos nós workers
- Veja com: `docker node ls` e `docker node inspect <node>`

---

## Segurança para Produção

Adicione ao `docker-compose.yml`:

```yaml
environment:
  - FLASK_ENV=production
  - FLASK_DEBUG=0
```

Considere adicionar:
- **Reverse proxy (Nginx/Traefik)** na frente
- **SSL/TLS** com certificados válidos
- **Autenticação** na aplicação
- **Rate limiting**
- **Backup automático** do banco de dados

---

## Próximos Passos

1. ✅ Testar localmente: `docker-compose up`
2. ✅ Build da imagem: `docker build -t metas-ti:v1 .`
3. ✅ Push para registry (Docker Hub ou privado)
4. ✅ Deploy no Swarm via Portainer
5. ✅ Monitorar via Portainer dashboard
6. ✅ Escalar conforme demanda

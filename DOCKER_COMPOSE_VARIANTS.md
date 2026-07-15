# Docker Compose Variants

Este projeto inclui diferentes configurações do Docker Compose para diferentes ambientes:

## 📚 Opções disponíveis

### 1. **docker-compose.local.yml** (Desenvolvimento local)
Para desenvolvimento no seu PC/Mac com hot-reload:
```bash
docker-compose -f docker-compose.local.yml up
```
- **Modo**: Flask development server com debug ON
- **Recarregamento**: Automático ao editar código
- **Porta**: http://localhost:5000
- **Ideal para**: Desenvolvimento ativo

---

### 2. **docker-compose.simple.yml** (Teste simples)
Versão minimalista para testes rápidos:
```bash
docker-compose -f docker-compose.simple.yml up
```
- **Modo**: Production (Gunicorn) ou Dev (depende de FLASK_DEBUG)
- **Replicação**: 1 container
- **Ideal para**: Testes rápidos, troubleshooting

---

### 3. **docker-compose.yml** (Padrão - Ambíguo)
Versão padrão (pode ser dev ou prod):
```bash
docker-compose up
```
- **⚠️ ATENÇÃO**: Modo depende de variáveis de ambiente
- **Replicação**: 1 container
- **Ideal para**: CI/CD ou genérico

---

### 4. **docker-compose.prod.yml** (Produção no Swarm)
Versão completa para Docker Swarm:
```bash
docker stack deploy -c docker-compose.prod.yml metas
```
- **Modo**: Production (Gunicorn com 4 workers)
- **Debug**: OFF (FLASK_DEBUG=0)
- **Replicação**: 1 container (scale com `docker service scale`)
- **Health checks**: Automáticos
- **Resource limits**: CPU e Memória definidos
- **Ideal para**: Produção em Swarm

---

## 🔄 Lógica de seleção (Entrypoint)

O script `entrypoint.sh` escolhe automaticamente:

```
Se FLASK_ENV=development OU FLASK_DEBUG=1
    → Usa Flask dev server (com debug, auto-reload)
Senão
    → Usa Gunicorn (production-grade, 4 workers)
```

---

## 📋 Comparação

| Aspecto | local | simple | yml | prod |
|---------|-------|--------|-----|------|
| **Ambiente** | Dev | Flexível | Flexível | Prod |
| **Server** | Flask | Gunicorn/Flask | Gunicorn/Flask | Gunicorn |
| **Debug** | ON | Auto | Auto | OFF |
| **Workers** | 1 | Auto | Auto | 4 |
| **Hot-reload** | ✅ | ❌ | ❌ | ❌ |
| **Health check** | ❌ | ❌ | ❌ | ✅ |
| **Resource limits** | ❌ | ❌ | ❌ | ✅ |
| **Swarm ready** | ❌ | ❌ | ❌ | ✅ |

---

## 🚀 Fluxo recomendado

1. **Desenvolvimento local:**
   ```bash
   docker-compose -f docker-compose.local.yml up
   ```

2. **Testar produção localmente:**
   ```bash
   docker-compose -f docker-compose.prod.yml up
   ```

3. **Deploy no Swarm:**
   ```bash
   docker stack deploy -c docker-compose.prod.yml metas
   ```

---

## ⚡ Troubleshooting

### Container em debug mode quando não deveria

**Causa**: `FLASK_DEBUG=1` definido no compose

**Solução**: 
```bash
docker-compose -f docker-compose.prod.yml up
# Garante FLASK_DEBUG=0
```

### Mudanças no código não refletem

**Causa**: Usando compose.yml ou prod.yml (sem hot-reload)

**Solução**:
```bash
docker-compose -f docker-compose.local.yml up
# Ativa hot-reload automático
```

### Performance ruim

**Causa**: Usando Flask dev server em produção

**Solução**:
```bash
docker stack deploy -c docker-compose.prod.yml metas
# Usa Gunicorn com múltiplos workers
```

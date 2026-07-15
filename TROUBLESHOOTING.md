# Troubleshooting: Container Pending no Portainer

## Status "Pending" significa:

A tarefa foi criada mas **não foi agendada em nenhum nó** do Swarm.

---

## 🔍 Diagnosticar o Problema

### 1. Verificar status dos nós

```bash
docker node ls
```

**Procure por:**
- Status: `Ready` ✅
- Availability: `Active` ✅

Se algum nó está **Drain** ou **Down**, é por isso.

### 2. Ver por que a tarefa está pending

```bash
docker service ps metas_metas-ti --no-trunc
```

Procure pela coluna **ERROR** ou **STATUS**. Exemplos de erros:

- `"Insufficient memory"` → Aumentar memória disponível ou reduzir replicas
- `"No nodes in the cluster"` → Nenhum worker disponível
- `"Resource constraints not met"` → Constraints no docker-compose.yml demais rigorosas
- `"Volume mount failed"` → Problema com volume

### 3. Ver logs da tarefa específica

```bash
# Pegue o TASK ID do comando anterior e veja o log
docker service logs <TASK_ID>

# Ou veja logs gerais
docker service logs metas_metas-ti
```

### 4. Verificar recursos disponíveis

```bash
# Memória e CPU em uso
docker stats

# Info dos nós com detalhes
docker node inspect <NODE_NAME>
```

---

## 🔧 Soluções Comuns

### ❌ Problema: Constraints não são satisfeitas

**Causa**: O `docker-compose.yml` exige `node.role == worker`, mas não há workers.

**Solução**: 
1. Remova a seção `placement` do compose
2. OU adicione nós workers ao swarm

### ❌ Problema: Recursos insuficientes

**Causa**: Container requer muita memória/CPU.

**Solução**:
```bash
# Liberar espaço ou aumentar replicas de 2 para 1
# No docker-compose.yml:
deploy:
  replicas: 1  # <- Mude de 2 para 1
```

### ❌ Problema: Nó em estado "Drain"

**Causa**: Nó foi marcado para manutenção.

**Solução**:
```bash
# Ativar o nó novamente
docker node update --availability active <NODE_NAME>
```

### ❌ Problema: Volume com binding

**Causa**: Path do volume não existe no nó.

**Solução**:
```bash
# No nó, crie o diretório
mkdir -p /var/lib/docker/volumes/metas_db/_data
chmod 777 /var/lib/docker/volumes/metas_db/_data
```

---

## ✅ Verificação Rápida (Paso a Paso)

1. **Certifique-se de que está em modo Swarm:**
   ```bash
   docker info | grep Swarm
   # Deve mostrar: Swarm: active
   ```

2. **Verifique nós ativos:**
   ```bash
   docker node ls
   # Deve ter pelo menos 1 nó com Status Ready e Availability Active
   ```

3. **Remova a stack antiga:**
   ```bash
   docker stack rm metas
   # Aguarde 10 segundos
   ```

4. **Atualize o compose (versão simplificada já está no repo):**
   ```bash
   # Use a versão simplificada que removeu constraints
   # Ou edite em Portainer removendo placement
   ```

5. **Redeploy:**
   ```bash
   docker stack deploy -c docker-compose.yml metas
   ```

6. **Aguarde e verifique:**
   ```bash
   sleep 5
   docker service ps metas_metas-ti
   ```

---

## 📋 Checklist de Debug

- [ ] `docker info | grep Swarm` → `Swarm: active`
- [ ] `docker node ls` → Todos com Status `Ready`
- [ ] `docker node ls` → Todos com Availability `Active`
- [ ] `docker service ls` → Service `metas_metas-ti` existe
- [ ] `docker service ps metas_metas-ti` → Nenhum erro na coluna ERROR
- [ ] `docker stats` → Há memória/CPU disponível
- [ ] Image `metas-ti:v1.0` → Existe localmente ou em registry

---

## 🆘 Se Nada Funcionar

Colete essas informações:

```bash
# Informações do cluster
docker info
docker node ls
docker node inspect <node-name>

# Informações da stack
docker stack ps metas --no-trunc
docker service ps metas_metas-ti --no-trunc
docker service ls
docker volume ls

# Logs
docker service logs metas_metas-ti --tail 50
```

Cole a saída desses comandos para análise detalhada.
